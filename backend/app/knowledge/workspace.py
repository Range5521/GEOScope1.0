"""Read models for the single-user knowledge workspace."""
import json
from collections import Counter
from fastapi import APIRouter, Query
from .router import space
from . import reviews,publication,quality
from ..monitoring.router import S
from ..monitoring.catalog import require

router=APIRouter(prefix="/api/v1/knowledge",tags=["知识工作台"])


def active(s,k):
    rows=s.rows("""SELECT v.id,v.object_id,v.kind,v.snapshot,v.visibility,v.created_at,t.id task_id,
        t.quality->>'$.score' score,c.extraction_id,a.document_id FROM kb_version v
        JOIN kb_review_task t ON t.version_id=v.id JOIN kb_candidate c ON c.id=t.candidate_id
        JOIN kb_chunk b ON b.id=c.chunk_id JOIN kb_capture a ON a.id=b.capture_id
        WHERE v.space_id=:k AND v.status='active' ORDER BY v.id DESC""",k=k)
    for x in rows:
        x["p"]=json.loads(x.pop("snapshot"))
        x["p"].pop("quote",None)
        x["score"]=int(x["score"])
        x["index"]=[]
    events=s.rows("""SELECT e.version_id,x.status,COUNT(*) amount FROM kb_index_event x
        JOIN kb_evidence e ON e.id=x.evidence_id JOIN kb_version v ON v.id=e.version_id
        WHERE v.space_id=:k AND v.status='active' AND x.operation='upsert'
        GROUP BY e.version_id,x.status""",k=k)
    versions={v["id"]:v for v in rows}
    for x in events:
        versions[x["version_id"]]["index"].append(x)
    return rows


@router.get("/spaces/{k}/workspace")
def workspace(k:int,s=S):
    space(s,k)
    items=active(s,k)
    waiting=s.rows("""SELECT t.id,t.candidate_id,c.kind,c.payload,c.resolution,c.extraction_id,t.quality,
        t.created_at,src.title,d.version FROM kb_review_task t JOIN kb_candidate c ON c.id=t.candidate_id
        JOIN kb_chunk b ON b.id=c.chunk_id JOIN kb_capture a ON a.id=b.capture_id
        JOIN kb_document d ON d.id=a.document_id JOIN kb_source src ON src.id=d.source_id
        WHERE t.space_id=:k AND t.status='waiting_review' ORDER BY t.id""",k=k)
    for x in waiting:
        for field in ("payload","resolution","quality"):
            x[field]=json.loads(x[field])
    runs=s.rows("""SELECT id,status,created_at,finished_at,snapshot FROM kb_pipeline_run
        WHERE space_id=:k ORDER BY id DESC""",k=k)
    mapping={r["id"]:r for r in runs}
    for r in runs:
        r["snapshot"]=json.loads(r["snapshot"])
        r["jobs"]=[]
    jobs=s.rows("""SELECT j.* FROM kb_extraction j JOIN kb_pipeline_run r ON r.id=j.run_id
        WHERE r.space_id=:k ORDER BY j.id DESC""",k=k)
    lookup={}
    for job in jobs:
        for key in ("usage_data","snapshot"):
            job[key]=json.loads(job[key])
        job["counts"]={}
        mapping[job["run_id"]]["jobs"].append(job)
        lookup[job["id"]]=job
    for row in s.rows("""SELECT c.extraction_id,t.status,COUNT(*) amount FROM kb_review_task t
        JOIN kb_candidate c ON c.id=t.candidate_id WHERE t.space_id=:k GROUP BY c.extraction_id,t.status""",k=k):
        lookup[row["extraction_id"]]["counts"][row["status"]]=row["amount"]
    trend=s.rows("""SELECT DATE(created_at) day,COUNT(*) amount FROM kb_version
        WHERE space_id=:k GROUP BY DATE(created_at) ORDER BY day DESC LIMIT 14""",k=k)
    return dict(items=items,waiting=waiting,runs=runs,trend=trend[::-1],
                types=Counter(v["p"]["type"] for v in items if v["kind"]=="entity"))


@router.get("/spaces/{k}/versions/{v}")
def history(k:int,v:int,s=S):
    space(s,k)
    cur=reviews.evidence(v,s)
    require(cur["space_id"]==k,"知识不属于当前库",404)
    cur["history"]=s.rows("""SELECT id,status,created_at,snapshot FROM kb_version
        WHERE space_id=:k AND kind=:kind AND object_id=:obj ORDER BY id DESC""",k=k,kind=cur["kind"],obj=cur["object_id"])
    for item in cur["history"]:
        item["snapshot"]=json.loads(item["snapshot"])
    return cur


@router.get("/spaces/{k}/graph")
def graph(k:int,root:int|None=None,pending:bool=False,limit:int=Query(40,ge=2,le=100),s=S):
    space(s,k)
    rows=active(s,k)
    entities={v["object_id"]:v for v in rows if v["kind"]=="entity"}
    nodes={}
    edges=[]
    def node(i):
        v=entities[i]
        nodes[str(i)]=dict(id=str(i),name=v["p"]["name"],category=v["p"]["type"],version=v["id"])
    if root is not None:
        require(root in entities,"实体不属于当前知识库",404)
        node(root)
    if pending:
        for t in s.rows(publication.SELECT+"WHERE t.space_id=:k AND t.status='waiting_review' ORDER BY c.kind='relation' DESC,t.id",k=k):
            t=publication.unpack(t)
            r,p=t["resolution"],t["payload"]
            if t["kind"]=="entity" and root is None:
                name="p"+str(t["candidate_id"])
                if len(nodes)<limit:
                    nodes[name]=dict(id=name,name=p["name"],category=p["type"],review=t["id"])
            elif t["kind"]!="entity":
                refs=[]
                for f in (["subject","object"] if t["kind"]=="relation" else ["subject"]):
                    current=quality.endpoint(s,t,r[f])
                    if current:
                        refs.append(str(current["object_id"]))
                    else:
                        refs.append("p"+str(r[f]))
                if root is not None and str(root) not in refs:
                    continue
                if t["kind"]=="fact":
                    refs.append("f"+str(t["id"]))
                if len(nodes)+len(set(refs)-nodes.keys())>limit:
                    continue
                for i in refs:
                    if i.isdigit():
                        node(int(i))
                    elif i.startswith("f"):
                        nodes[i]=dict(id=i,name=p["value"]+p["unit"],category="属性",review=t["id"])
                    else:
                        linked=s.one("""SELECT c.payload,t.id FROM kb_candidate c JOIN kb_review_task t ON t.candidate_id=c.id
                            WHERE c.id=:i AND t.space_id=:k AND c.extraction_id=:j""",k=k,i=int(i[1:]),j=t["extraction_id"])
                        if linked:
                            nodes[i]=dict(id=i,name=json.loads(linked["payload"])["name"],category="待核实",review=linked["id"])
                if all(i in nodes for i in refs):
                    edges.append(dict(source=refs[0],target=refs[1],label=p["predicate"],review=t["id"]))
            if len(edges)>=limit:
                break
    for v in sorted(rows,key=lambda x:x["kind"]!="relation"):
        if v["kind"]=="entity":
            continue
        p=v["p"]
        ids=[p["subject_id"]]+([p["object_id"]] if v["kind"]=="relation" else [])
        if (root is not None and root not in ids) or any(i not in entities for i in ids):
            continue
        if len(nodes)+sum(str(i) not in nodes for i in ids)+int(len(ids)==1)>limit:
            continue
        for i in ids:
            node(i)
        target=str(ids[-1])
        if len(ids)==1:
            target="v"+str(v["id"])
            nodes[target]=dict(id=target,name=p["value"]+p["unit"],category="属性",version=v["id"])
        edges.append(dict(source=str(ids[0]),target=target,label=p["predicate"],version=v["id"]))
        if len(edges)>=limit*2:
            break
    if root is None:
        for i in entities:
            if len(nodes)>=limit:
                break
            node(i)
    return dict(nodes=list(nodes.values()),edges=edges)
