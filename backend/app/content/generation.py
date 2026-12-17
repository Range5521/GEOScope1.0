"""Creation inputs and durable one-task-per-article batches."""
import json
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator

from .router import OWNER, Key, project, require, article, version, local_request
from ..monitoring.db import encode, transaction
from ..monitoring.catalog import digest
from ..providers import hostname
from ..agents.agent_1007 import read_excerpt

router = APIRouter(prefix="/api/content", tags=["content"], dependencies=[Depends(local_request)])


@router.get("/knowledge")
def knowledge(project_id: PositiveInt):
    from ..knowledge.linked import bound
    with transaction() as s:
        project(s,project_id)
        kb = bound(s,project_id)
        return dict(space_id=kb.k if kb else None,
                    count=sum(bool(x["allow_llm"]) for x in kb.rows.values()) if kb else 0)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Reference(Input):
    project_id: PositiveInt
    origin: Literal["detection","monitor","manual"]
    sample_id: PositiveInt | None = None
    title: str = Field(min_length=1, max_length=300)
    url: str = Field(default="", max_length=2000)
    cited: bool | None = None
    excerpt: str = Field(default="", max_length=6000)


def sources(s, pid, sample_id=None):
    result = []
    rows = s.rows("""SELECT i.id,a.payload FROM monitor_item i JOIN monitor_run r ON i.run_id=r.id
        JOIN monitor_answer a ON i.answer_id=a.id WHERE r.project_id=:pid AND (:id IS NULL OR i.id=:id)
        ORDER BY i.id DESC LIMIT 50""", pid=pid, id=sample_id)
    seen = set()
    for row in rows:
        for item in json.loads(row["payload"]).get("sources", []):
            url = item["url"]
            if hostname(url) and url not in seen and len(url)<=2000:
                result.append(dict(sample_id=row["id"], url=url, title=(item["title"] or url)[:300],
                                   cited=bool(item["cited"]), origin="monitor"))
                seen.add(url)
    return result


def reference(s, p, rid):
    return require(s.one("""SELECT id,title,url,excerpt,origin,sample_id,cited,created_at FROM content_reference
        WHERE id=:i AND owner_id=:o AND project_id=:p AND brand_id=:b""",
        i=rid, o=OWNER, p=p["id"], b=p["brand_id"]))


@router.get("/references")
def references(project_id: PositiveInt):
    with transaction() as s:
        p = project(s, project_id)
        saved = s.rows("""SELECT id,title,url,cited,origin,sample_id FROM content_reference
            WHERE owner_id=:o AND project_id=:p AND brand_id=:b ORDER BY id DESC LIMIT 100""",
            o=OWNER, p=project_id, b=p["brand_id"])
        return dict(saved=saved, candidates=sources(s, project_id))


@router.post("/references")
def save_reference(data: Reference):
    if (data.url and not hostname(data.url)) or not (data.url or data.excerpt):
        raise HTTPException(422, "请提供公开网址或获准使用的文章")
    with transaction() as s:
        p = project(s, data.project_id)
        if data.origin == "monitor":
            if not data.sample_id:
                raise HTTPException(422, "缺少监测样本")
            src = require(next((x for x in sources(s, data.project_id, data.sample_id) if x["url"]==data.url), None))
            data.cited = src["cited"]
            data.title = src["title"]
        else:
            data.sample_id = None
        rid = s.execute("""INSERT INTO content_reference
            (project_id,brand_id,owner_id,origin,sample_id,title,url,cited,excerpt,digest)
            VALUES (:project_id,:b,:o,:origin,:sample_id,:title,:url,:cited,:excerpt,:d)
            ON DUPLICATE KEY UPDATE id=LAST_INSERT_ID(id)""", **data.model_dump(),
            b=p["brand_id"], o=OWNER, d=digest(encode(data.model_dump()))).lastrowid
        return {"id":rid}


@router.get("/references/{rid}")
def preview(project_id: PositiveInt, rid: PositiveInt):
    with transaction() as s:
        ref = reference(s, project(s, project_id), rid)
    if not ref["excerpt"]:
        try:
            ref["excerpt"] = read_excerpt(ref["url"])["excerpt"]
        except Exception as exc:
            raise HTTPException(422, "网页无法读取或不允许访问，可粘贴获准使用的文章片段") from exc
        with transaction() as s:
            s.execute("UPDATE content_reference SET excerpt=:x WHERE id=:i AND excerpt=''", x=ref["excerpt"], i=rid)
            ref = reference(s, project(s, project_id), rid)
    return ref


class Item(Input):
    mode: Literal["knowledge","manual","reference"]
    topic: str = Field(min_length=1,max_length=500)
    audience: str = Field(default="",max_length=150)
    keywords: str = Field(default="",max_length=200)
    genre: str = Field(default="行业科普",max_length=40)
    intensity: Literal["L1","L2","L3","L4"] = "L2"
    allow_web: bool = False
    semantic: bool = False
    article_id: PositiveInt | None = None
    version_id: PositiveInt | None = None
    reference_id: PositiveInt | None = None
    rights_confirmed: bool = False
    question_id: PositiveInt | None = None

    @model_validator(mode="after")
    def check_mode(self):
        if self.mode=="reference" and not (self.reference_id and self.rights_confirmed):
            raise ValueError("reference permission")
        if self.mode=="manual" and not (self.article_id and self.version_id):
            raise ValueError("manual version")
        if self.mode!="manual" and (self.article_id or self.version_id):
            raise ValueError("unexpected version")
        if self.mode!="reference" and self.reference_id:
            raise ValueError("unexpected reference")
        return self


class Batch(Input):
    project_id: PositiveInt
    brand_id: PositiveInt
    items: list[Item] = Field(min_length=1,max_length=10)


@router.post("/batches", status_code=202)
def submit(data: Batch, key: Key):
    with transaction() as s:
        p = project(s, data.project_id)
        if p["brand_id"] != data.brand_id:
            raise HTTPException(404,"项目品牌不匹配")
        fingerprint = digest(encode(data.model_dump()))
        bid = s.execute("""INSERT INTO content_batch(owner_id,project_id,brand_id,request_key,fingerprint)
            VALUES (:o,:p,:b,:k,:d) ON DUPLICATE KEY UPDATE id=LAST_INSERT_ID(id)""",
            o=OWNER,p=p["id"],b=p["brand_id"],k=key,d=fingerprint).lastrowid
        if s.one("SELECT fingerprint FROM content_batch WHERE id=:i FOR UPDATE",i=bid)["fingerprint"] != fingerprint:
            raise HTTPException(409,"批次编号已使用")
        ids = [x["task_id"] for x in s.rows("SELECT task_id FROM content_job WHERE batch_id=:i ORDER BY task_id FOR UPDATE",i=bid)]
        if ids:
            return dict(batch_id=bid, task_ids=ids)
        for item in data.items:
            if item.question_id:
                require(s.one("SELECT id FROM monitor_question WHERE id=:i AND project_id=:p AND enabled=1",
                              i=item.question_id,p=p["id"]))
            if item.mode=="reference" and not reference(s,p,item.reference_id)["excerpt"]:
                raise HTTPException(422,"请先预览文章")
            if item.mode=="manual":
                a = article(s,p,item.article_id)
                if item.version_id != a["current_version_id"]:
                    raise HTTPException(409,"请重新打开最新稿件")
                if len(version(s,a["id"],item.version_id)["body_md"])>12000:
                    raise HTTPException(422,"手动润色限 12000 字，请先拆分长文")
            tid = s.execute("""INSERT INTO content_generation_task(owner_id,project_id,request_key,fingerprint,mode,status)
                VALUES (:o,:p,:k,:d,:m,'queued')""", o=OWNER,p=p["id"],k="ai:"+uuid4().hex,
                d=fingerprint,m=item.mode).lastrowid
            s.execute("""INSERT INTO content_job(task_id,batch_id,input_json,node,trace)
                VALUES (:i,:b,:x,'等待执行','[]')""",i=tid,b=bid,x=encode(item.model_dump()))
            ids.append(tid)
        return dict(batch_id=bid, task_ids=ids)


def jobs(s, p, bid=None, tid=None, vid=None):
    rows = s.rows("""SELECT t.id,t.mode,t.status,j.batch_id,t.version_id,v.article_id,
        j.node,j.message,j.tokens,j.attempt,j.trace,j.input_json,j.result_json,t.created_at
        FROM content_job j JOIN content_generation_task t ON t.id=j.task_id
        JOIN content_batch b ON b.id=j.batch_id LEFT JOIN content_version v ON v.id=t.version_id
        WHERE t.project_id=:p AND t.owner_id=:o AND b.brand_id=:brand
        AND (:b IS NULL OR j.batch_id=:b) AND (:i IS NULL OR t.id=:i) AND (:v IS NULL OR t.version_id=:v)
        ORDER BY t.id DESC LIMIT 100""",p=p["id"],o=OWNER,brand=p["brand_id"],b=bid,i=tid,v=vid)
    for row in rows:
        row["topic"] = json.loads(row.pop("input_json"))["topic"]
        row["trace"] = json.loads(row["trace"])
        result = row.pop("result_json")
        if result and (tid or vid):
            row["result"] = json.loads(result)
    return rows


@router.get("/batches")
def recent(project_id: PositiveInt):
    with transaction() as s:
        return jobs(s,project(s,project_id))


@router.get("/batches/{bid}")
def batch(project_id: PositiveInt, bid: PositiveInt):
    with transaction() as s:
        return require(jobs(s,project(s,project_id),bid=bid))


class Action(Input):
    attempt: int = Field(ge=0)
    supplement: str = Field(default="",max_length=1000)


@router.post("/tasks/{tid}/{action}")
def change(project_id: PositiveInt, tid: PositiveInt, action: Literal["resume","cancel"], data: Action):
    with transaction() as s:
        p = project(s, project_id)
        row = require(s.one("""SELECT t.status,j.attempt,j.input_json FROM content_generation_task t
            JOIN content_job j ON t.id=j.task_id JOIN content_batch b ON j.batch_id=b.id
            WHERE t.id=:i AND t.project_id=:p AND t.owner_id=:o AND b.brand_id=:b FOR UPDATE""",
            i=tid,p=p["id"],o=OWNER,b=p["brand_id"]))
        resume = action=="resume"
        if data.attempt!=row["attempt"] or row["status"] in ("completed","cancelled") or (
                resume and row["status"] not in ("paused","failed")):
            raise HTTPException(409,"任务已变化，请刷新")
        payload = json.loads(row["input_json"])
        if data.supplement:
            payload["supplement"] = data.supplement
        status = "queued" if resume else "cancelled"
        s.execute("UPDATE content_generation_task SET status=:st WHERE id=:i",st=status,i=tid)
        s.execute("""UPDATE content_job SET node=:node,input_json=:x,lease_until=NULL,message=NULL
            WHERE task_id=:i""",node="等待执行" if resume else "已取消",x=encode(payload),i=tid)
        return {"status":status}
