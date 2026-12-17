import asyncio
import json
import logging
from fastapi import APIRouter,Depends
from pydantic import Field
from ..monitoring.router import S,Payload,idempotency
from ..monitoring.db import transaction,encode
from ..monitoring.catalog import require,digest
from ..agents.agent_1006 import build_graph,Cancelled
from .router import SELECT,space

router=APIRouter(prefix="/api/v1/knowledge",tags=["知识采集与清洗"])
GRAPH=build_graph()


class Automation(Payload):
    max_chunks:int=Field(default=3,ge=1,le=10)
    max_tokens:int=Field(default=3600,ge=200,le=12000)
    verify:bool=True


class Scope(Payload):
    automation:Automation|None=None
    document_ids:list[int]=Field(min_length=1,max_length=30)
    page_limit:int=Field(default=5,ge=1,le=20)


class Start(Scope):
    preview_hash:str


def prepare(k,d,s):
    space(s,k,True)
    require(len(set(d.document_ids))==len(d.document_ids),"资料重复")
    docs=[]
    for i in d.document_ids:
        doc=s.one(SELECT+" AND src.space_id=:k AND d.id=:i",k=k,i=i)
        require(doc,"资料不属于该库",404)
        docs.append({key:doc[key] for key in ("id","title","version","kind","locator","sha256","byte_count")})
    pages=sum(d.page_limit if x["kind"]=="website" else int(x["kind"]=="url") for x in docs)
    require(pages<=60,"单次最多采集 60 个页面，请减少网站数量或网页上限")
    snap=dict(documents=docs,page_limit=d.page_limit,pages=pages,version="ab-1")
    if d.automation:
        from .mining import AGENT_KEY
        require(AGENT_KEY,"尚未配置 DeepSeek",503)
        require(all(s.one("SELECT allow_llm FROM kb_document WHERE id=:i",i=x["id"])["allow_llm"]
                    for x in docs),"自动构建仅限已授权 DeepSeek 的资料",403)
        snap["automation"]=d.automation.model_dump()
    return dict(**snap,preview_hash=digest(encode(snap)))


@router.post("/spaces/{k}/runs/preview")
def preview(k:int,d:Scope,s=S):
    return prepare(k,d,s)


@router.post("/spaces/{k}/runs",status_code=202)
def create(k:int,d:Start,key=Depends(idempotency),s=S):
    snap=prepare(k,d,s)
    require(snap["preview_hash"]==d.preview_hash,"请重新预览",409)
    old=s.one("SELECT id,fingerprint FROM kb_pipeline_run WHERE space_id=:k AND request_key=:key",k=k,key=key)
    if old:
        require(old["fingerprint"]==d.preview_hash,"请求编号重复",409)
        return dict(id=old["id"])
    require(not s.one("SELECT id FROM kb_pipeline_run WHERE space_id=:k AND status IN ('queued','running','cancelling')",k=k),
            "该库有任务执行中",409)
    r=s.execute("""INSERT INTO kb_pipeline_run(space_id,request_key,snapshot,fingerprint,status)
        VALUES(:k,:key,:v,:h,'queued')""",k=k,key=key,v=encode(snap),h=d.preview_hash).lastrowid
    for i in d.document_ids:
        s.execute("""INSERT INTO kb_pipeline_node(run_id,document_id,stage,status)
            VALUES(:r,:i,'A','queued'),(:r,:i,'B','queued')""",r=r,i=i)
    return dict(id=r)


def lookup(s,r,lock=False):
    row=s.one("""SELECT r.* FROM kb_pipeline_run r JOIN kb_space k ON k.id=r.space_id
               WHERE k.owner_id=1 AND r.id=:r"""+(" FOR UPDATE" if lock else ""),r=r)
    require(row,"任务不存在",404)
    row["snapshot"]=json.loads(row["snapshot"])
    return row


@router.get("/spaces/{k}/runs")
def history(k:int,s=S):
    space(s,k)
    return s.rows("SELECT id,status,created_at FROM kb_pipeline_run WHERE space_id=:k ORDER BY id DESC",k=k)


@router.get("/runs/{r}/nodes")
def nodes(r:int,s=S):
    lookup(s,r)
    rows=s.rows("SELECT * FROM kb_pipeline_node WHERE run_id=:r ORDER BY id",r=r)
    for row in rows:
        row["result"]=json.loads(row["result"] or "{}")
    return rows


@router.get("/runs/{r}")
def progress(r:int,s=S):
    row=lookup(s,r)
    row["nodes"]=nodes(r,s)
    row["captures"]=s.rows("SELECT id,document_id,locator,sha256,byte_count,created_at FROM kb_capture WHERE run_id=:r",r=r)
    return row


@router.get("/runs/{r}/chunks")
def chunks(r:int,after:int=0,s=S):
    lookup(s,r)
    rows=s.rows("""SELECT c.*,a.document_id,a.locator,d.allow_llm,d.allow_embedding FROM kb_chunk c JOIN kb_capture a ON a.id=c.capture_id
        JOIN kb_document d ON d.id=a.document_id
        JOIN kb_pipeline_node n ON n.run_id=a.run_id AND n.document_id=a.document_id AND n.stage='B'
        WHERE a.run_id=:r AND c.id>:after AND n.status IN ('succeeded','partial') ORDER BY c.id LIMIT 21""",r=r,after=after)
    for row in rows:
        row["flags"]=json.loads(row["flags"])
        row["locations"]=json.loads(row["locations"])
    return dict(rows=rows[:20],more=len(rows)>20)


@router.post("/runs/{r}/cancel")
def cancel(r:int,s=S):
    row=lookup(s,r,True)
    require(row["status"] in ("queued","running","cancelling"),"任务已结束",409)
    if row["status"]=="queued":
        finish_cancel(s,r)
    else:
        s.execute("UPDATE kb_pipeline_run SET status='cancelling' WHERE id=:r",r=r)
    return dict(ok=True)


def finish_cancel(s,r):
    s.execute("UPDATE kb_pipeline_node SET status='cancelled' WHERE run_id=:r AND status IN ('running','queued')",r=r)
    s.execute("UPDATE kb_pipeline_run SET status='cancelled',finished_at=UTC_TIMESTAMP(6) WHERE id=:r",r=r)


@router.post("/runs/{r}/retry",status_code=202)
def retry(r:int,s=S):
    row=lookup(s,r,True)
    require(row["status"] in ("failed","partial","cancelled"),"没有可重新执行的节点",409)
    require(not s.one("SELECT id FROM kb_pipeline_run WHERE space_id=:k AND status IN ('queued','running','cancelling')",k=row["space_id"]),"已有任务运行中",409)
    result=s.execute("""UPDATE kb_pipeline_node SET status='queued',started_at=NULL,finished_at=NULL,result=NULL
            WHERE run_id=:r AND status IN ('failed','skipped','cancelled')""",r=r)
    require(result.rowcount,"仅有采集告警，请新建任务重新采集",409)
    s.execute("UPDATE kb_pipeline_run SET status='queued',finished_at=NULL WHERE id=:r",r=r)
    return dict(id=r)


def continue_build(s,r,snap):
    from . import mining
    plan=snap["automation"]
    if s.one("SELECT id FROM kb_extraction WHERE run_id=:r",r=r):
        return
    blocks=s.rows("""SELECT c.id,c.tokens,c.sha256 FROM kb_chunk c
        JOIN kb_capture a ON a.id=c.capture_id JOIN kb_document d ON d.id=a.document_id
        JOIN kb_pipeline_node n ON n.run_id=a.run_id AND n.stage='B' AND n.document_id=d.id
        WHERE a.run_id=:r AND d.allow_llm AND n.status IN ('succeeded','partial')
        AND JSON_LENGTH(c.flags)=0 ORDER BY c.id""",r=r)
    seen=set()
    chosen=[]
    tokens=0
    for c in blocks:
        if c["sha256"] in seen or tokens+c["tokens"]>plan["max_tokens"]:
            continue
        seen.add(c["sha256"])
        chosen.append(c["id"])
        tokens+=c["tokens"]
        if len(chosen)>=plan["max_chunks"]:
            break
    snap["selected"]=chosen
    snap["input_tokens"]=tokens
    s.execute("UPDATE kb_pipeline_run SET snapshot=:snap WHERE id=:r",snap=encode(snap),r=r)
    if chosen:
        selection=mining.Selection(chunk_ids=chosen,confirm=True,verify=plan["verify"])
        mining.enqueue(s,r,selection,"auto-"+str(r),True)


def tick():
    with transaction() as s:
        row=s.one("SELECT * FROM kb_pipeline_run WHERE status='queued' ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED")
        if not row:
            return False
        r=row["id"]
        s.execute("UPDATE kb_pipeline_run SET status='running' WHERE id=:r",r=r)
    snap=json.loads(row["snapshot"])
    try:
        for doc in snap["documents"]:
            GRAPH.invoke(dict(run_id=r,document_id=doc["id"],space_id=row["space_id"],limit=snap["page_limit"]))
    except Cancelled:
        pass
    except Exception:
        logging.error("Knowledge run %s interrupted",r)
    with transaction() as s:
        if lookup(s,r,True)["status"]=="cancelling":
            finish_cancel(s,r)
        else:
            s.execute("UPDATE kb_pipeline_node SET status='failed' WHERE run_id=:r AND status IN ('running','queued')",r=r)
            records=nodes(r,s)
            ok=any(v["stage"]=="B" and v["status"] in ("succeeded","partial") for v in records)
            status="failed" if not ok else "partial" if any(v["status"]!="succeeded" for v in records) else "succeeded"
            s.execute("UPDATE kb_pipeline_run SET status=:st,finished_at=UTC_TIMESTAMP(6) WHERE id=:r",r=r,st=status)
            if ok and snap.get("automation"):
                try:
                    with s.conn.begin_nested():
                        continue_build(s,r,snap)
                except Exception as exc:
                    snap["automation_error"]=type(exc).__name__
                    s.execute("UPDATE kb_pipeline_run SET snapshot=:snap WHERE id=:r",snap=encode(snap),r=r)
    return True


def recover():
    with transaction() as s:
        for row in s.rows("SELECT id,status FROM kb_pipeline_run WHERE status IN ('running','cancelling') FOR UPDATE"):
            if row["status"]=="cancelling":
                finish_cancel(s,row["id"])
            else:
                s.execute("UPDATE kb_pipeline_run SET status='queued' WHERE id=:r",r=row["id"])
                s.execute("UPDATE kb_pipeline_node SET status='queued' WHERE run_id=:r AND status='running'",r=row["id"])


async def loop():
    while True:
        try:
            await asyncio.to_thread(recover)
            while await asyncio.to_thread(tick):
                await asyncio.sleep(0)
        except Exception as exc:
            logging.error("knowledge: %s",type(exc).__name__)
        await asyncio.sleep(2)
