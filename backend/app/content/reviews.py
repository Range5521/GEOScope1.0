"""MySQL review queue and approval guard for master drafts."""
import asyncio
import json
import logging
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, PositiveInt

from .router import OWNER, Key, local_request, article, project, require, version
from .originality import compare, vector_matches
from ..agents import agent_1008 as agent
from ..agents.agent_1007 import read_excerpt
from ..knowledge.linked import bound
from ..knowledge.retrieval import conflicts
from ..monitoring.catalog import digest
from ..monitoring.db import transaction, encode

router = APIRouter(prefix="/api/content",tags=["content"],dependencies=[Depends(local_request)])
ACTIVE = ("queued","running")


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")
    auto_revise: bool = False
    semantic: bool = False


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve","return"]
    note: str = Field(default="",max_length=500)


def scope(s,pid,vid,lock=False):
    p = project(s,pid)
    aid = require(s.one("SELECT article_id FROM content_version WHERE id=:i",i=vid))["article_id"]
    a = article(s,p,aid,lock)
    return p,a,version(s,aid,vid)


def latest(s,vid):
    return s.one("SELECT * FROM content_review WHERE version_id=:v ORDER BY id DESC LIMIT 1 FOR UPDATE",v=vid)


def snapshot(s,p):
    kb=bound(s,p["id"])
    return kb,digest(encode([p["brand_id"],p["brand"],kb.hash if kb else None]))


def current(a,vid):
    if a["current_version_id"]!=vid:
        raise HTTPException(409,"稿件已更新，请打开最新版本")


def check_text(v):
    if len(v["body_md"])>12000:
        raise HTTPException(422,"审核正文上限 12000 字，请拆分长文后提交")
    if agent.guarded(v["title"]+"\n"+v["body_md"]):
        raise HTTPException(422,"发现疑似密钥、手机号或身份信息，请脱敏后再审核")


@router.post("/versions/{vid}/review",status_code=202)
def submit(project_id:PositiveInt,vid:PositiveInt,data:Options,key:Key):
    with transaction() as s:
        _,a,v=scope(s,project_id,vid,True)
        prior=s.one("""SELECT * FROM content_review WHERE version_id=:v AND request_key=:k FOR UPDATE""",v=vid,k=key)
        if prior:
            if any(prior[k]!=value for k,value in data.model_dump().items()):
                raise HTTPException(409,"请求编号已用于其他选项")
            return {"id":prior["id"]}
        current(a,vid)
        check_text(v)
        last=latest(s,vid)
        if last and last["status"] in ACTIVE:
            raise HTTPException(409,"该版本正在审核")
        rid=s.execute("""INSERT INTO content_review(version_id,request_key,auto_revise,semantic,status,node)
            VALUES (:v,:k,:auto_revise,:semantic,'queued','等待审核')""",v=vid,k=key,**data.model_dump()).lastrowid
        s.execute("UPDATE content_article SET status='reviewing' WHERE id=:a",a=a["id"])
        return {"id":rid}


@router.get("/versions/{vid}/reviews")
def history(project_id:PositiveInt,vid:PositiveInt):
    with transaction() as s:
        p,a,_=scope(s,project_id,vid)
        rows=s.rows("""SELECT r.id,r.status,r.node,r.report,r.message,r.tokens,r.round_no,r.decision_note,
            r.decided_at,r.created_at,r.snapshot_hash,n.version_id next_version_id
            FROM content_review r LEFT JOIN content_review n ON n.previous_id=r.id
            WHERE r.version_id=:v ORDER BY r.id DESC LIMIT 20""",v=vid)
        for row in rows:
            row["report"]=json.loads(row["report"]) if row["report"] else None
        if rows and rows[0]["status"] in ("passed","approved") and (
                a["current_version_id"]!=vid or rows[0]["snapshot_hash"]!=snapshot(s,p)[1]):
            rows[0]["status"]="outdated"
        return dict(current_version_id=a["current_version_id"],items=rows)


@router.post("/reviews/{rid}/decision")
def decide(project_id:PositiveInt,rid:PositiveInt,data:Decision):
    with transaction() as s:
        vid=require(s.one("SELECT version_id FROM content_review WHERE id=:i",i=rid))["version_id"]
        p,a,_=scope(s,project_id,vid,True)
        current(a,vid)
        row=latest(s,vid)
        if not row or row["id"]!=rid or row["status"] not in ("passed","manual"):
            raise HTTPException(409,"审核已变化，请刷新")
        approve=data.decision=="approve"
        if approve and (row["status"]!="passed" or row["snapshot_hash"]!=snapshot(s,p)[1]):
            raise HTTPException(409,"审核未通过或知识已更新，请重新审核")
        if not approve and not data.note.strip():
            raise HTTPException(422,"请填写退回原因")
        status="approved" if approve else "returned"
        s.execute("""UPDATE content_review SET status=:st,decision_note=:n,reviewer_id=:o,
            decided_at=UTC_TIMESTAMP(6) WHERE id=:i""",st=status,n=data.note,o=OWNER,i=rid)
        s.execute("UPDATE content_article SET status=:st WHERE id=:a",st=status,a=a["id"])
        return {"status":status}


def claim():
    with transaction() as s:
        s.execute("""UPDATE content_review r JOIN content_article a ON a.current_version_id=r.version_id
            SET r.status='failed',r.message='工作进程中断，请核对用量后重新提交',a.status='draft'
            WHERE r.status='running' AND r.lease_until<UTC_TIMESTAMP(6)""")
        job=s.one("""SELECT r.*,a.project_id,a.id aid FROM content_review r
            JOIN content_version v ON r.version_id=v.id JOIN content_article a ON v.article_id=a.id
            WHERE r.status='queued' ORDER BY r.id LIMIT 1 FOR UPDATE SKIP LOCKED""")
        if job:
            s.execute("""UPDATE content_review SET status='running',node='加载证据',
                lease_until=UTC_TIMESTAMP(6)+INTERVAL 12 MINUTE WHERE id=:i""",i=job["id"])
        return job


def inputs(job):
    with transaction() as s:
        p,a,v=scope(s,job["project_id"],job["version_id"])
        current(a,v["id"])
        check_text(v)
        kb,job["snapshot"]=snapshot(s,p)
        src=s.one("""SELECT j.input_json,j.result_json FROM content_generation_task t
            JOIN content_job j ON j.task_id=t.id JOIN content_version v ON v.id=t.version_id
            WHERE v.article_id=:a LIMIT 1""",a=a["id"])
        topic=json.loads(src["input_json"])["topic"] if src else v["title"]
        generated=json.loads(src["result_json"]) if src else {}
        ai=bool(src or s.one("""SELECT r.id FROM content_review r JOIN content_version v ON v.id=r.version_id
            WHERE v.article_id=:a AND r.previous_id IS NOT NULL LIMIT 1""",a=a["id"]))
        ctx=dict(title=v["title"],body_md=v["body_md"],topic=topic,brand=p["brand"],ai=ai,
                 evidence={},blockers=[],notice=[],auto=bool(job["auto_revise"]),round=job["round_no"])
        old=generated.get("evidence",{})
        if kb:
            ranked=kb.search_knowledge(p["brand"]+" "+topic+" "+v["body_md"][:2000])
            ids=[i for i in ranked if kb.rows[i]["allow_llm"]]
            chosen=kb.fuse(ids,[],18)
            if conflicts(kb,chosen):
                ctx["blockers"].append(agent.blocker("知识库存在冲突","先在知识库核实同一范围内的不同数值"))
            for i in chosen:
                x=kb.rows[i]
                ctx["evidence"]["K"+str(i)]=dict(title=x["title"],text=x["text"],version_id=x["version_id"])
        if not ctx["evidence"]:
            ctx["blockers"].append(agent.blocker("缺少公开有效的品牌依据","请绑定知识库并发布可供模型使用的知识"))
        if v["revision"]==1:
            for key in {c["source"] for c in generated.get("claims",[])}:
                if key.startswith("K") and (key not in ctx["evidence"] or
                        ctx["evidence"][key]["version_id"]!=old.get(key,{}).get("version_id")):
                    ctx["blockers"].append(agent.blocker("生成依据 "+key+" 已失效或无法重新定位","请更新稿件并重新审核"))
        others=s.rows("""SELECT v.id,v.title,v.body_md FROM content_article a
            JOIN content_version v ON v.id=a.current_version_id
            WHERE a.project_id=:p AND a.brand_id=:b AND a.owner_id=:o AND a.id!=:a
            ORDER BY a.updated_at DESC LIMIT 200""",p=p["id"],b=p["brand_id"],o=OWNER,a=a["id"])
        reference=None
        if generated.get("reference_id"):
            reference=s.one("""SELECT title,excerpt body_md,NULL id FROM content_reference
                WHERE id=:i AND owner_id=:o AND project_id=:p AND brand_id=:b""",
                i=generated["reference_id"],o=OWNER,p=p["id"],b=p["brand_id"])
        web={c["source"]:old[c["source"]] for c in generated.get("claims",[])
             if c["source"].startswith("W") and c["source"] in old}
    ctx["matches"]=compare(v["body_md"],others+([reference] if reference else []))
    return ctx,others,web


def finish(job,status,message="",report=None,revision=None):
    vid=job["version_id"]
    with transaction() as s:
        a=s.one("SELECT current_version_id FROM content_article WHERE id=:a FOR UPDATE",a=job["aid"])
        row=latest(s,vid)
        if row["id"]!=job["id"] or row["status"]!="running":
            return
        stale=a["current_version_id"]!=vid
        if not stale and report and job["snapshot"]!=snapshot(s,project(s,job["project_id"]))[1]:
            stale=True
        if stale:
            status,message,revision="outdated","稿件或知识已变更，请重新审核",None
        if revision:
            src=version(s,job["aid"],vid)
            if revision["body_md"]==src["body_md"] and revision["title"]==src["title"]:
                status,message,revision="manual","修订未产生变化，请人工处理",None
        if revision:
            nxt=s.execute("""INSERT INTO content_version(article_id,revision,parent_id,title,body_md)
                VALUES (:a,:n,:v,:t,:b)""",a=job["aid"],n=src["revision"]+1,v=vid,
                t=revision["title"],b=revision["body_md"]).lastrowid
            s.execute("""INSERT INTO content_review(version_id,request_key,previous_id,round_no,auto_revise,
                semantic,status,node) VALUES (:v,:k,:i,:n,1,:sem,'queued','等待复审')""",
                v=nxt,k="auto:"+uuid4().hex,i=row["id"],n=row["round_no"]+1,sem=row["semantic"])
            s.execute("UPDATE content_article SET current_version_id=:v,status='reviewing' WHERE id=:a",
                      v=nxt,a=job["aid"])
            status="revised"
        elif a["current_version_id"]==vid:
            s.execute("UPDATE content_article SET status=:st WHERE id=:a",
                      st=status if status in ("passed","manual") else "draft",a=job["aid"])
        s.execute("""UPDATE content_review SET status=:st,report=:r,message=:m,node='结束',
            lease_until=NULL,snapshot_hash=:h WHERE id=:i""",st=status,r=encode(report) if report else None,
            m=message,h=job.get("snapshot"),i=row["id"])


async def execute(job):
    def progress(node,tokens=0):
        with transaction() as s:
            if not s.execute("""UPDATE content_review r JOIN content_article a ON a.current_version_id=r.version_id
                SET r.node=:n,r.tokens=r.tokens+:t WHERE r.id=:i AND r.status='running'""",
                i=job["id"],n=node,t=tokens).rowcount:
                raise ValueError("outdated")
    ctx,others,web=inputs(job)
    for key,x in web.items():
        progress("复查网页 "+key)
        try:
            page=await asyncio.to_thread(read_excerpt,x["url"])
            ctx["evidence"][key]=dict(title=x["title"],url=page["url"],text=page["excerpt"][:3000])
        except Exception:
            ctx["blockers"].append(agent.blocker(key+" 原网页无法重新核实","补充可访问的证据或移除关联内容"))
    if job["semantic"]:
        progress("语义查重")
        try:
            ctx["matches"].extend(await asyncio.to_thread(vector_matches,job["project_id"],job["aid"],
                job["version_id"],ctx["body_md"],others))
        except Exception:
            ctx["notice"].append("向量服务不可用，本次仅完成本地文本查重")
    if not ctx["evidence"]:
        finish(job,"manual","缺少有效依据，请补充品牌知识后重新审核",
               dict(findings=ctx["blockers"],notice=ctx["notice"],matches=ctx["matches"],blocked=True))
        return
    state=await agent.build(progress).ainvoke({"context":ctx})
    report=state["report"]
    finish(job,"passed" if report["route"]=="pass" else "manual",report=report,revision=state.get("revision"))


async def tick():
    job=claim()
    if not job:
        return False
    try:
        async with asyncio.timeout(650):
            await execute(job)
    except Exception as exc:
        logging.warning("review %s: %s",job["id"],type(exc).__name__)
        finish(job,"failed","审核失败，请检查模型配置和用量后重试（"+type(exc).__name__+"）")
    return True


async def loop():
    while True:
        try:
            if await tick():
                continue
        except Exception as exc:
            logging.warning("review worker: %s",type(exc).__name__)
        await asyncio.sleep(3)


if __name__=="__main__":
    asyncio.run(loop())
