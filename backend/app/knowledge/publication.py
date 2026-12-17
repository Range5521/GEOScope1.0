"""Agent 1006 E/F/G, one transaction per candidate, independently resumable."""
import asyncio
import time
import json
import logging
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from ..monitoring.catalog import norm,digest,require
from ..monitoring.db import transaction,encode
from . import indexing,quality,review_thread

SELECT="""SELECT t.*,c.payload,c.resolution,c.kind,c.extraction_id,c.chunk_id
    FROM kb_review_task t JOIN kb_candidate c ON t.candidate_id=c.id """


def unpack(row):
    for key in ("payload","resolution","quality"):
        row[key]=json.loads(row[key] or "null")
    return row


def record(s,t,action,data,key=None):
    return s.execute("""INSERT INTO kb_audit_log(task_id,actor,revision,action_name,details,request_key)
        VALUES(:i,:a,:r,:n,:d,:key)""",i=t["id"],a=int(bool(key)),r=t["revision"],n=action,d=encode(data),key=key).lastrowid


def retire(s,v,status):
    s.execute("UPDATE kb_version SET status=:st WHERE id=:v AND status='active'",st=status,v=v)
    indexing.enqueue(s,v,"delete")


def publish(s,t,q,p,slot):
    k,kind=t["space_id"],t["kind"]
    old=q["current"]
    obj=old["object_id"] if old else p.pop("existing_id",None)
    p.pop("existing_id",None)
    if kind=="entity":
        if old:
            prev=old["snapshot"]
            p["identifier"]=p["identifier"] or prev["identifier"]
            p["aliases"]=sorted(({prev["name"],*prev["aliases"],*p["aliases"]})-{p["name"]})
            s.execute("UPDATE kb_entity SET identifier=:n WHERE id=:i",n=norm(p["identifier"]),i=obj)
        elif not obj:
            obj=s.execute("INSERT INTO kb_entity(space_id,category,identifier) VALUES(:k,:c,:n)",
                          k=k,c=p["type"],n=norm(p["identifier"])).lastrowid
        for alias in quality.names(p):
            s.execute("""INSERT INTO kb_entity_alias(entity_id,alias_name) VALUES(:i,:a)
                ON DUPLICATE KEY UPDATE alias_name=:a""",i=obj,a=alias)
    elif not obj:
        if kind=="fact":
            obj=s.execute("INSERT INTO kb_fact(subject_id,slot) VALUES(:i,:slot)",i=p["subject_id"],slot=slot).lastrowid
        else:
            obj=s.execute("INSERT INTO kb_relation(subject_id,object_id,slot) VALUES(:i,:o,:slot)",
                          i=p["subject_id"],o=p["object_id"],slot=slot).lastrowid
    if old:
        retire(s,old["id"],"superseded")
    previous=s.one("""SELECT id FROM kb_version WHERE space_id=:k AND object_id=:o AND kind=:kind
        ORDER BY id DESC LIMIT 1""",k=k,o=obj,kind=kind)
    v=s.execute("""INSERT INTO kb_version(space_id,kind,object_id,previous_id,snapshot,status,visibility)
        VALUES(:k,:kind,:obj,:prev,:p,'active',:vis)""",k=k,kind=kind,obj=obj,prev=previous and previous["id"],
        p=encode(p),vis=q["visibility"]).lastrowid
    s.execute("""INSERT INTO kb_evidence(version_id,chunk_id,quote,start_pos)
        VALUES(:v,:c,:q,:pos)""",v=v,c=t["chunk_id"],q=p["quote"],pos=p["start"])
    if old and (kind!="fact" or all(old["snapshot"][x]==p[x] for x in ("value","unit"))):
        s.execute("""INSERT INTO kb_evidence(version_id,chunk_id,quote,start_pos)
            SELECT :v,chunk_id,quote,start_pos FROM kb_evidence WHERE version_id=:prev
            AND NOT(chunk_id=:c AND start_pos=:pos)""",v=v,prev=old["id"],c=t["chunk_id"],pos=p["start"])
    indexing.enqueue(s,v,"upsert")
    return v


class State(TypedDict,total=False):
    task:int
    route:str
    version:int


def fingerprint(q):
    return digest(encode([q["current"],q["targets"]]))


def run(s,t):
    d={}
    if t["status"]=="resuming":
        a=s.one("""SELECT id,details FROM kb_audit_log WHERE task_id=:i AND revision=:r
            AND action_name='decision' ORDER BY id DESC LIMIT 1""",i=t["id"],r=t["revision"])
        review_thread.invoke(s,t,audit=a["id"])
        d=json.loads(a["details"])
        t["revision"]+=1

    def finish(status,q,v=None):
        s.execute("""UPDATE kb_review_task SET status=:st,quality=:q,version_id=:v,revision=:r,error=NULL,attempts=0
            WHERE id=:i""",st=status,q=encode(q),v=v,r=t["revision"],i=t["id"])
        record(s,t,status,dict(quality=q,version=v))
        if t["kind"]=="entity" and status=="published":
            s.execute("""UPDATE kb_review_task x JOIN kb_candidate c ON c.id=x.candidate_id
                SET x.status='checking' WHERE c.extraction_id=:j AND x.status='waiting_review'
                AND JSON_CONTAINS(x.quality,JSON_QUOTE('关联实体未核实'),'$.issues')""",j=t["extraction_id"])

    if t["status"]=="checking":
        review_thread.invoke(s,t,audit=record(s,t,"dependency",{}))
        t["revision"]+=1
    action=d.get("decision")
    if action in ("reject","keep","supplement","reextract"):
        finish({"reject":"rejected","keep":"kept"}.get(action,action),t["quality"])
        return
    context={}
    def validate(state):
        start=time.monotonic()
        q,p,slot=quality.inspect(s,t,d)
        if d and d["baseline"]!=fingerprint(quality.inspect(s,t,{})[0]):
            q["issues"].append("在用知识已变化，请重新核对")
        q["elapsed_ms"]={"E":round((time.monotonic()-start)*1000,2)}
        q["technical_retries"]=t["attempts"]
        context.update(q=q,p=p,slot=slot)
        return {"route":"G" if q["issues"] else "F"}

    def store(state):
        start=time.monotonic()
        v=publish(s,t,**context)
        context["q"]["elapsed_ms"]["F"]=round((time.monotonic()-start)*1000,2)
        finish("published",context["q"],v)
        return {"version":v}

    def pause(state):
        start=time.monotonic()
        review_thread.invoke(s,t,issues=context["q"]["issues"])
        context["q"]["elapsed_ms"]["G"]=round((time.monotonic()-start)*1000,2)
        finish("waiting_review",context["q"])
        return {}

    graph=StateGraph(State)
    for name,node in (("E",validate),("F",store),("G",pause)):
        graph.add_node(name,node)
    graph.add_edge(START,"E")
    graph.add_conditional_edges("E",lambda state:state["route"],{"F":"F","G":"G"})
    graph.add_edge("F",END)
    graph.add_edge("G",END)
    graph.compile().invoke({"task":t["id"]})


def tick():
    with transaction() as s:
        row=s.one(SELECT+"""WHERE t.status IN ('queued','resuming','checking')
            ORDER BY t.status='resuming' DESC,c.kind='entity' DESC,t.id LIMIT 1""")
    if not row:
        return False
    try:
        with transaction() as s:
            require(s.one("SELECT id FROM kb_space WHERE id=:k AND owner_id=1 FOR UPDATE",k=row["space_id"]),"无访问权限",404)
            t=unpack(s.one(SELECT+"WHERE t.id=:i FOR UPDATE",i=row["id"]))
            if t["status"]==row["status"]:
                run(s,t)
    except Exception as exc:
        with transaction() as s:
            s.execute("""UPDATE kb_review_task SET status=IF(attempts>=2,'failed',status),
                attempts=attempts+1,error=:e WHERE id=:i AND status=:st""",
                e=row["status"]+":"+type(exc).__name__,i=row["id"],st=row["status"])
        raise
    return True


async def loop():
    while True:
        try:
            while await asyncio.to_thread(tick):
                await asyncio.sleep(0)
        except Exception as exc:
            logging.error("publication: %s",type(exc).__name__)
        await asyncio.sleep(2)
