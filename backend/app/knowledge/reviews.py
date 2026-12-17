import json
from typing import Literal
from fastapi import APIRouter,Depends
from pydantic import Field
from ..monitoring.catalog import require
from ..monitoring.db import encode
from ..monitoring.router import S,Payload,idempotency
from . import mining,publication as pub,quality
from .router import space

router=APIRouter(prefix="/api/v1/knowledge",tags=["质量校验与发布"])


@router.post("/extractions/{j}/publication",status_code=202)
def submit(j:int,key=Depends(idempotency),s=S):
    job=mining.job(s,j,True)
    require(job["status"]=="succeeded","抽取未完成",409)
    k=job["snapshot"]["space_id"]
    space(s,k,True)
    s.execute("""INSERT INTO kb_review_task(candidate_id,space_id,status)
        SELECT c.id,:k,'queued' FROM kb_candidate c LEFT JOIN kb_review_task t ON t.candidate_id=c.id
        WHERE c.extraction_id=:j AND t.id IS NULL ORDER BY c.id""",k=k,j=j)
    return dict(id=j)


@router.get("/extractions/{j}/publication")
def report(j:int,s=S):
    mining.job(s,j)
    rows=s.rows("""SELECT t.id,t.candidate_id,t.status,t.revision,t.quality,t.version_id,t.error,v.status version_status,
        c.chunk_id,COALESCE(v.snapshot,c.payload) payload,JSON_EXTRACT(c.resolution,'$.restore_from') restore_from
        FROM kb_candidate c JOIN kb_review_task t ON t.candidate_id=c.id LEFT JOIN kb_version v ON v.id=t.version_id
        WHERE c.extraction_id=:j ORDER BY t.id""",j=j)
    for row in rows:
        row["payload"]=json.loads(row["payload"])
        row["quality"]=json.loads(row["quality"] or "null")
    events=s.rows("""SELECT x.status,COUNT(*) amount,SUM(x.tokens) tokens FROM kb_index_event x
        JOIN kb_evidence e ON e.id=x.evidence_id JOIN kb_review_task t ON t.version_id=e.version_id
        JOIN kb_candidate c ON c.id=t.candidate_id WHERE c.extraction_id=:j GROUP BY x.status""",j=j)
    return dict(tasks=rows,index=events)


@router.post("/extractions/{j}/publication/retry",status_code=202)
def retry(j:int,key=Depends(idempotency),s=S):
    mining.job(s,j,True)
    s.execute("""UPDATE kb_index_event x JOIN kb_evidence e ON e.id=x.evidence_id
        JOIN kb_review_task t ON t.version_id=e.version_id JOIN kb_candidate c ON c.id=t.candidate_id
        SET x.status='queued',x.attempts=0,x.retry_at=UTC_TIMESTAMP(6)
        WHERE c.extraction_id=:j AND x.status IN ('failed','uncertain')""",j=j)
    s.execute("""UPDATE kb_review_task t JOIN kb_candidate c ON c.id=t.candidate_id
        SET t.status=SUBSTRING_INDEX(t.error,':',1),t.attempts=0,t.error=NULL
        WHERE c.extraction_id=:j AND t.status='failed'""",j=j)
    return dict(id=j)


def get(s,i,lock=False):
    row=s.one(pub.SELECT+"JOIN kb_space k ON k.id=t.space_id WHERE k.owner_id=1 AND t.id=:i"+
              (" FOR UPDATE" if lock else ""),i=i)
    require(row,"核验单不存在",404)
    return pub.unpack(row)


@router.get("/spaces/{k}/reviews")
def pending(k:int,s=S):
    space(s,k)
    return s.rows("""SELECT t.id,t.revision,t.candidate_id,c.extraction_id,c.kind,j.run_id FROM kb_review_task t
        JOIN kb_candidate c ON c.id=t.candidate_id JOIN kb_extraction j ON j.id=c.extraction_id
        WHERE t.space_id=:k AND t.status='waiting_review' ORDER BY t.id""",k=k)


@router.get("/reviews/{i}")
def detail(i:int,s=S):
    t=get(s,i)
    q=quality.inspect(s,t,{})[0]
    t.update(baseline=pub.fingerprint(q),current=q["current"],targets=q["targets"])
    t["audit"]=s.rows("""SELECT action_name,created_at,revision,JSON_UNQUOTE(JSON_EXTRACT(details,'$.reason')) reason,
        JSON_UNQUOTE(JSON_EXTRACT(details,'$.decision')) decision FROM kb_audit_log WHERE task_id=:i ORDER BY id""",i=i)
    return t


class Decision(Payload):
    decision:Literal["accept","reject","keep","edit","merge","split","coexist","supplement","reextract"]
    expected_version:int
    reason:str=Field(min_length=1,max_length=500)
    patch:dict[str,str]=Field(default_factory=dict)
    evidence_ids:list[int]=Field(min_length=1,max_length=1)
    target_version:int|None=None
    baseline:str


@router.post("/reviews/{i}/decision",status_code=202)
def decide(i:int,d:Decision,key=Depends(idempotency),s=S):
    t=get(s,i,True)
    prev=s.one("SELECT id,details FROM kb_audit_log WHERE task_id=:i AND request_key=:key",i=i,key=key)
    data=d.model_dump()
    if prev:
        require(json.loads(prev["details"])==data,"请求编号冲突",409)
        return dict(id=prev["id"])
    require(t["status"]=="waiting_review" and t["revision"]==d.expected_version and
            d.baseline==pub.fingerprint(quality.inspect(s,t,{})[0]),"知识已变化，请刷新核验单",409)
    require(d.evidence_ids==[t["chunk_id"]],"证据不属于该候选",404)
    if d.decision in ("merge","split"):
        require(t["kind"]=="entity" and (d.decision=="split" or d.target_version),"请指定实体")
    if d.decision in ("coexist","edit"):
        require(t["kind"]=="fact" and d.patch and d.patch.keys()<={"value","unit","scope","period"},"仅支持修订属性")
        require(all(len(v)<=dict(value=350,unit=40,scope=100,period=80)[k] for k,v in d.patch.items())
                and d.patch.get("value","ok").strip(),"修订值无效")
    else:
        require(not d.patch,"此决定不能修改内容")
    a=pub.record(s,t,"decision",data,key)
    s.execute("UPDATE kb_review_task SET status='resuming' WHERE id=:i",i=i)
    return dict(id=a)


@router.get("/versions/{v}/evidence")
def evidence(v:int,s=S):
    version=s.one("""SELECT v.* FROM kb_version v JOIN kb_space k ON k.id=v.space_id
        WHERE v.id=:v AND k.owner_id=1""",v=v)
    require(version,"找不到版本",404)
    version["snapshot"]=json.loads(version["snapshot"])
    version["sources"]=s.rows("""SELECT e.chunk_id,e.start_pos,e.quote,d.version,d.id document_id,
        src.title,c.locations,a.locator FROM kb_evidence e JOIN kb_chunk c ON c.id=e.chunk_id
        JOIN kb_capture a ON a.id=c.capture_id JOIN kb_document d ON d.id=a.document_id
        JOIN kb_source src ON src.id=d.source_id WHERE e.version_id=:v AND src.space_id=:k""",
        v=v,k=version["space_id"])
    for src in version["sources"]:
        src["locations"]=json.loads(src["locations"])
    return version


@router.post("/versions/{v}/restore",status_code=202)
def restore(v:int,key=Depends(idempotency),s=S):
    return revision(s,v,key,False)


@router.post("/versions/{v}/revise",status_code=202)
def revise(v:int,key=Depends(idempotency),s=S):
    return revision(s,v,key,True)


def revision(s,v,key,edit):
    action="revise" if edit else "restore"
    version=evidence(v,s)
    k=version["space_id"]
    space(s,k,True)
    t=pub.unpack(s.one(pub.SELECT+"WHERE t.version_id=:v FOR UPDATE",v=v))
    prev=s.one("SELECT details,action_name FROM kb_audit_log WHERE task_id=:i AND request_key=:key",i=t["id"],key=key)
    if prev:
        require(prev["action_name"]==action,"请求编号重复",409)
        return json.loads(prev["details"])
    if edit:
        require(version["status"]=="active" and t["kind"]=="fact","只能修订当前属性",409)
    else:
        require(version["status"] in ("withdrawn","superseded"),"只能恢复历史版本",409)
    require(not s.one("""SELECT x.id FROM kb_review_task x JOIN kb_candidate c ON c.id=x.candidate_id
        WHERE x.space_id=:k AND c.resolution->>'$.restore_from'=:v
        AND x.status IN ('waiting_review','queued','resuming','checking','failed') FOR UPDATE""",k=k,v=str(v)),
        "已有待处理的核验申请",409)
    r=dict(t["resolution"],restore_from=v,status="review",reason=f"恢复历史版本 V{v}，请核实当前适用性")
    if edit:
        r["reason"]=f"修订当前属性 V{v}，请选择修订属性并核对原文"
    p=t["payload"]
    if t["kind"]=="fact":
        p.update({field:version["snapshot"][field] for field in ("value","unit","scope","period")})
    c=s.execute("""INSERT INTO kb_candidate(extraction_id,chunk_id,kind,payload,resolution)
        VALUES(:j,:chunk,:kind,:p,:r)""",j=t["extraction_id"],chunk=t["chunk_id"],kind=t["kind"],
        p=encode(p),r=encode(r)).lastrowid
    i=s.execute("INSERT INTO kb_review_task(space_id,candidate_id,status) VALUES(:k,:c,'queued')",k=k,c=c).lastrowid
    result=dict(id=i,version=v)
    pub.record(s,t,action,result,key)
    return result


@router.post("/versions/{v}/withdraw")
def withdraw(v:int,key=Depends(idempotency),s=S):
    row=s.one("""SELECT t.* FROM kb_review_task t JOIN kb_space k ON k.id=t.space_id
        WHERE t.version_id=:v AND k.owner_id=1""",v=v)
    require(row,"版本不存在",404)
    space(s,row["space_id"],True)
    version=s.one("SELECT * FROM kb_version WHERE id=:v FOR UPDATE",v=v)
    if version["status"]=="withdrawn":
        return dict(id=v)
    require(version["status"]=="active","该版本已变更",409)
    if version["kind"]=="entity":
        require(not s.one("""SELECT id FROM kb_version WHERE space_id=:k AND status='active'
            AND (snapshot->>'$.subject_id'=:o OR snapshot->>'$.object_id'=:o) LIMIT 1 FOR UPDATE""",
            k=row["space_id"],o=str(version["object_id"])),"请先撤回关联属性与关系",409)
    pub.retire(s,v,"withdrawn")
    pub.record(s,row,"withdraw",dict(version=v),key)
    return dict(id=v)
