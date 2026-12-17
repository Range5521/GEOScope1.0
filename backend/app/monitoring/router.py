from uuid import uuid4
import json
import unicodedata
from typing import Literal
from fastapi import APIRouter,Depends,Header,HTTPException,Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel,ConfigDict,Field
from sqlalchemy.exc import SQLAlchemyError,IntegrityError
from .db import transaction
from .catalog import (MODELS,LIMIT,AGENT_KEY,project,brands,questions,models,save_project,
                      bump,require,digest,save_names,edit_brand)
from .runs import lookup,history,summary,submit,answer,outputs,pair,items
from .metrics import report


def store(request:Request):
    require(request.headers.get("sec-fetch-site")!="cross-site","仅允许本机访问",403)
    try:
        with transaction() as s:
            yield s
    except IntegrityError:
        raise HTTPException(409,"数据冲突，请检查重复记录")
    except (SQLAlchemyError,RuntimeError):
        raise HTTPException(503,"监测数据库不可用，请检查 MySQL 和迁移状态")


router=APIRouter(prefix="/api/v1/monitoring",tags=["品牌监测"])
S=Depends(store,scope="function")


class Payload(BaseModel):
    model_config=ConfigDict(str_strip_whitespace=True,extra="forbid")


class Project(Payload):
    name:str=Field(min_length=1,max_length=150)
    category:str=Field(default="",max_length=150)
    brand:str=Field(min_length=1,max_length=100)
    domain:str=Field(min_length=1,max_length=500)
    aliases:list[str]=Field(default_factory=list,max_length=30)
    models:list[str]=Field(min_length=1,max_length=20)
    revision:int=0


class Import(Payload):
    lines:list[str]=Field(min_length=1,max_length=1000)
    dry_run:bool=True


class Question(Payload):
    body:str=Field(min_length=1,max_length=4000)
    enabled:bool


class Brand(Payload):
    name:str=Field(min_length=1,max_length=100)
    domain:str=""
    aliases:list[str]=Field(default_factory=list,max_length=50)
    status:Literal["active","excluded"]="active"


class Batch(Payload):
    revision:int
    question_ids:list[int]=Field(min_length=1,max_length=LIMIT)
    model_config_ids:list[int]=Field(min_length=1,max_length=20)


class Merge(Payload):
    target_id:int


def idempotency(idempotency_key:str=Header(min_length=1,max_length=100)):
    return idempotency_key


@router.get("/capabilities")
def caps(s=S):
    w=s.one("SELECT heartbeat_at>UTC_TIMESTAMP()-INTERVAL 35 SECOND AS online FROM monitor_worker WHERE worker_id='local'")
    return dict(models=list(MODELS.values()),limit=LIMIT,worker=bool(w and w["online"]),analysis=bool(AGENT_KEY))


@router.get("/projects")
def projects(s=S):
    return s.rows("""SELECT p.*,b.name brand,b.domain,
        (SELECT COUNT(*) FROM monitor_question WHERE project_id=p.id AND enabled=1) question_count,
        (SELECT GROUP_CONCAT(model_id) FROM monitor_model WHERE project_id=p.id AND enabled=1) models,
        (SELECT MAX(created_at) FROM monitor_run WHERE project_id=p.id) last_run,
        (SELECT status FROM monitor_run WHERE project_id=p.id ORDER BY id DESC LIMIT 1) last_status
        FROM monitor_project p JOIN monitor_brand b ON b.project_id=p.id AND b.role='primary'
        WHERE p.owner_id=1 ORDER BY p.id DESC""")


@router.post("/projects")
def create(d:Project,s=S):
    return save_project(s,d)


@router.get("/projects/{p}")
def detail(p:int,s=S):
    return dict(**project(s,p),brands=brands(s,p),models=models(s,p),questions=questions(s,p),runs=history(s,p))


@router.patch("/projects/{p}")
def edit(p:int,d:Project,s=S):
    return save_project(s,d,p)


@router.post("/projects/{p}/archive")
def archive(p:int,s=S):
    require(not project(s,p,True)["active_run_id"],"执行中不能归档",409)
    require(not s.one("""SELECT t.id FROM publish_task t JOIN content_article a ON a.id=t.article_id
        WHERE a.project_id=:p AND t.status NOT IN ('cancelled','published','failed','expired')
        LIMIT 1 FOR UPDATE""",p=p),"请先结束发布任务或核实未决回执",409)
    require(not s.one("SELECT id FROM diagnosis_run WHERE project_id=:p AND status IN ('queued','running','cancelling','paused','uncertain')",p=p),"请先结束诊断任务",409)
    s.execute("UPDATE monitor_project SET archived_at=UTC_TIMESTAMP() WHERE id=:p",p=p)
    return {"ok":True}


@router.get("/projects/{p}/questions")
def question_list(p:int,s=S):
    project(s,p)
    return questions(s,p)


def qhash(value):
    return digest(unicodedata.normalize("NFKC",value).strip().replace("\r\n","\n"))


@router.post("/projects/{p}/questions/import")
def bulk(p:int,d:Import,s=S):
    pr=project(s,p,True)
    known={qhash(q["body"]) for q in questions(s,p)}
    result=[]
    names=[v for b in brands(s,p) if b["status"]=="active" for v in [b["name"],*b["aliases"]]]
    for line in d.lines:
        h=qhash(line)
        reason="空行" if not line else "超过 4000 字" if len(line)>4000 else "重复" if h in known else ""
        if not reason:
            known.add(h)
            if not d.dry_run:
                s.add("question",project_id=p,body=line,normalized_hash=h)
        result.append(dict(body=line,reason=reason,prompted=any(n.casefold() in line.casefold() for n in names)))
    count=sum(not x["reason"] for x in result)
    if count and not d.dry_run:
        bump(s,p)
    return dict(count=count,rows=result)


@router.patch("/projects/{p}/questions/{q}")
def change_question(p:int,q:int,d:Question,s=S):
    project(s,p,True)
    require(s.execute("UPDATE monitor_question SET body=:b,normalized_hash=:h,enabled=:e WHERE id=:q AND project_id=:p",
                      b=d.body,h=qhash(d.body),e=d.enabled,q=q,p=p).rowcount,"问题不存在",404)
    bump(s,p)
    return {"ok":True}


@router.get("/projects/{p}/brands")
def brand_list(p:int,s=S):
    project(s,p)
    return brands(s,p)


def competitor(s,p,b):
    require(not project(s,p,True)["active_run_id"],"请等当前任务结束",409)
    rows={x["id"]:x for x in brands(s,p) if x["status"]!="merged"}
    require(b in rows and rows[b]["role"]=="competitor","竞品不存在",404)
    return rows


@router.patch("/projects/{p}/brands/{b}")
def change_brand(p:int,b:int,d:Brand,s=S):
    competitor(s,p,b)
    edit_brand(s,p,b,d.name,d.aliases,d.domain)
    s.execute("UPDATE monitor_brand SET status=:st WHERE id=:b",st=d.status,b=b)
    bump(s,p)
    return {"ok":True}


@router.post("/projects/{p}/brands/{b}/merge")
def merge(p:int,b:int,d:Merge,s=S):
    rows=competitor(s,p,b)
    t=d.target_id
    require(t in rows and t!=b and rows[t]["status"]=="active","合并目标无效")
    s.execute("UPDATE monitor_brand_name SET brand_id=:t WHERE brand_id=:b",t=t,b=b)
    s.execute("UPDATE monitor_brand SET status='merged',merged_into=:t WHERE id=:b",t=t,b=b)
    bump(s,p)
    return {"ok":True}


@router.post("/projects/{p}/runs/preview")
def preview(p:int,d:Batch,s=S):
    return submit(s,p,d)


@router.post("/projects/{p}/runs",status_code=202)
def start(p:int,d:Batch,key=Depends(idempotency),s=S):
    return submit(s,p,d,key)


@router.get("/projects/{p}/runs")
def runs(p:int,s=S):
    project(s,p)
    return history(s,p)


@router.get("/runs/{r}")
def progress(r:int,s=S):
    lookup(s,r)
    return summary(s,r)


@router.post("/runs/{r}/cancel")
def cancel(r:int,s=S):
    lookup(s,r)
    s.execute("UPDATE monitor_run SET status='cancelling' WHERE id=:r AND status IN ('queued','running')",r=r)
    return summary(s,r)


@router.post("/runs/{r}/retry",status_code=202)
def retry(r:int,key=Depends(idempotency),s=S):
    return submit(s,lookup(s,r)["project_id"],None,key,r)


@router.get("/runs/{r}/items")
def samples(r:int,s=S):
    lookup(s,r)
    return items(s,r)


@router.get("/items/{i}")
def sample_detail(i:int,s=S):
    row=s.one("SELECT * FROM monitor_item WHERE id=:i",i=i)
    require(row,"样本不存在",404)
    run=lookup(s,row["run_id"])
    q,m=pair(run["snapshot"],row)
    fs=s.rows("SELECT * FROM monitor_fact WHERE item_id=:i",i=i)
    for f in fs:
        f["evidence"]=json.loads(f["evidence"])
    return dict(id=i,status=row["status"],question=q["body"],model=m,answer=answer(s,row["answer_id"]),
                outputs=outputs(s,i),facts=fs,brands=json.loads(run["final_brands"] or "[]"),
                attempts=s.rows("SELECT * FROM monitor_attempt WHERE item_id=:i ORDER BY id",i=i))


@router.get("/runs/{r}/report")
def get_report(r:int,model:str="",natural:bool=False,question:int=0,s=S):
    return report(s,lookup(s,r),model,natural,question)


@router.get("/projects/{p}/trend")
def trend(p:int,model:str="",natural:bool=False,question:int=0,s=S):
    project(s,p)
    result=[]
    for row in s.rows("""SELECT r.id FROM monitor_run r WHERE project_id=:p AND status IN ('succeeded','partial')
        AND NOT EXISTS(SELECT 1 FROM monitor_run c WHERE c.parent_run_id=r.id AND c.status IN ('succeeded','partial'))
        ORDER BY r.finished_at DESC LIMIT 30""",p=p):
        run=lookup(s,row["id"])
        data=report(s,run,model,natural,question)
        result.append(dict(id=row["id"],date=run["finished_at"],metrics=data["brands"][0]["metrics"],signature=data["signature"]))
    return result[::-1]

