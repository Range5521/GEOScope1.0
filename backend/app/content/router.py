"""Phase 1. All writes complete in a single MySQL transaction."""
from hashlib import sha256
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator

from ..monitoring.db import encode, transaction

def local_request(request: Request):
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "仅允许本机访问")


router = APIRouter(prefix="/api/content", tags=["content"], dependencies=[Depends(local_request)])
OWNER = 1  # Local single-user deployment
Key = Annotated[str, Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9_-]{1,100}$")]
PROJECTS = """SELECT p.id,p.name,b.id brand_id,b.name brand
    FROM monitor_project p JOIN monitor_brand b ON b.project_id=p.id
    WHERE p.owner_id=:owner AND p.archived_at IS NULL AND b.role='primary'"""


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    body_md: str = Field(min_length=1, max_length=100000)

    @model_validator(mode="after")
    def check_text(self):
        if not self.title.strip() or not self.body_md.strip():
            raise ValueError("empty draft")
        return self


class Create(Draft):
    project_id: PositiveInt
    brand_id: PositiveInt
    question_id: PositiveInt | None = None


class Edit(Draft):
    expected_version_id: PositiveInt


class Restore(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version_id: PositiveInt
    restore_version_id: PositiveInt


def require(row):
    if not row:
        raise HTTPException(404, "项目、稿件或版本不存在")
    return row


def project(s, pid):
    return require(s.one(PROJECTS+" AND p.id=:pid", owner=OWNER, pid=pid))


@router.get("/projects")
def projects():
    with transaction() as s:
        return s.rows(PROJECTS+" ORDER BY p.id DESC", owner=OWNER)


@router.get("/topics")
def topics(project_id: PositiveInt):
    with transaction() as s:
        project(s, project_id)
        return s.rows("""SELECT id,body FROM monitor_question
            WHERE project_id=:p AND enabled=1 ORDER BY id DESC""", p=project_id)


@router.get("/articles")
def articles(project_id: PositiveInt, q: str = Query("", max_length=200),
             page: int = Query(1, ge=1, le=1000000)):
    with transaction() as s:
        p = project(s, project_id)
        params = dict(p=project_id, b=p["brand_id"], owner=OWNER, q=q.strip())
        source = """ FROM content_article a JOIN content_version v ON v.id=a.current_version_id
            WHERE a.project_id=:p AND a.brand_id=:b AND a.owner_id=:owner
            AND LOCATE(LOWER(:q),LOWER(v.title))>0"""
        count = s.one("SELECT COUNT(*) total"+source, **params)
        rows = s.rows("""SELECT a.id,a.status,a.updated_at,v.title,v.revision,
            LEFT(v.body_md,90) excerpt"""+source+
            " ORDER BY a.updated_at DESC,a.id DESC LIMIT 20 OFFSET :start",
            start=(page-1)*20, **params)
        return dict(**count, items=rows)


def article(s, p, aid, lock=False):
    return require(s.one("""SELECT a.id,a.current_version_id,a.question_id,a.status
        FROM content_article a WHERE a.id=:a AND a.project_id=:p AND a.brand_id=:b
        AND a.owner_id=:owner""" + (" FOR UPDATE" if lock else ""),
        a=aid, p=p["id"], b=p["brand_id"], owner=OWNER))


def version(s, aid, vid):
    return require(s.one("""SELECT id,title,body_md,revision FROM content_version
        WHERE article_id=:a AND id=:v""", a=aid, v=vid))


@router.get("/articles/{aid}")
def detail(project_id: PositiveInt, aid: PositiveInt, version_id: PositiveInt | None = None):
    with transaction() as s:
        a = article(s, project(s, project_id), aid)
        history = s.rows("""SELECT v.id,v.revision,v.title,v.created_at,r.revision restored_revision
            FROM content_version v LEFT JOIN content_version r ON r.id=v.restored_from
            WHERE v.article_id=:a ORDER BY v.revision DESC""", a=aid)
        from .generation import jobs
        vid = version_id or a["current_version_id"]
        selected = version(s, aid, vid)
        generated = jobs(s, project(s,project_id), vid=vid)
        return dict(**a, history=history, version=selected,
                    generation=generated[0].get("result") if generated else None)


def save(pid, aid, data, key):
    fingerprint = sha256(encode([aid, data.model_dump()]).encode()).hexdigest()
    with transaction() as s:
        p = project(s, pid)
        # The unique key serializes duplicate requests before any article changes.
        params = dict(owner=OWNER, p=pid, k=key)
        s.execute("""INSERT INTO content_generation_task
            (owner_id,project_id,request_key,fingerprint,mode,status)
            VALUES (:owner,:p,:k,:d,'manual','saving') ON DUPLICATE KEY UPDATE id=id""",
            d=fingerprint, **params)
        task = s.one("""SELECT id,fingerprint,version_id FROM content_generation_task
            WHERE owner_id=:owner AND project_id=:p AND request_key=:k FOR UPDATE""", **params)
        if task["fingerprint"] != fingerprint:
            raise HTTPException(409, "请求编号已用于其他内容")
        if task["version_id"]:
            existing = s.one("SELECT article_id FROM content_version WHERE id=:v FOR UPDATE",
                             v=task["version_id"])
            return dict(**existing, version_id=task["version_id"], task_id=task["id"])
        parent, restored, revision = None, None, 1
        if isinstance(data, Create):
            if p["brand_id"] != data.brand_id:
                raise HTTPException(404, "品牌与项目不匹配")
            if data.question_id:
                require(s.one("""SELECT id FROM monitor_question
                    WHERE id=:q AND project_id=:p AND enabled=1""", q=data.question_id, p=pid))
            aid = s.execute("""INSERT INTO content_article(owner_id,project_id,brand_id,question_id)
                VALUES (:owner,:p,:b,:q)""", owner=OWNER, p=pid, b=data.brand_id,
                q=data.question_id).lastrowid
        else:
            parent = article(s, p, aid, lock=True)["current_version_id"]
            if parent != data.expected_version_id:
                raise HTTPException(409, "稿件已有新版本，请先复制保留本地内容，再重新打开稿件")
            revision = version(s, aid, parent)["revision"] + 1
            if isinstance(data, Restore):
                restored = data.restore_version_id
                source = version(s, aid, restored)
                data = Draft(title=source["title"], body_md=source["body_md"])
        vid = s.execute("""INSERT INTO content_version
            (article_id,revision,parent_id,restored_from,title,body_md)
            VALUES (:a,:r,:parent,:source,:title,:body)""", a=aid, r=revision, parent=parent,
            source=restored, title=data.title, body=data.body_md).lastrowid
        s.execute("UPDATE content_article SET current_version_id=:v,status='draft' WHERE id=:a", v=vid, a=aid)
        s.execute("""UPDATE content_generation_task SET status='completed',version_id=:v
            WHERE id=:t""", v=vid, t=task["id"])
        return dict(article_id=aid, version_id=vid, task_id=task["id"])


@router.post("/articles", status_code=201)
def create(data: Create, key: Key):
    return save(data.project_id, None, data, key)


@router.post("/articles/{aid}/versions", status_code=201)
def update(project_id: PositiveInt, aid: PositiveInt, data: Edit | Restore, key: Key):
    return save(project_id, aid, data, key)


@router.get("/tasks/{tid}")
def task(project_id: PositiveInt, tid: PositiveInt):
    with transaction() as s:
        from .generation import jobs
        generated = jobs(s,project(s,project_id),tid=tid)
        if generated:
            return generated[0]
        return require(s.one("""SELECT t.id,t.status,t.mode,t.version_id,v.article_id,t.created_at
            FROM content_generation_task t JOIN content_version v ON v.id=t.version_id
            WHERE t.id=:i AND t.owner_id=:owner AND t.project_id=:p""", i=tid, owner=OWNER, p=project_id))
