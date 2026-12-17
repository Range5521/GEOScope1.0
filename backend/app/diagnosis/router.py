import json
from datetime import datetime, timezone
from typing import Literal
from fastapi import APIRouter, Depends, Response
from pydantic import Field

from ..monitoring.router import S, Payload, idempotency
from ..monitoring.catalog import AGENT_KEY, project, brands, require, digest
from ..monitoring.db import encode
from .data import prepare, samples
from .worker import MODEL
from .pdf import render

router=APIRouter(prefix="/api/v1/diagnosis",tags=["智能诊断"])


class Scope(Payload):
    run_ids:list[int]=Field(min_length=1,max_length=100)
    mode:Literal["basic","deep"]
    competitor_ids:list[int]=Field(default_factory=list,max_length=5)
    natural_only:bool=False


class Start(Scope):
    preview_hash:str


class Control(Payload):
    version:int
    confirm:bool=False
    extra:int=Field(default=0,ge=0,le=500000)


class Change(Payload):
    version:int
    status:str
    action:str=Field(min_length=2,max_length=1000)
    note:str=Field(default="",max_length=500)


def read(s,r,write=False):
    row=s.one("SELECT * FROM diagnosis_run WHERE id=:r AND owner_id=1",r=r)
    require(row,"诊断不存在",404)
    project(s,row["project_id"],write)
    if write:
        row=s.one("SELECT * FROM diagnosis_run WHERE id=:r FOR UPDATE",r=r)
    for k in ("snapshot","state"):
        row[k]=json.loads(row[k])
    return row


@router.get("/projects/{p}/sources")
def options(p:int,s=S):
    project(s,p)
    return dict(brands=[b for b in brands(s,p) if b["status"]=="active"],
                runs=s.rows("""SELECT r.id,r.finished_at,r.status,COUNT(*) valid FROM monitor_run r
                JOIN monitor_item i ON i.run_id=r.id JOIN monitor_answer a ON a.id=i.answer_id
                WHERE r.project_id=:p AND r.status IN ('partial','succeeded') AND a.payload->>'$.search_status'='executed'
                GROUP BY r.id ORDER BY r.id DESC""",p=p))


@router.post("/projects/{p}/preview")
def preview(p:int,d:Scope,s=S):
    snap=prepare(s,p,d)
    return {k:v for k,v in snap.items() if k not in ("items","groups")}


@router.post("/projects/{p}/runs",status_code=202)
def create(p:int,d:Start,key=Depends(idempotency),s=S):
    project(s,p,True)
    fingerprint=digest(encode(d.model_dump()))
    old=s.one("SELECT * FROM diagnosis_run WHERE project_id=:p AND request_key=:k",p=p,k=key)
    if old:
        require(old["fingerprint"]==fingerprint,"请求编号重复",409)
        return dict(id=old["id"],status=old["status"])
    require(AGENT_KEY,"请配置 DeepSeek",503)
    snap=prepare(s,p,d)
    require(snap["preview_hash"]==d.preview_hash,"范围发生变化，请重新预览",409)
    r=s.execute("""INSERT INTO diagnosis_run(project_id,request_key,fingerprint,status,snapshot,state)
                   VALUES(:p,:k,:f,'queued',:snap,:state)""",p=p,k=key,f=fingerprint,snap=encode(snap),
                   state=encode(dict(limit=150000,used=0,model=MODEL,errors=[],keys={}))).lastrowid
    for mid,sig in snap["signatures"].items():
        s.execute("INSERT INTO diagnosis_run_source(diagnosis_id,monitor_run_id,signature) VALUES(:r,:m,:sig)",r=r,m=mid,sig=sig)
    return dict(id=r,status="queued")


@router.get("/projects/{p}/runs")
def history(p:int,s=S):
    project(s,p)
    return s.rows("SELECT id,status,created_at,snapshot->>'$.mode' AS mode FROM diagnosis_run WHERE project_id=:p ORDER BY id DESC",p=p)


@router.get("/runs/{r}")
def progress(r:int,s=S):
    row=read(s,r)
    row["snapshot"].pop("items")
    row["nodes"]=nodes(r,s)
    return row


@router.get("/runs/{r}/nodes")
def nodes(r:int,s=S):
    read(s,r)
    return s.rows("SELECT node,status,tokens,elapsed_ms FROM diagnosis_node WHERE diagnosis_id=:r ORDER BY id",r=r)


@router.post("/runs/{r}/cancel")
def cancel(r:int,d:Control,s=S):
    row=read(s,r,True)
    require(row["version"]==d.version and row["status"] in ("queued","running","paused","uncertain"),"状态已变化",409)
    s.execute("UPDATE diagnosis_run SET status=IF(status='running','cancelling','cancelled'),version=version+1 WHERE id=:r",r=r)
    return {"ok":True}


@router.post("/runs/{r}/retry")
def retry(r:int,d:Control,key=Depends(idempotency),s=S):
    row=read(s,r,True)
    state=row["state"]
    if key in state["keys"]:
        require(state["keys"][key]==d.model_dump(),"请求编号重复",409)
        return {"ok":True}
    require(d.confirm and row["version"]==d.version and row["status"] in ("failed","paused","uncertain"),"请核对当前状态并确认费用",409)
    state["keys"][key]=d.model_dump()
    state["limit"]+=d.extra
    state["errors"]=[]
    s.execute("UPDATE diagnosis_run SET status='queued',state=:v,version=version+1 WHERE id=:r",r=r,v=encode(state))
    return {"ok":True}


@router.get("/runs/{r}/issues")
def issues(r:int,s=S):
    read(s,r)
    return [dict(id=v["id"],**json.loads(v["payload"]),evidence=evidence(v["id"],s))
            for v in s.rows("SELECT id,payload FROM diagnosis_issue WHERE diagnosis_id=:r ORDER BY id",r=r)]


@router.get("/issues/{i}/evidence")
def evidence(i:int,s=S):
    row=s.one("SELECT diagnosis_id FROM diagnosis_issue WHERE id=:i",i=i)
    require(row,"问题不存在",404)
    read(s,row["diagnosis_id"])
    return [json.loads(v["payload"]) for v in s.rows("SELECT payload FROM diagnosis_evidence WHERE issue_id=:i",i=i)]


@router.get("/runs/{r}/report")
def report(r:int,s=S):
    row=read(s,r)
    rec=s.one("SELECT sections FROM diagnosis_report WHERE diagnosis_id=:r",r=r)
    require(rec,"报告尚未生成",409)
    snap=row["snapshot"]
    return dict(**json.loads(rec["sections"]),issues=issues(r,s),samples=samples(s,snap),
                project=snap["project"],mode=snap["mode"],runs=snap["run_ids"],created=str(row["created_at"]))


@router.get("/runs/{r}/report.pdf")
def pdf(r:int,s=S):
    return Response(render(report(r,s)),media_type="application/pdf",
                    headers={"Content-Disposition":f"attachment; filename=GEO-{r}.pdf"})


@router.get("/projects/{p}/tasks")
def tasks(p:int,s=S):
    project(s,p)
    rows=s.rows("""SELECT t.* FROM optimization_task t JOIN diagnosis_run r ON t.diagnosis_id=r.id
                   WHERE r.project_id=:p ORDER BY t.id DESC""",p=p)
    return [dict(**{k:v for k,v in row.items() if k not in ("payload","history")},
                 **json.loads(row["payload"]),history=json.loads(row["history"])) for row in rows]


NEXT={"draft":["pending","ignored"],"pending":["doing"],"doing":["verify"],
      "verify":["done","improve"],"improve":["doing"]}


def update(s,t,d,key=None):
    task=s.one("SELECT * FROM optimization_task WHERE id=:t",t=t)
    require(task,"任务不存在",404)
    read(s,task["diagnosis_id"],True)
    task=s.one("SELECT * FROM optimization_task WHERE id=:t FOR UPDATE",t=t)
    logs=json.loads(task["history"])
    for log in logs:
        if key and log["key"]==key:
            require(log["request"]==d.model_dump(),"请求编号重复",409)
            return {"ok":True}
    require(task["version"]==d.version and d.status in NEXT.get(task["status"],[]),"不允许该状态变更",409)
    require(d.status!="pending" or key,"请确认草案",409)
    body=json.loads(task["payload"])
    body["action"]=d.action
    logs.append(dict(key=key,request=d.model_dump(),at=datetime.now(timezone.utc).isoformat()))
    s.execute("""UPDATE optimization_task SET status=:st,version=version+1,payload=:v,history=:h
                 WHERE id=:t""",st=d.status,v=encode(body),h=encode(logs),t=t)
    return {"ok":True}


@router.post("/issues/{i}/tasks")
def confirm(i:int,d:Change,key=Depends(idempotency),s=S):
    row=s.one("SELECT id FROM optimization_task WHERE issue_id=:i",i=i)
    require(row and d.status=="pending","草案不存在",404)
    return update(s,row["id"],d,key)


@router.patch("/tasks/{t}")
def change(t:int,d:Change,s=S):
    return update(s,t,d)
