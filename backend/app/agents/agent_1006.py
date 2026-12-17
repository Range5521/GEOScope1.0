"""Phase 2: per-document LangGraph with durable A/B checkpoints in MySQL."""
import hashlib
import re
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from ..diagnosis.web import read_public_page
from ..providers import hostname
from ..knowledge import router
from ..knowledge.clean import clean
from ..knowledge.parse import ParseError
from ..monitoring.db import transaction, encode


class State(TypedDict, total=False):
    run_id:int
    document_id:int
    space_id:int
    limit:int
    capture_ids:list[int]
    chunk_count:int
    error:str


class Cancelled(Exception):
    pass


def stopping(r):
    with transaction() as s:
        return s.one("SELECT status FROM kb_pipeline_run WHERE id=:r",r=r)["status"]!="running"


def check(r):
    if stopping(r):
        raise Cancelled()


def original(k,record):
    path=(router.FILES/record["storage_key"]).resolve()
    if path.parent!=router.FILES/str(k) or path.name!=record["sha256"] or not path.is_file():
        raise ParseError("原件缺失，请重新上传")
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=record["sha256"]:
        raise ParseError("原件校验不一致")
    return raw


def collect(state,doc):
    r,k=state["run_id"],state["space_id"]
    files=[]
    warnings=[]
    if doc["storage_key"]:
        original(k,doc)
        files.append((None,doc["storage_key"],doc["sha256"],doc["byte_count"]))
    else:
        todo=[doc["locator"]]
        domain=hostname(todo[0])
        robots={}
        seen=set()
        limit=state["limit"] if doc["kind"]=="website" else 1
        while todo and len(seen)<limit:
            check(r)
            url=todo.pop(0)
            if url in seen:
                continue
            seen.add(url)
            try:
                final,raw,_,links=read_public_page(url,domain,robots,lambda:stopping(r))
            except Exception as exc:
                check(r)
                warnings.append(f"页面读取失败 ({type(exc).__name__}) · {url[:200]}")
                continue
            if final!=url:
                seen.add(final)
            sha=hashlib.sha256(raw).hexdigest()
            files.append((final,router.persist(k,raw,sha),sha,len(raw)))
            if limit>1:
                def ordering(u):
                    return (not re.search("product|solution|price|case|help|about|faq|doc|产品|方案",u,re.I),u)
                todo.extend(sorted(set(links)-seen,key=ordering)[:60])
    if not files:
        raise ParseError("页面不可用，请核对网址、网络或站点访问限制")
    check(r)
    with transaction() as s:
        s.execute("DELETE FROM kb_capture WHERE run_id=:r AND document_id=:d",r=r,d=doc["id"])
        ids=[s.execute("""INSERT INTO kb_capture(run_id,document_id,locator,storage_key,sha256,byte_count)
                       VALUES(:r,:d,:u,:path,:sha,:n)""",r=r,d=doc["id"],u=u,path=path,sha=sha,n=n).lastrowid
             for u,path,sha,n in files]
    return dict(capture_ids=ids),dict(count=len(ids),warnings=warnings)


def cleaning(state,doc):
    r=state["run_id"]
    with transaction() as s:
        captures=s.rows("SELECT * FROM kb_capture WHERE run_id=:r AND document_id=:d ORDER BY id",r=r,d=doc["id"])
    summary=dict(count=0,warnings=[],duplicates=0,characters=0,tokens=0)
    for cap in captures:
        check(r)
        try:
            raw=original(state["space_id"],cap)
            chunks,stats=clean(raw,doc["original_name"],bool(cap["locator"]))
        except ParseError as exc:
            summary["warnings"].append(str(exc))
            continue
        check(r)
        with transaction() as s:
            s.execute("DELETE FROM kb_chunk WHERE capture_id=:c",c=cap["id"])
            for i,block in enumerate(chunks,1):
                s.execute("""INSERT INTO kb_chunk(capture_id,seq,section,body,locations,sha256,tokens,flags)
                    VALUES(:c,:i,:section,:body,:loc,:sha256,:tokens,:flags)""",
                    c=cap["id"],i=i,loc=encode(block.pop("locations")),flags=encode(block.pop("flags")),**block)
        summary["count"]+=len(chunks)
        summary["warnings"].extend(stats["warnings"])
        for key in ["duplicates","characters","tokens"]:
            summary[key]+=stats[key]
    if not summary["count"]:
        raise ParseError(summary["warnings"][0] if summary["warnings"] else "无有效快照")
    return dict(chunk_count=summary["count"]),summary


def step(stage,action):
    def invoke(state):
        r,d=state["run_id"],state["document_id"]
        check(r)
        with transaction() as s:
            node=s.one("SELECT * FROM kb_pipeline_node WHERE run_id=:r AND document_id=:d AND stage=:n",r=r,d=d,n=stage)
            if node["status"] in ("succeeded","partial"):
                return {"capture_ids":[v["id"] for v in s.rows("SELECT id FROM kb_capture WHERE run_id=:r AND document_id=:d",r=r,d=d)]}
            doc=s.one(router.SELECT+" AND d.id=:d AND src.space_id=:k",d=d,k=state["space_id"])
            s.execute("UPDATE kb_pipeline_node SET status='running',started_at=UTC_TIMESTAMP(6) WHERE id=:i",i=node["id"])
        try:
            update,result=action(state,doc)
            status="partial" if result["warnings"] else "succeeded"
        except Cancelled:
            raise
        except Exception as exc:
            msg=str(exc) if isinstance(exc,ParseError) else "处理失败，请检查格式或转换为新版文件 · "+type(exc).__name__
            status,result,update="failed",dict(error=msg),dict(error=msg)
        with transaction() as s:
            s.execute("UPDATE kb_pipeline_node SET status=:st,result=:v,finished_at=UTC_TIMESTAMP(6) WHERE id=:i",
                      st=status,v=encode(result),i=node["id"])
            if stage=="A" and status=="failed":
                s.execute("UPDATE kb_pipeline_node SET status='skipped' WHERE run_id=:r AND document_id=:d AND stage='B'",r=r,d=d)
        return update
    return invoke


def build_graph():
    graph=StateGraph(State)
    graph.add_node("A",step("A",collect))
    graph.add_node("B",step("B",cleaning))
    graph.add_edge(START,"A")
    graph.add_conditional_edges("A",lambda state:END if state.get("error") else "B",["B",END])
    graph.add_edge("B",END)
    return graph.compile()
