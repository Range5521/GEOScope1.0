import asyncio
import json
import logging
import os
from typing import Literal
from fastapi import APIRouter, Depends
from pydantic import Field

from .monitoring.db import transaction, encode
from .monitoring.catalog import AGENT_KEY, brands, project, questions, require
from .monitoring.router import Payload, S, Import, bulk, idempotency, qhash
from .agents import agent_1004 as agent
from .knowledge.linked import topics

router = APIRouter(prefix="/api/v1/keywords/projects/{p}/runs", tags=["关键词挖掘"])
KEY = os.getenv("AGENT_1004_DEEPSEEK_API_KEY") or AGENT_KEY


class Task(Payload):
    category: str = Field(min_length=1, max_length=150)
    seeds: str = Field(default="", max_length=500)
    mode: Literal["natural","targeted"] = "natural"
    count: int = Field(default=10, ge=1, le=30)


class Edit(Payload):
    version: int
    keyword: str = Field(min_length=2, max_length=80)
    question: str = Field(min_length=6, max_length=300)


class Selection(Payload):
    version: int
    ids: list[str] = Field(min_length=1, max_length=30)
    dry_run: bool = True


def active(s,p):
    return [{k:b[k] for k in ("name","aliases","role","domain")} for b in brands(s,p) if b["status"]=="active"]


@router.post("", status_code=202)
def create(p:int, d:Task, key=Depends(idempotency), s=S):
    project(s,p,True)
    prior = s.one("SELECT id FROM monitor_keyword_run WHERE project_id=:p AND request_key=:k",p=p,k=key)
    if prior:
        return prior
    require(KEY,"请配置后端 DeepSeek 密钥",503)
    require(not s.one("SELECT id FROM monitor_keyword_run WHERE project_id=:p AND status IN ('queued','running')",p=p),
            "该项目已有挖掘任务",409)
    ctx = dict(**d.model_dump(), brands=active(s,p), existing=[q["body"][:300] for q in questions(s,p)[-50:]])
    return dict(id=s.add("keyword_run", project_id=p, request_key=key, status="queued",
                         model=agent.MODEL, state=encode(agent.initial(ctx))))


@router.get("")
def history(p:int,s=S):
    project(s,p)
    return s.rows("SELECT id,status,created_at FROM monitor_keyword_run WHERE project_id=:p ORDER BY id DESC",p=p)


def load(s,p,r,version=None):
    writing = version is not None
    project(s,p,writing)
    row = s.one("SELECT * FROM monitor_keyword_run WHERE project_id=:p AND id=:r"+(" FOR UPDATE" if writing else ""),p=p,r=r)
    require(row,"批次不存在",404)
    if writing:
        require(row["version"]==version and row["status"] not in ("queued","running"),"数据已变化，请刷新",409)
    row["state"] = json.loads(row["state"])
    return row


@router.get("/{r}")
def detail(p:int,r:int,s=S):
    return load(s,p,r)


def save(s,r,state,status):
    s.execute("""UPDATE monitor_keyword_run SET state=:data,status=:status,version=version+1
                 WHERE id=:r""",data=encode(state),status=status,r=r)


@router.patch("/{r}/items/{item}")
def edit(p:int,r:int,item:str,d:Edit,s=S):
    row = load(s,p,r,d.version)
    state = row["state"]
    old = state["accepted"].get(item) or state["review"].get(item)
    require(old and not old.get("question_id"),"条目不可编辑")
    changes = d.model_dump(exclude={"version"})
    issue = agent.check(changes,dict(state["context"],brands=active(s,p)),
                        {agent.norm(v["question"]) for k,v in state["accepted"].items() if k!=item})
    require(not issue,issue)
    state["review"].pop(item,None)
    state["accepted"][item] = dict(**changes, intent=old.get("intent",""), edited=True, action="人工确认")
    save(s,r,state,"partial" if state["review"] or state["error"] else "completed")
    return {"ok":True}


@router.post("/{r}/import")
def transfer(p:int,r:int,d:Selection,s=S):
    row = load(s,p,r,d.version)
    state = row["state"]
    require(len(set(d.ids))==len(d.ids),"重复编号")
    entries = [state["accepted"].get(k) for k in d.ids]
    require(all(v and not v.get("question_id") for v in entries),"包含不可导入的问题",409)
    ctx = dict(state["context"],brands=active(s,p))
    for entry in entries:
        issue = agent.check(entry,ctx,set())
        require(not issue,issue)
    result = bulk(p,Import(lines=[v["question"] for v in entries],dry_run=d.dry_run),s)
    if not d.dry_run and result["count"]:
        mapping = {qhash(q["body"]):q["id"] for q in questions(s,p)}
        for entry, outcome in zip(entries,result["rows"]):
            if not outcome["reason"]:
                entry["question_id"] = mapping[qhash(entry["question"])]
        save(s,r,state,row["status"])
    return result


async def tick():
    with transaction() as s:
        row = s.one("""SELECT * FROM monitor_keyword_run WHERE status='queued'
                       ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED""")
        if not row:
            return False
        r = row["id"]
        state = json.loads(row["state"])
        if s.one("SELECT archived_at FROM monitor_project WHERE id=:p",p=row["project_id"])["archived_at"]:
            save(s,r,dict(state,error="项目已归档"),"failed")
            return True
        knowledge=topics(s,row["project_id"])
        if knowledge:
            state["context"]["knowledge"]=knowledge
        save(s,r,state,"running")
    try:
        ask=agent.client(KEY,row["model"])
        async def guarded(prompt,schema,payload):
            if knowledge:
                with transaction() as s:
                    require(topics(s,row["project_id"])==knowledge,"绑定知识已变化，请重新生成",409)
            return await ask(prompt,schema,payload)
        graph = agent.build_graph(guarded)
        async for change in graph.astream(state, {"recursion_limit":10},stream_mode="updates"):
            for update in change.values():
                state.update(update)
            with transaction() as s:
                save(s,r,state,"running")
    except Exception as exc:
        state["error"] = "生成或审核中断，请检查模型配置和网络 · "+type(exc).__name__
    status = ("partial" if state["accepted"] else "failed") if state["error"] else (
        ("partial" if state["accepted"] else "needs_review") if state["review"] else "completed")
    with transaction() as s:
        save(s,r,state,status)
    return True


async def loop():
    # Called only while the monitoring worker owns the MySQL advisory lock.
    while True:
        try:
            with transaction() as s:
                for row in s.rows("SELECT id,state FROM monitor_keyword_run WHERE status='running' FOR UPDATE"):
                    state = json.loads(row["state"])
                    state["error"] = "后台任务中断，未自动重发计费请求"
                    save(s,row["id"],state,"partial" if state["accepted"] else "failed")
            while await tick():
                await asyncio.sleep(0)
        except Exception as exc:
            logging.error("keywords: %s",type(exc).__name__)
        await asyncio.sleep(2)
