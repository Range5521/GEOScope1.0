"""Idempotent Milvus projection. MySQL owns visibility and version validity."""
import asyncio
import json
import logging
import requests
from . import vectors
from ..monitoring.db import transaction,encode
from ..monitoring.catalog import digest

COLLECTION="kb_passages_v1_"+digest(f"{vectors.MODEL}:{vectors.DIM}")[:12]


def eligible(s,eid):
    return s.one("""SELECT e.id,e.quote,e.chunk_id,v.space_id,v.id version_id,v.visibility,v.object_id,v.kind
        FROM kb_evidence e JOIN kb_version v ON v.id=e.version_id
        JOIN kb_chunk c ON c.id=e.chunk_id JOIN kb_capture a ON a.id=c.capture_id
        JOIN kb_document d ON d.id=a.document_id JOIN kb_source src ON src.id=d.source_id
        WHERE e.id=:e AND v.status='active' AND v.space_id=src.space_id AND d.allow_embedding=1
        AND v.visibility=d.visibility""",e=eid)


def enqueue(s,v,op):
    for row in s.rows("SELECT id FROM kb_evidence WHERE version_id=:v",v=v):
        e=row["id"]
        if op=="upsert":
            names=[COLLECTION] if eligible(s,e) else []
        else:
            names=[r["collection_name"] for r in s.rows(
                "SELECT collection_name FROM kb_index_event WHERE evidence_id=:e AND operation='upsert'",e=e)]
            s.execute("""UPDATE kb_index_event SET status='obsolete',features=NULL
                WHERE evidence_id=:e AND operation='upsert'""",e=e)
        for name in names:
            s.execute("""INSERT INTO kb_index_event(evidence_id,operation,collection_name,status)
                VALUES(:e,:op,:n,'queued') ON DUPLICATE KEY UPDATE status='queued'""",e=e,op=op,n=name)


def sync(row):
    i,e,name=row["id"],row["evidence_id"],row["collection_name"]
    def call(path,**kw):
        return vectors.milvus(path,collectionName=name,**kw)
    with transaction() as s:
        data=eligible(s,e)
    exists=name in vectors.milvus("collections/list")
    if not data or row["operation"]=="delete":
        if exists:
            call("entities/delete",filter=f"id in [{e}]")
        return
    if name!=COLLECTION:
        raise ValueError("embedding revision changed")
    if not exists:
        call("collections/create",dimension=vectors.DIM,metricType="COSINE",autoId=False)
    if row["features"]:
        vec=json.loads(row["features"])
    else:
        with transaction() as s:
            if not eligible(s,e):
                return
            s.execute("UPDATE kb_index_event SET status='sending' WHERE id=:i",i=i)
        features,usage=vectors.embed_documents([data["quote"]])
        vec=features[0]
        with transaction() as s:
            s.execute("""UPDATE kb_index_event SET features=:f,tokens=:t,status='queued'
                WHERE id=:i AND status='sending'""",i=i,f=encode(vec).encode(),t=usage.get("total_tokens",0))
    with transaction() as s:
        data=eligible(s,e)
        if data:
            data.pop("quote")
            call("entities/upsert",data=[dict(**data,vector=vec)])


def tick(collection=None):
    with transaction() as s:
        row=s.one("""SELECT * FROM kb_index_event WHERE status='queued' AND retry_at<=UTC_TIMESTAMP(6)
            AND (:n IS NULL OR collection_name=:n)
            ORDER BY operation='delete' DESC,id LIMIT 1""",n=collection)
    if not row:
        return False
    error=None
    status="done"
    try:
        sync(row)
    except Exception as exc:
        error=type(exc).__name__
        status="failed" if row["attempts"]>=4 else "queued"
        with transaction() as s:
            if s.one("SELECT status FROM kb_index_event WHERE id=:i",i=row["id"])["status"]=="sending":
                if not isinstance(exc,requests.HTTPError) or exc.response.status_code!=429:
                    status="uncertain"
    with transaction() as s:
        s.execute("""UPDATE kb_index_event SET status=:st,error=:err,attempts=attempts+1,
            retry_at=DATE_ADD(UTC_TIMESTAMP(6),INTERVAL :delay SECOND),features=IF(:st='done',NULL,features)
            WHERE id=:i AND status!='obsolete'""",st=status,err=error,i=row["id"],delay=5*2**row["attempts"])
    return True


async def loop():
    while True:
        try:
            with transaction() as s:
                s.execute("UPDATE kb_index_event SET status='uncertain' WHERE status='sending'")
            while await asyncio.to_thread(tick):
                await asyncio.sleep(0)
        except Exception as exc:
            logging.error("index: %s",type(exc).__name__)
        await asyncio.sleep(2)
