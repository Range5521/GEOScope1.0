"""Candidate-only continuation of Agent 1006. No calls on ingestion."""
import asyncio
import re
import time
import json
import logging
from typing import TypedDict
from collections import Counter
from uuid import uuid4

from fastapi import APIRouter,Depends
from langgraph.graph import StateGraph,START,END
from pydantic import Field
from . import extract as ex, vectors
from .pipeline import lookup
from ..monitoring.catalog import AGENT_KEY,require
from ..monitoring.db import encode,transaction
from ..monitoring.router import S,Payload,idempotency

router=APIRouter(prefix="/api/v1/knowledge",tags=["候选知识"])


class Selection(Payload):
    chunk_ids:list[int]=Field(min_length=1,max_length=10)
    semantic:bool=False
    verify:bool=False
    confirm:bool=False


def source(s,r,i):
    row=s.one("""SELECT c.id,c.body,c.tokens,c.sha256,c.locations,c.flags,a.locator,d.id document_id,
        d.version,d.allow_llm,d.allow_embedding,src.title FROM kb_chunk c
        JOIN kb_capture a ON a.id=c.capture_id JOIN kb_document d ON d.id=a.document_id
        JOIN kb_source src ON src.id=d.source_id JOIN kb_pipeline_run p ON p.id=a.run_id AND p.space_id=src.space_id
        JOIN kb_pipeline_node n ON n.run_id=p.id AND n.stage='B' AND n.document_id=d.id
        WHERE c.id=:i AND p.id=:r AND n.status IN ('succeeded','partial')""",i=i,r=r)
    require(row,"文本块不属于当前清洗任务",404)
    require(row["allow_llm"],"未授权 DeepSeek，请另存已授权版本后重新清洗",403)
    return row


def job(s,j,lock=False):
    row=s.one("SELECT * FROM kb_extraction WHERE id=:j"+(" FOR UPDATE" if lock else ""),j=j)
    require(row,"抽取任务不存在",404)
    lookup(s,row["run_id"])
    for k in ("snapshot","usage_data"):
        row[k]=json.loads(row[k])
    return row


@router.post("/runs/{r}/extractions",status_code=202)
def create(r:int,d:Selection,key=Depends(idempotency),s=S):
    return enqueue(s,r,d,key,False)


def enqueue(s,r,d,key,auto):
    run=lookup(s,r,True)
    require(run["status"] in ("succeeded","partial"),"请等待清洗完成",409)
    require(d.confirm and len(set(d.chunk_ids))==len(d.chunk_ids),"请核对授权及文本块")
    old=s.one("SELECT * FROM kb_extraction WHERE run_id=:r AND request_key=:k",r=r,k=key)
    if old:
        require(Selection(**json.loads(old["snapshot"])["input"])==d,"请求编号重复",409)
        return dict(id=old["id"])
    selected=[source(s,r,i) for i in d.chunk_ids]
    require(not d.semantic or all(x["allow_embedding"] for x in selected),"选中资料未全部授权千问",403)
    require(AGENT_KEY and (not d.semantic or vectors.KEY),"请先配置模型密钥",503)
    require(not s.one("SELECT id FROM kb_extraction WHERE run_id=:r AND status IN ('queued','running','cancelling')",r=r),
            "已有抽取任务运行中",409)
    snap=dict(input=d.model_dump(),model=ex.MODEL,embedding=vectors.MODEL,dim=vectors.DIM,
              auto=auto,version="cd-2",space_id=run["space_id"])
    usage=dict(done=[],rejected=[],deepseek=0,qwen=0,counts={})
    j=s.execute("""INSERT INTO kb_extraction(run_id,request_key,status,stage,snapshot,usage_data)
        VALUES(:r,:k,'queued','C',:snap,:usage)""",r=r,k=key,snap=encode(snap),usage=encode(usage)).lastrowid
    return dict(id=j)


@router.get("/runs/{r}/extractions")
def history(r:int,s=S):
    lookup(s,r)
    return s.rows("SELECT id,status,created_at FROM kb_extraction WHERE run_id=:r ORDER BY id DESC",r=r)


def candidates(s,j):
    rows=s.rows("""SELECT id,chunk_id,kind,payload,resolution FROM kb_candidate
        WHERE extraction_id=:j AND JSON_EXTRACT(resolution,'$.restore_from') IS NULL ORDER BY id""",j=j)
    for row in rows:
        row["payload"]=json.loads(row["payload"])
        row["resolution"]=json.loads(row["resolution"] or "null")
    return rows


@router.get("/extractions/{j}")
def detail(j:int,s=S):
    row=job(s,j)
    row["items"]=candidates(s,j)
    row["sources"]={}
    for i in row["snapshot"]["input"]["chunk_ids"]:
        chunk=source(s,row["run_id"],i)
        chunk["locations"]=json.loads(chunk["locations"])
        row["sources"][str(i)]=chunk
    return row


@router.post("/extractions/{j}/cancel")
def cancel(j:int,s=S):
    row=job(s,j,True)
    require(row["status"] in ("queued","running"),"状态已变化",409)
    s.execute("UPDATE kb_extraction SET status=IF(status='queued','cancelled','cancelling') WHERE id=:j",j=j)
    return dict(ok=True)


@router.post("/extractions/{j}/retry",status_code=202)
def retry(j:int,d:Selection,s=S):
    row=job(s,j,True)
    require(row["status"] in ("uncertain","failed","cancelled") and d==Selection(**row["snapshot"]["input"]),
            "请核对任务及重复计费风险",409)
    require(not s.one("SELECT id FROM kb_extraction WHERE run_id=:r AND status IN ('queued','running','cancelling')",r=row["run_id"]),
            "已有任务运行中",409)
    s.execute("UPDATE kb_extraction SET status='queued',error=NULL,finished_at=NULL WHERE id=:j",j=j)
    return dict(id=j)


class Context(TypedDict,total=False):
    id:int
    run_id:int
    snapshot:dict
    usage_data:dict
    candidate_ids:list[int]


class Stopped(Exception):
    pass


def check(j):
    with transaction() as s:
        if s.one("SELECT status FROM kb_extraction WHERE id=:j",j=j)["status"]!="running":
            raise Stopped()


def checkpoint(s,j,usage):
    s.execute("UPDATE kb_extraction SET usage_data=:u WHERE id=:j",j=j,u=encode(usage))


def timing(usage,stage,start):
    times=usage.setdefault("elapsed_ms",{})
    times[stage]=times.get(stage,0)+round((time.monotonic()-start)*1000)


def extract(state):
    start=time.monotonic()
    j=state["id"]
    snap=state["snapshot"]
    usage=state["usage_data"]
    for i in snap["input"]["chunk_ids"]:
        check(j)
        if i in usage["done"]:
            continue
        with transaction() as s:
            chunk=source(s,state["run_id"],i)
        batch,tokens=ex.ask(ex.PROMPT,dict(body=chunk["body"]),ex.Batch,snap["model"])
        usage["deepseek"]+=tokens
        accepted,invalid=ex.grounded(batch,chunk["body"])
        usage["rejected"].extend(dict(chunk_id=i,reason=v) for v in invalid)
        with transaction() as s:
            for kind,item in accepted:
                s.execute("""INSERT INTO kb_candidate(extraction_id,chunk_id,kind,payload)
                             VALUES(:j,:i,:k,:v)""",j=j,i=i,k=kind,v=encode(item))
            usage["done"].append(i)
            checkpoint(s,j,usage)
    timing(usage,"C",start)
    usage["extraction_tokens"]=usage["deepseek"]
    with transaction() as s:
        ids=[v["id"] for v in candidates(s,j)]
        s.execute("UPDATE kb_extraction SET stage='D' WHERE id=:j",j=j)
    return dict(usage_data=usage,candidate_ids=ids)


def recall(state,rows):
    j=state["id"]
    entities=[v for v in rows if v["kind"]=="entity"]
    if not entities or not state["snapshot"]["input"]["semantic"]:
        return {}
    snap=state["snapshot"]
    if (snap["embedding"],snap["dim"])!=(vectors.MODEL,vectors.DIM):
        raise ValueError("embedding changed")
    usage=state["usage_data"]
    collection="kb_match_"+uuid4().hex
    def call(path,**args):
        return vectors.milvus(path,collectionName=collection,**args)
    call("collections/create",dimension=vectors.DIM,metricType="COSINE",autoId=False)
    scores={}
    try:
        for start in range(0,len(entities),20):
            check(j)
            batch=entities[start:start+20]
            texts=[encode({k:v["payload"][k] for k in ("type","name","aliases","identifier")}) for v in batch]
            features,cost=vectors.embed_documents(texts)
            usage["qwen"]+=cost.get("total_tokens",0)
            with transaction() as s:
                checkpoint(s,j,usage)
            for row,vec in zip(batch,features):
                call("entities/insert",data=[dict(id=row["id"],vector=vec,kind=row["payload"]["type"],space_id=snap["space_id"])])
                hits=call("entities/search",data=[vec],limit=6,consistencyLevel="Strong",
                          filter=f"space_id == {snap['space_id']} and kind == '{row['payload']['type']}'")
                for hit in hits:
                    if int(hit["id"])<row["id"]:
                        scores[row["id"],int(hit["id"])]=float(hit["distance"])
        return scores
    finally:
        call("collections/drop")


def match(state):
    start=time.monotonic()
    j=state["id"]
    usage=state["usage_data"]
    check(j)
    with transaction() as s:
        rows=candidates(s,j)
        for i in state["snapshot"]["input"]["chunk_ids"]:
            src=source(s,state["run_id"],i)
            require(not state["snapshot"]["input"]["semantic"] or src["allow_embedding"],"未授权",403)
    scores=recall(state,rows)
    def vote(pairs):
        check(j)
        out,cost=ex.ask("对每组同类型实体独立判断是否同一对象。decisions 键为给定组号，名称相同不足以认定，须说明原因。",
                        pairs,ex.Votes,state["snapshot"]["model"])
        usage["deepseek"]+=cost
        if out.decisions.keys()!=pairs.keys():
            raise ValueError("missing decisions")
        return out.decisions
    decisions=ex.resolve(rows,scores,vote)
    usage["counts"]=dict(Counter(d["status"] for d in decisions.values()))
    usage["vector_hits"]=len(scores)
    timing(usage,"D",start)
    usage["match_tokens"]=usage["deepseek"]-usage.get("extraction_tokens",0)
    check(j)
    with transaction() as s:
        for i,value in decisions.items():
            s.execute("UPDATE kb_candidate SET resolution=:v WHERE id=:i AND extraction_id=:j",v=encode(value),i=i,j=j)
        checkpoint(s,j,usage)
    return dict(usage_data=usage)


class Verdict(Payload):
    equivalent:bool
    reason:str=Field(min_length=1,max_length=180)


class Opinions(Payload):
    items:dict[str,Verdict]


def verify(state):
    from .quality import SENSITIVE
    from .reviews import submit
    start=time.monotonic()
    j,snap,usage=state["id"],state["snapshot"],state["usage_data"]
    check(j)
    pairs={}
    if snap["input"].get("verify"):
        with transaction() as s:
            rows=candidates(s,j)
            by_id={x["id"]:x for x in rows}
            for row in rows:
                p,r=row["payload"],row["resolution"]
                if row["kind"]!="fact" or r["status"]!="new" or p["predicate"] in p["quote"] or p["period"]:
                    continue
                q=p["quote"]
                subject=by_id[r["subject"]]
                if (subject["resolution"]["status"]!="new" or subject["payload"]["name"] not in q or
                    SENSITIVE.search(q) or re.search("不|未|非|取消|停止|废止|失效|超过|至少|至多|约|多万",q)
                    or (re.fullmatch(r"[\d,.]+",p["value"]) and not p["unit"])
                    or p["value"]+p["unit"] not in q):
                    continue
                src=source(s,state["run_id"],row["chunk_id"])
                if not json.loads(src["flags"]) and src["body"][p["start"]:p["end"]]==q:
                    pairs[str(row["id"])]=dict(subject=subject["payload"]["name"],
                        **{k:p[k] for k in ("predicate","quote","value","scope","unit")})
                if len(pairs)>=12:
                    break
    updates={}
    if pairs:
        check(j)
        try:
            opinions,cost=ex.ask("你是1006-E语义核验。逐条检查原句是否直接证明该主体、谓词、值、单位及范围。仅谓词同义改写可通过，禁止推断，任何歧义判否。items键必须是给定编号。",pairs,Opinions,snap["model"])
            usage["deepseek"]+=cost
            usage["verify_tokens"]=cost
            if opinions.items.keys()!=pairs.keys():
                raise ValueError("incomplete semantic verdict")
            for key,v in opinions.items.items():
                updates[int(key)]=dict(by_id[int(key)]["resolution"],verification=v.model_dump())
        except Exception as exc:
            # A missing opinion never relaxes E. Avoid replaying paid calls.
            usage["verification_error"]=type(exc).__name__
    timing(usage,"E",start)
    with transaction() as s:
        for i,res in updates.items():
            s.execute("UPDATE kb_candidate SET resolution=:v WHERE id=:i AND extraction_id=:j",i=i,j=j,v=encode(res))
        checkpoint(s,j,usage)
        s.execute("UPDATE kb_extraction SET status=IF(status='cancelling','cancelled','succeeded'),finished_at=UTC_TIMESTAMP(6) WHERE id=:j",j=j)
        if snap.get("auto") and job(s,j,True)["status"]=="succeeded":
            submit(j,"auto-"+str(j),s)
    return dict(usage_data=usage)


def build_graph():
    graph=StateGraph(Context)
    graph.add_node("C",extract)
    graph.add_node("D",match)
    graph.add_edge(START,"C")
    graph.add_edge("C","D")
    graph.add_node("E_semantic",verify)
    graph.add_edge("D","E_semantic")
    graph.add_edge("E_semantic",END)
    return graph.compile()


GRAPH=build_graph()


def tick():
    with transaction() as s:
        row=s.one("SELECT id FROM kb_extraction WHERE status='queued' ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED")
        if not row:
            return False
        j=row["id"]
        state=job(s,j)
        usage=state["usage_data"]
        usage["attempts"]=usage.get("attempts",0)+1
        checkpoint(s,j,usage)
        s.execute("UPDATE kb_extraction SET status='running' WHERE id=:j",j=j)
    try:
        GRAPH.invoke(state)
    except Exception as exc:
        with transaction() as s:
            usage=job(s,j,True)["usage_data"]
            usage.setdefault("failures",[]).append(dict(attempt=usage["attempts"],error=type(exc).__name__))
            checkpoint(s,j,usage)
            s.execute("""UPDATE kb_extraction SET status=IF(status='cancelling','cancelled','failed'),
                       finished_at=UTC_TIMESTAMP(6),error=:e WHERE id=:j""",j=j,e=type(exc).__name__)
    return True


async def loop():
    while True:
        try:
            with transaction() as s:
                s.execute("""UPDATE kb_extraction SET status=IF(status='cancelling','cancelled','uncertain')
                    WHERE status IN ('running','cancelling')""")
            while await asyncio.to_thread(tick):
                await asyncio.sleep(0)
        except Exception as exc:
            logging.error("knowledge extraction: %s",type(exc).__name__)
        await asyncio.sleep(2)
