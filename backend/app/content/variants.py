"""Platform-specific versions. All mutations are gated by the live master approval."""
import asyncio
import copy
import json
import logging
import os
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field, PositiveInt

from . import artwork, reviews
from .router import Key, local_request, require
from ..agents import agent_1008 as audit, agent_1009 as writer
from ..monitoring.catalog import digest
from ..monitoring.db import transaction, encode

router=APIRouter(prefix="/api/content",tags=["content"],dependencies=[Depends(local_request)])
Platform=Literal["xiaohongshu","zhihu"]
Mode=Literal["demo","wan","upload"]


class Adapt(BaseModel):
    model_config=ConfigDict(extra="forbid")
    targets:list[Platform]=Field(min_length=1,max_length=2)
    mode:Mode="demo"


class Action(BaseModel):
    model_config=ConfigDict(extra="forbid")
    revision:int=Field(ge=0)
    operation:Literal["edit","regenerate","resume","review","retry","approve"]
    copy_text:writer.Copy|None=None
    cards:list[writer.Card]|None=Field(default=None,min_length=2,max_length=2)
    slot:Literal[0,1]|None=None
    mode:Mode="demo"


def approval(s,pid,vid):
    p,a,v=reviews.scope(s,pid,vid,True)
    reviews.current(a,vid)
    r=reviews.latest(s,vid)
    if not r or r["status"]!="approved" or r["snapshot_hash"]!=reviews.snapshot(s,p)[1]:
        raise HTTPException(409,"请先审核并人工确认当前母稿，知识变更后需重新审核")
    return p,v,r


def access(s,pid,i,write=True):
    row=require(s.one("""SELECT x.review_id,r.version_id FROM content_variant x
        JOIN content_review r ON r.id=x.review_id WHERE x.id=:i""",i=i))
    if write:
        p,v,r=approval(s,pid,row["version_id"])
        if r["id"]!=row["review_id"]:
            raise HTTPException(409,"母稿已重新审核，请重新适配")
    else:
        p,_,v=reviews.scope(s,pid,row["version_id"])
    x=s.one("SELECT * FROM content_variant WHERE id=:i"+(" FOR UPDATE" if write else ""),i=i)
    x["payload"]=json.loads(x["payload"]) if x["payload"] else None
    return p,v,x


def enqueue(s,x,key,opts):
    i=x["id"]
    previous=s.one("""SELECT id,options_json FROM content_variant_job
        WHERE variant_id=:i AND request_key=:k FOR UPDATE""",i=i,k=key)
    if previous:
        if json.loads(previous["options_json"])!=opts:
            raise HTTPException(409,"该请求编号已用于其他操作")
        return previous["id"]
    if x["revision"]!=opts["revision"] or x["status"] in ("queued","running"):
        raise HTTPException(409,"稿件已变化或任务执行中，请刷新")
    if opts.get("mode")=="wan" and not os.getenv("WAN_API_KEY"):
        raise HTTPException(422,"请配置 WAN_API_KEY 或选择本地模拟底图")
    jid=s.execute("""INSERT INTO content_variant_job(variant_id,operation,request_key,options_json,
        status,node,provider_ids) VALUES (:i,:op,:k,:opts,'queued','等待执行','{}')""",
        i=i,op=opts["operation"],k=key,opts=encode(opts)).lastrowid
    s.execute("UPDATE content_variant SET status='queued' WHERE id=:i",i=i)
    return jid


@router.post("/versions/{vid}/adapt",status_code=202)
def adapt(project_id:PositiveInt,vid:PositiveInt,data:Adapt,key:Key):
    with transaction() as s:
        _,_,r=approval(s,project_id,vid)
        ids=[]
        for platform in dict.fromkeys(data.targets):
            i=s.execute("""INSERT INTO content_variant(review_id,platform,status)
                VALUES (:r,:p,'new') ON DUPLICATE KEY UPDATE id=LAST_INSERT_ID(id)""",
                r=r["id"],p=platform).lastrowid
            x=s.one("SELECT * FROM content_variant WHERE id=:i FOR UPDATE",i=i)
            if x["status"]=="new":
                enqueue(s,x,key,dict(operation="adapt",revision=0,mode=data.mode))
            ids.append(i)
        return {"ids":ids}


@router.get("/versions/{vid}/variants")
def listing(project_id:PositiveInt,vid:PositiveInt):
    with transaction() as s:
        p,a,_=reviews.scope(s,project_id,vid)
        r=reviews.latest(s,vid)
        allowed=bool(a["current_version_id"]==vid and r and r["status"]=="approved"
                     and r["snapshot_hash"]==reviews.snapshot(s,p)[1])
        rows=s.rows("""SELECT x.id,x.review_id,x.platform,x.revision,x.status,x.payload,x.report
            FROM content_variant x JOIN content_review r ON x.review_id=r.id
            WHERE r.version_id=:v ORDER BY x.id DESC""",v=vid)
        for x in rows:
            x["stale"]=not allowed or x["review_id"]!=r["id"]
            for k in ("payload","report"):
                x[k]=json.loads(x[k]) if x[k] else None
            x["job"]=s.one("""SELECT id,node,message,tokens FROM content_variant_job
                WHERE variant_id=:i ORDER BY id DESC LIMIT 1""",i=x["id"])
        return dict(allowed=allowed,wan=bool(os.getenv("WAN_API_KEY")),items=rows,limits=writer.LIMITS)


@router.post("/variants/{i}/actions",status_code=202)
def action(project_id:PositiveInt,i:PositiveInt,data:Action,key:Key):
    with transaction() as s:
        _,_,x=access(s,project_id,i)
        op=data.operation
        if op=="approve":
            if x["status"]!="passed" or x["revision"]!=data.revision:
                raise HTTPException(409,"请先完成当前图文复审")
            if any(c["mode"]=="demo" for c in x["payload"]["cards"]):
                raise HTTPException(409,"模拟底图不可确认，请替换真实底图")
            for card in x["payload"]["cards"]:
                artwork.read(card["output"])
            s.execute("UPDATE content_variant SET status='approved' WHERE id=:i",i=i)
            return {"approved":True}
        if (op=="retry")!=bool(not x["payload"]):
            raise HTTPException(409,"平台稿状态已变化，请刷新")
        if op=="edit":
            if not data.cards or not data.copy_text:
                raise HTTPException(422,"请填写文案与图片文字")
            try:
                writer.validate(x["platform"],data.copy_text.model_dump(),[c.model_dump() for c in data.cards])
            except ValueError as exc:
                raise HTTPException(422,"请检查平台字数限制、敏感信息与图片描述") from exc
        if op in ("regenerate","resume"):
            if data.slot is None or data.mode=="upload":
                raise HTTPException(422,"请指定图片和出图方式")
            if op=="resume" and (data.mode!="wan" or not x["payload"]["cards"][data.slot].get("task")):
                raise HTTPException(422,"没有可继续查询的万相任务")
        return {"id":enqueue(s,x,key,data.model_dump())}


@router.post("/variants/{i}/images/{slot}",status_code=202)
def upload(project_id:PositiveInt,i:PositiveInt,slot:int,revision:int,key:Key,file:UploadFile=File(...)):
    if slot not in (0,1):
        raise HTTPException(422,"图片位置无效")
    raw=file.file.read(artwork.MAX_BYTES+1)
    try:
        artwork.decode(raw)
    except artwork.ArtError as exc:
        raise HTTPException(422,str(exc)) from exc
    with transaction() as s:
        _,_,x=access(s,project_id,i)
        if not x["payload"]:
            raise HTTPException(409,"尚无平台稿")
        return {"id":enqueue(s,x,key,dict(operation="upload",mode="upload",revision=revision,
                                           slot=slot,source=artwork.store(raw)))}


@router.get("/variants/{i}/assets/{sha}")
def asset(project_id:PositiveInt,i:PositiveInt,sha:str):
    with transaction() as s:
        _,_,x=access(s,project_id,i,False)
        if not x["payload"] or not any(c.get("output")==sha for c in x["payload"]["cards"]):
            raise HTTPException(404,"素材不存在")
    try:
        return Response(artwork.read(sha),media_type="image/png",headers={"Cache-Control":"private, no-store"})
    except (OSError,artwork.ArtError) as exc:
        raise HTTPException(404,"素材丢失或校验失败，请重新生成") from exc


def claim():
    with transaction() as s:
        s.execute("""UPDATE content_variant_job j JOIN content_variant x ON x.id=j.variant_id
            SET j.status='failed',x.status='failed',j.message='进程中断，请核实费用后重试'
            WHERE j.status='running' AND j.lease_until<UTC_TIMESTAMP(6)""")
        job=s.one("""SELECT j.id,j.variant_id,j.options_json,a.project_id FROM content_variant_job j
            JOIN content_variant x ON x.id=j.variant_id JOIN content_review r ON x.review_id=r.id
            JOIN content_version v ON v.id=r.version_id JOIN content_article a ON a.id=v.article_id
            WHERE j.status='queued' ORDER BY j.id LIMIT 1 FOR UPDATE SKIP LOCKED""")
        if job:
            s.execute("""UPDATE content_variant_job SET status='running',lease_until=UTC_TIMESTAMP(6)+INTERVAL 25 MINUTE
                WHERE id=:i""",i=job["id"])
            s.execute("UPDATE content_variant SET status='running' WHERE id=:i",i=job["variant_id"])
        return job


def finish(job,status,payload=None,report=None,message=None):
    with transaction() as s:
        if payload:
            _,_,x=access(s,job["project_id"],job["variant_id"])
        row=s.one("SELECT status FROM content_variant_job WHERE id=:i FOR UPDATE",i=job["id"])
        if row["status"]!="running":
            return
        if payload:
            raw=encode(payload)
            n=x["revision"]+int(x["payload"]!=payload)
            result=encode(report) if report else None
            s.execute("""INSERT INTO content_variant_version(variant_id,revision,payload,fingerprint,report)
                VALUES (:i,:n,:raw,:h,:r) ON DUPLICATE KEY UPDATE report=:r""",
                i=x["id"],n=n,raw=raw,h=digest(raw),r=result)
            s.execute("""UPDATE content_variant SET payload=:raw,report=:r,revision=:n WHERE id=:i""",
                raw=raw,r=result,n=n,i=x["id"])
        s.execute("UPDATE content_variant SET status=:st WHERE id=:i",st=status,i=job["variant_id"])
        s.execute("""UPDATE content_variant_job SET status=:st,lease_until=NULL,node='结束',message=:msg
            WHERE id=:i""",i=job["id"],st="failed" if status=="failed" else "completed",msg=message)


async def execute(job):
    pid,i=job["project_id"],job["variant_id"]
    opts=json.loads(job["options_json"])
    op=opts["operation"]
    with transaction() as s:
        p,v,x=access(s,pid,i)
        review=reviews.latest(s,v["id"])
        evidence=json.loads(review["report"])["evidence"]
    def progress(node,tokens=0):
        with transaction() as s:
            s.execute("""UPDATE content_variant_job SET node=:n,tokens=tokens+:t
                WHERE id=:i AND status='running'""",n=node,t=tokens,i=job["id"])

    platform=x["platform"]
    draft=copy.deepcopy(x["payload"])
    if op in ("adapt","retry"):
        master=dict(brand=p["brand"],title=v["title"],body_md=v["body_md"],evidence=evidence)
        state=await writer.build(platform,progress).ainvoke({"master":master})
        draft=dict(**state["copy"],cards=state["cards"],model=writer.MODEL,template="editorial-v1")
    if op=="edit":
        draft.update(opts["copy_text"])
        for c,new in zip(draft["cards"],opts["cards"]):
            if c["caption"]!=new["caption"]:
                c.pop("output",None)
            c.update(new)
    for idx,c in enumerate(draft["cards"]):
        target=op in ("adapt","retry") or (op in ("upload","regenerate","resume") and idx==opts["slot"])
        try:
            if target:
                with transaction() as s:
                    access(s,pid,i)
                progress("处理封面" if not idx else "处理正文插图")
                mode=opts["mode"]
                existing=c.get("task") if op=="resume" else None
                for field in ("source","output","error","task","image_model"):
                    c.pop(field,None)
                c["mode"]=mode
                if mode=="wan":
                    c["image_model"]=artwork.MODEL
                    def record(t):
                        c["task"]=t
                        with transaction() as s:
                            s.execute("""UPDATE content_variant_job SET provider_ids=JSON_SET(provider_ids,:path,:t)
                                WHERE id=:i""",path='$."'+str(idx)+'"',t=t,i=job["id"])
                    if existing:
                        record(existing)
                    c["source"]=await artwork.generate(c["prompt"],platform,record,existing)
                elif mode=="demo":
                    c["source"]=artwork.demo(platform,idx)
                elif opts.get("source"):
                    c["source"]=opts["source"]
            if c.get("source") and not c.get("output"):
                c["output"]=await asyncio.to_thread(artwork.render,c["source"],platform,p["brand"],c["caption"],idx)
                c.pop("error",None)
        except HTTPException:
            raise
        except Exception as exc:
            c["error"]=str(exc) if isinstance(exc,artwork.ArtError) else "图片处理失败，请检查服务或字体"
    if not all(c.get("output") for c in draft["cards"]):
        finish(job,"needs_images",draft,message="请补齐两张图片后复审")
        return
    try:
        progress("1008 图文复审")
        ctx,others,web=reviews.inputs(dict(project_id=pid,version_id=v["id"],auto_revise=False,round_no=0))
        with transaction() as s:
            access(s,pid,i)
        ctx.update(ai=True,title=draft["title"],body_md=draft["body_md"]+"\n图中文字\n"+
                   "\n".join(c["caption"] for c in draft["cards"]))
        ctx["matches"]=reviews.compare(draft["body_md"],others)
        for k,page in web.items():
            try:
                fresh=await asyncio.to_thread(reviews.read_excerpt,page["url"])
                ctx["evidence"][k]=dict(title=page["title"],text=fresh["excerpt"][:3000],url=fresh["url"])
            except Exception:
                ctx["blockers"].append(audit.blocker("网页证据暂不可用","重新核对来源"))
        result=await audit.build(progress).ainvoke({"context":ctx})
        report=result["report"]
        finish(job,"passed" if report["route"]=="pass" else "manual",draft,report)
    except HTTPException:
        raise
    except Exception as exc:
        finish(job,"manual",draft,message="复审未完成，稿件已保存，可重新审核（"+type(exc).__name__+"）")


async def tick():
    job=claim()
    if not job:
        return False
    try:
        async with asyncio.timeout(1400):
            await execute(job)
    except Exception as exc:
        logging.warning("platform %s: %s",job["id"],type(exc).__name__)
        finish(job,"failed",message=exc.detail if isinstance(exc,HTTPException) else
               "任务未完成，请检查配置后重试（"+type(exc).__name__+"）")
    return True


async def loop():
    while True:
        try:
            if await tick():
                continue
        except Exception as exc:
            logging.warning("platform worker: %s",type(exc).__name__)
        await asyncio.sleep(3)


if __name__=="__main__":
    asyncio.run(loop())
