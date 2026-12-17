"""Assisted publication only. No external side effects or platform credentials."""
import asyncio
import io
import json
import logging
import re
import zipfile
from datetime import datetime, timedelta, timezone
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import AwareDatetime, Field, PositiveInt
from sqlalchemy.exc import IntegrityError

from . import artwork, pools, variants
from .pools import check, Strict
from .router import OWNER, Key, local_request, project, require
from ..monitoring.catalog import digest
from ..monitoring.db import transaction, encode

router=APIRouter(prefix="/api/content/publications",tags=["publications"],dependencies=[Depends(local_request)])
BEFORE={"queued","waiting","awaiting_confirmation","expired","failed"}
AFTER={"submitting","verifying","unknown","blocked"}


class Schedule(Strict):
    variant_id:PositiveInt
    revision:PositiveInt
    due_at:AwareDatetime|None=None


class Action(Strict):
    revision:PositiveInt
    action:Literal["reschedule","cancel","confirm","submitted","unknown","blocked","not_sent","retry","verify"]
    due_at:AwareDatetime|None=None
    account_id:PositiveInt|None=None
    checked:bool=False
    url:str=Field(default="",max_length=2048)
    note:str=Field(default="",max_length=400)
    published_at:AwareDatetime|None=None


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def utc(value):
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value else now()


def planned(value):
    when=utc(value)
    check(when>=now()-timedelta(minutes=1),"请选择未来时间或立即准备",422)
    return when


def canonical(code,url):
    try:
        u=urlsplit(url.strip())
        if u.scheme=="https" and not any(c.isspace() for c in url):
            if code=="zhihu" and u.netloc=="zhuanlan.zhihu.com":
                m=re.fullmatch(r"/p/([0-9]{1,40})/?",u.path)
                if m:
                    return m[1],"https://zhuanlan.zhihu.com/p/"+m[1]
            if code=="xiaohongshu" and u.netloc in {"www.xiaohongshu.com","xiaohongshu.com"}:
                m=re.fullmatch(r"/(?:explore|discovery/item)/([a-fA-F0-9]{24})/?",u.path)
                if m:
                    return m[1].lower(),"https://www.xiaohongshu.com/explore/"+m[1].lower()
    except ValueError:
        pass
    raise HTTPException(422,"请粘贴对应平台公开作品的完整 HTTPS 链接，短链请先打开")


def image(card):
    try:
        return artwork.read(card["output"])
    except (KeyError,OSError,artwork.ArtError) as exc:
        raise HTTPException(409,"素材缺失或哈希不符，请重新审核图文") from exc


def validate(s,pid,i,revision,expected=None):
    _,v,x=variants.access(s,pid,i)
    check(x["status"]=="approved" and x["revision"]==revision,"平台稿已变更或尚未人工确认")
    data=x["payload"]
    check(len(data["cards"])==2 and all(c["mode"] in ("wan","upload") for c in data["cards"]),
          "不能使用模拟图或不完整的素材")
    for card in data["cards"]:
        image(card)
    fp=digest(encode(data))
    saved=require(s.one("""SELECT fingerprint FROM content_variant_version
        WHERE variant_id=:i AND revision=:v""",i=i,v=revision))
    check(fp==saved["fingerprint"] and (not expected or fp==expected),"图文快照发生变化")
    return x["platform"],fp


BASE="""SELECT t.*,v.payload,a.project_id,acct.name account_name,acct.external_id,
    r.url,r.published_at,r.verified_at,r.author_id FROM publish_task t
    JOIN content_article a ON a.id=t.article_id JOIN content_variant_version v
    ON v.variant_id=t.variant_id AND v.revision=t.variant_revision
    LEFT JOIN publish_account acct ON acct.id=t.account_id
    LEFT JOIN publish_record r ON r.task_id=t.id
    WHERE a.owner_id=:o AND a.project_id=:p AND a.brand_id=:b"""


def fetch(s,pid,tid,lock=False):
    p=project(s,pid)
    t=require(s.one(BASE+" AND t.id=:i"+(" FOR UPDATE" if lock else ""),
                    i=tid,p=pid,b=p["brand_id"],o=OWNER))
    t["payload"]=json.loads(t["payload"])
    return t


def event(s,t,action,key,fp):
    s.execute("""INSERT INTO publish_event(task_id,action,request_key,fingerprint,status,account_id,detail)
        VALUES (:i,:a,:k,:f,:st,:account,:d)""",i=t["id"],a=action,k=key,f=fp,st=t["status"],
        account=t.get("account_id"),d=encode({k:t.get(k) for k in ("variant_id","variant_revision",
        "due_at","message","approval_hash","reservation_key","external_id")}))


def duplicate(s,tid,key,fp):
    old=s.one("SELECT fingerprint FROM publish_event WHERE task_id=:i AND request_key=:k FOR UPDATE",i=tid,k=key)
    if old:
        check(old["fingerprint"]==fp,"请求编号已用于不同内容")
    return bool(old)


@router.get("/options")
def options(project_id:PositiveInt):
    with transaction() as s:
        p=project(s,project_id)
        rows=s.rows("""SELECT x.id,x.platform,x.revision,a.id article_id,r.snapshot_hash,
            JSON_UNQUOTE(JSON_EXTRACT(x.payload,'$.title')) title
            FROM content_article a JOIN content_review r ON a.current_version_id=r.version_id
            JOIN content_variant x ON x.review_id=r.id
            LEFT JOIN publish_task t ON t.article_id=a.id AND t.platform=x.platform
            WHERE a.owner_id=:o AND a.project_id=:p AND a.brand_id=:b AND a.status='approved'
            AND r.status='approved' AND x.status='approved' AND
            r.id=(SELECT MAX(id) FROM content_review WHERE version_id=a.current_version_id)
            AND (t.id IS NULL OR t.status IN ('cancelled','failed')) ORDER BY x.id DESC""",
            o=OWNER,p=project_id,b=p["brand_id"])
        if not rows:
            return []
        current=variants.reviews.snapshot(s,p)[1]
        return [r for r in rows if r.pop("snapshot_hash")==current]


@router.post("",status_code=201)
def schedule(project_id:PositiveInt,data:Schedule,key:Key):
    fp=digest(encode(data.model_dump()))
    with transaction() as s:
        require(s.one("""SELECT id FROM monitor_project WHERE id=:p AND owner_id=:o
            AND archived_at IS NULL FOR UPDATE""",p=project_id,o=OWNER))
        article=require(s.one("""SELECT v.article_id,x.platform FROM content_variant x
            JOIN content_review r ON r.id=x.review_id JOIN content_version v ON v.id=r.version_id
            JOIN content_article a ON a.id=v.article_id WHERE x.id=:i AND a.project_id=:p AND a.owner_id=:o""",
            i=data.variant_id,p=project_id,o=OWNER))
        prev=s.one("SELECT * FROM publish_task WHERE article_id=:article_id AND platform=:platform FOR UPDATE",**article)
        if prev:
            if duplicate(s,prev["id"],key,fp):
                return {"id":prev["id"]}
            check(prev["status"] in ("cancelled","failed"),"该母稿已有同平台任务，请打开原任务")
        _,fingerprint=validate(s,project_id,data.variant_id,data.revision)
        args=dict(v=data.variant_id,n=data.revision,d=planned(data.due_at))
        args["h"]=fingerprint
        if prev:
            tid=prev["id"]
            s.execute("""UPDATE publish_task SET variant_id=:v,variant_revision=:n,due_at=:d,wake_at=:d,
                fingerprint=:h,status='queued',revision=revision+1,account_id=NULL,reservation_key=NULL,
                approval_hash=NULL,message=NULL WHERE id=:i""",i=tid,**args)
        else:
            tid=s.execute("""INSERT INTO publish_task(article_id,platform,variant_id,variant_revision,
                due_at,wake_at,fingerprint,status) VALUES (:article_id,:platform,:v,:n,:d,:d,:h,'queued')""",
                **article,**args).lastrowid
        event(s,fetch(s,project_id,tid),"schedule",key,fp)
        return {"id":tid}


@router.get("")
def listing(project_id:PositiveInt):
    with transaction() as s:
        p=project(s,project_id)
        rows=s.rows(BASE+" ORDER BY t.due_at DESC,t.id DESC",o=OWNER,p=project_id,b=p["brand_id"])
        for t in rows:
            t["title"]=json.loads(t.pop("payload"))["title"]
        return rows


@router.get("/{tid}")
def detail(project_id:PositiveInt,tid:PositiveInt):
    with transaction() as s:
        t=fetch(s,project_id,tid)
        t["creator"]=pools.PLATFORMS[t["platform"]][1]
        t["events"]=s.rows("""SELECT action,status,account_id,detail,created_at FROM publish_event
            WHERE task_id=:i ORDER BY id DESC""",i=tid)
        for e in t["events"]:
            e["detail"]=json.loads(e["detail"])
        return t


def update(s,t,st,message=None,wake=None):
    t.update(status=st,message=message,wake_at=wake)
    s.execute("""UPDATE publish_task SET status=:status,message=:message,wake_at=:wake_at,
        due_at=:due_at,account_id=:account_id,reservation_key=:reservation_key,
        approval_hash=:approval_hash,revision=revision+1 WHERE id=:id""",**t)


def settle(s,t,outcome,*args):
    pools.settle(s,t["project_id"],t["platform"],t["reservation_key"],outcome,*args)


def release(s,t):
    if t["status"]=="awaiting_confirmation":
        r=s.one("""SELECT lease_until>UTC_TIMESTAMP(6) live FROM publish_reservation
            WHERE task_key=:k AND account_id=:a FOR UPDATE""",k=t["reservation_key"],a=t["account_id"])
        if r and r["live"]:
            settle(s,t,"cancelled")


def transition(s,t,d):
    op,st=d.action,t["status"]
    pid,code=t["project_id"],t["platform"]
    if op in ("reschedule","cancel"):
        check(st in BEFORE,"提交后须先核实结果")
        release(s,t)
        if op=="cancel":
            update(s,t,"cancelled")
        else:
            validate(s,pid,t["variant_id"],t["variant_revision"],t["fingerprint"])
            t.update(due_at=planned(d.due_at),account_id=None,reservation_key=None,external_id=None)
            update(s,t,"queued",wake=t["due_at"])
        return
    check(d.account_id==t["account_id"] and t["account_id"],"账号已变化，请刷新")
    if op=="confirm":
        check(st=="awaiting_confirmation" and d.checked,"请核对账号、授权和最终图文")
        validate(s,pid,t["variant_id"],t["variant_revision"],t["fingerprint"])
        settle(s,t,"submitted")
        t["approval_hash"]=digest(encode([t["fingerprint"],t["account_id"],t["external_id"],t["revision"]]))
        update(s,t,"submitting",wake=now()+timedelta(minutes=30))
    elif op=="submitted":
        check(st=="submitting","请先确认版本和账号")
        update(s,t,"verifying",wake=now()+timedelta(hours=24))
    elif op in ("blocked","unknown"):
        check(st in ("submitting","verifying") and d.note,"请填写具体原因")
        settle(s,t,op)
        update(s,t,op,d.note)
    elif op in ("not_sent","retry"):
        check(st in AFTER and d.checked and d.note,"请核实未发布并填写依据")
        settle(s,t,"cancelled")
        if op=="retry":
            validate(s,pid,t["variant_id"],t["variant_revision"],t["fingerprint"])
            k=uuid4().hex
            pools.reserve(s,pid,code,k,preferred=t["account_id"])
            t.update(reservation_key=k,approval_hash=None)
            lease=s.one("SELECT lease_until FROM publish_reservation WHERE task_key=:k AND account_id=:a",
                        k=k,a=t["account_id"])["lease_until"]
            update(s,t,"awaiting_confirmation",d.note,lease)
        else:
            update(s,t,"cancelled",d.note)
    elif op=="verify":
        check(st in AFTER and d.checked and d.published_at,"请核对公开作品、作者和发布时间")
        work,url=canonical(code,d.url)
        at=utc(d.published_at)
        check(t["due_at"]-timedelta(minutes=1)<=at<=now(),"发布时间须在计划到期后且不晚于当前时间",422)
        try:
            s.execute("""INSERT INTO publish_record(task_id,platform,work_id,url,account_id,author_id,verified_by,published_at)
                VALUES (:id,:platform,:work,:link,:account_id,:external_id,:o,:at)""",**t,work=work,link=url,o=OWNER,at=at)
            settle(s,t,"success",code+":"+work,at)
        except IntegrityError as exc:
            raise HTTPException(409,"该作品已经登记，请勿重复计入") from exc
        update(s,t,"published","人工核实公开作品")


@router.post("/{tid}/actions")
def act(project_id:PositiveInt,tid:PositiveInt,data:Action,key:Key):
    fp=digest(encode(data.model_dump()))
    with transaction() as s:
        t=fetch(s,project_id,tid,True)
        if not duplicate(s,tid,key,fp):
            check(t["revision"]==data.revision,"任务已变化，请刷新后重试")
            transition(s,t,data)
            event(s,t,data.action,key,fp)
        return dict(id=tid,status=t["status"])


@router.get("/{tid}/images/{slot}")
def preview(project_id:PositiveInt,tid:PositiveInt,slot:int):
    check(slot in (0,1),"图片位置无效",404)
    with transaction() as s:
        t=fetch(s,project_id,tid)
    return Response(image(t["payload"]["cards"][slot]),media_type="image/png",
                    headers={"Cache-Control":"private, no-store"})


@router.get("/{tid}/package")
def package(project_id:PositiveInt,tid:PositiveInt):
    with transaction() as s:
        t=fetch(s,project_id,tid)
        check(t["status"] in ("awaiting_confirmation","submitting"),"请先准备任务")
        validate(s,project_id,t["variant_id"],t["variant_revision"],t["fingerprint"])
    buf=io.BytesIO()
    d=t["payload"]
    with zipfile.ZipFile(buf,"w") as z:
        z.writestr("title.txt",d["title"])
        z.writestr("body.md",d["body_md"])
        for i,card in enumerate(d["cards"],1):
            z.writestr(f"{i:02}.png",image(card))
    return Response(buf.getvalue(),media_type="application/zip",
        headers={"Content-Disposition":f"attachment; filename={t['platform']}-{tid}.zip","Cache-Control":"no-store"})


def tick():
    with transaction() as s:
        item=s.one("""SELECT t.id,a.project_id FROM publish_task t JOIN content_article a ON a.id=t.article_id
            JOIN monitor_project p ON p.id=a.project_id WHERE t.wake_at<=UTC_TIMESTAMP(6)
            AND p.archived_at IS NULL AND p.owner_id=:o ORDER BY t.wake_at,t.id LIMIT 1 FOR UPDATE SKIP LOCKED""",o=OWNER)
        if not item:
            return False
        pid=item["project_id"]
        t=fetch(s,pid,item["id"],True)
        st=t["status"]
        if st=="awaiting_confirmation":
            update(s,t,"expired","确认超时，预留已释放，请重新准备")
        elif st in ("submitting","verifying"):
            settle(s,t,"unknown")
            update(s,t,"unknown","超过确认时限，核实结果前暂停本池")
        else:
            try:
                validate(s,pid,t["variant_id"],t["variant_revision"],t["fingerprint"])
            except HTTPException as exc:
                update(s,t,"failed",exc.detail)
            else:
                k=uuid4().hex
                try:
                    aid=pools.reserve(s,pid,t["platform"],k)
                except HTTPException as exc:
                    update(s,t,"waiting",exc.detail,now()+timedelta(minutes=2))
                    if st=="waiting":
                        return True
                else:
                    t.update(account_id=aid,reservation_key=k)
                    lease=s.one("SELECT lease_until FROM publish_reservation WHERE task_key=:k AND account_id=:a",
                                k=k,a=aid)["lease_until"]
                    update(s,t,"awaiting_confirmation",wake=lease)
        event(s,t,"dispatch","worker:"+uuid4().hex,"")
        return True


async def loop():
    while True:
        try:
            if await asyncio.to_thread(tick):
                continue
        except Exception as exc:
            logging.warning("publication: %s",type(exc).__name__)
        await asyncio.sleep(3)


if __name__=="__main__":
    asyncio.run(loop())
