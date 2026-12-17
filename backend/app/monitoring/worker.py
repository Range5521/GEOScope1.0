"""独立进程。监测、关键词和诊断任务分别调度，数据库事务不跨网络请求。"""
import asyncio
import logging
import time
from pydantic import BaseModel
from uuid import uuid4
from sqlalchemy import text
from .db import transaction,encode,engine,DB
from .runs import lookup,outputs,answer,pair
from .catalog import KEYS,AGENT_KEY
from .metrics import aggregate
from ..providers import sample
from ..agents.agent_1001 import analyze
from ..agents.agent_1002 import discover


class AnalysisTarget(BaseModel):
    brand:str
    aliases:list[str]
    domain:str


def heartbeat():
    with transaction() as s:
        s.execute("""INSERT INTO monitor_worker(worker_id,heartbeat_at) VALUES('local',UTC_TIMESTAMP(6))
                     ON DUPLICATE KEY UPDATE heartbeat_at=UTC_TIMESTAMP(6)""")


def claim():
    with transaction() as s:
        s.execute("""UPDATE monitor_item SET status='uncertain',lease_token=NULL WHERE status='leased'
                     AND lease_until<UTC_TIMESTAMP(6)""")
        s.execute("""UPDATE monitor_attempt a JOIN monitor_item i ON i.id=a.item_id
                     SET a.ended_at=UTC_TIMESTAMP(6),a.error_code='uncertain'
                     WHERE i.status='uncertain' AND a.ended_at IS NULL""")
        s.execute("""UPDATE monitor_item i JOIN monitor_run r ON i.run_id=r.id
                     SET i.status='cancelled' WHERE r.status='cancelling' AND i.status='ready'""")
        final=s.one("""SELECT id FROM monitor_run r WHERE status IN ('running','queued','cancelling','aggregating')
                   AND NOT EXISTS (SELECT 1 FROM monitor_item WHERE run_id=r.id AND status IN ('leased','ready'))
                   ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED""")
        if final:
            r=final["id"]
            s.execute("UPDATE monitor_run SET status='aggregating' WHERE id=:r AND status!='cancelling'",r=r)
            return {"final":r}
        item=s.one("""SELECT i.* FROM monitor_item i JOIN monitor_run r ON i.run_id=r.id
                    WHERE i.status='ready' AND r.status IN ('queued','running')
                    ORDER BY i.id LIMIT 1 FOR UPDATE SKIP LOCKED""")
        if not item:
            return
        run=lookup(s,item["run_id"])
        snap=run["snapshot"]
        token=uuid4().hex
        s.execute("UPDATE monitor_run SET status='running' WHERE id=:r",r=run["id"])
        s.execute("""UPDATE monitor_item SET status='leased',lease_token=:t,
                  lease_until=DATE_ADD(UTC_TIMESTAMP(6),INTERVAL 180 SECOND) WHERE id=:i""",t=token,i=item["id"])
        attempt=s.add("attempt",item_id=item["id"],stage=item["stage"])
        q,m=pair(snap,item)
        return dict(project_id=run["project_id"],i=item["id"],stage=item["stage"],token=token,attempt=attempt,
                    snap=snap,q=q["body"],m=m,ans=answer(s,item["answer_id"]))


async def call(job):
    m,q,snap,ans=job["m"],job["q"],job["snap"],job["ans"]
    primary=snap["brands"][0]
    if job["stage"]=="sample":
        return await sample(m["provider"],m["model_id"],q,KEYS[m["provider"]])
    if job["stage"]=="1001":
        target=AnalysisTarget(brand=primary["name"],aliases=primary["aliases"],domain=primary["domain"])
        return await analyze(target,q,ans,AGENT_KEY,snap["agent1"])
    return await discover(primary,snap["category"],q,ans,AGENT_KEY,snap["agent2"])


def finish(job,result,error):
    i,stage=job["i"],job["stage"]
    with transaction() as s:
        item=s.one("""SELECT * FROM monitor_item WHERE id=:i AND lease_token=:t AND stage=:st
                      AND lease_until>=UTC_TIMESTAMP(6) FOR UPDATE""",i=i,t=job["token"],st=stage)
        if not item:
            return
        s.execute("UPDATE monitor_attempt SET ended_at=UTC_TIMESTAMP(6),error_code=:e WHERE id=:a",e=error,a=job["attempt"])
        aid=item["answer_id"]
        if not error:
            if stage=="sample":
                aid=s.add("answer",original_item_id=i,payload=encode(result))
            else:
                from ..knowledge.linked import enrich
                enrich(s,job["project_id"],stage,result,job["q"],job["ans"]["text"])
                s.add("analysis",item_id=i,agent_id=stage,output=encode(result))
        got=outputs(s,i)
        if not aid:
            nxt,status="finished","failed"
        elif stage=="sample":
            nxt,status="1001","ready"
        elif stage=="1001" and "1002" not in got:
            nxt,status="1002","ready"
        else:
            nxt,status="finished","success" if len(got)==2 else "partial"
        s.execute("""UPDATE monitor_item SET stage=:n,status=:st,answer_id=:aid,lease_token=NULL,
                     lease_until=NULL WHERE id=:i""",n=nxt,st=status,aid=aid,i=i)


async def tick():
    job=claim()
    if not job:
        return False
    if "final" in job:
        with transaction() as s:
            r=job["final"]
            row=s.one("SELECT status FROM monitor_run WHERE id=:r FOR UPDATE",r=r)
            if row["status"] in ("aggregating","cancelling"):
                aggregate(s,lookup(s,r))
        return True
    try:
        async with asyncio.timeout(120 if job["stage"]=="sample" else 60):
            result=await call(job)
    except Exception as exc:
        code=getattr(getattr(exc,"response",None),"status_code",None) or getattr(exc,"status_code",None)
        finish(job,None,str(code or type(exc).__name__)[:64])
    else:
        finish(job,result,None)
    return True


async def pulse():
    while True:
        await asyncio.to_thread(heartbeat)
        await asyncio.sleep(10)


async def main():
    from ..content.worker import loop as write_content
    from ..keywords import loop
    from ..diagnosis.worker import loop as diagnose
    from ..knowledge.pipeline import loop as ingest
    from ..knowledge.mining import loop as extract
    from ..knowledge import publication, indexing
    with engine(DB).connect() as guard:
        key="geo_worker_"+DB[:50]
        if not guard.scalar(text("SELECT GET_LOCK(:k,0)"),{"k":key}):
            raise RuntimeError("该数据库已有 worker")
        task=asyncio.create_task(pulse())
        keywords=asyncio.create_task(loop())
        diagnosis=asyncio.create_task(diagnose())
        knowledge=asyncio.create_task(ingest())
        mining=asyncio.create_task(extract())
        publish=asyncio.create_task(publication.loop())
        sync_index=asyncio.create_task(indexing.loop())
        content=asyncio.create_task(write_content())
        try:
            while True:
                if task.done():
                    task.result()
                if not guard.scalar(text("SELECT IS_USED_LOCK(:k)=CONNECTION_ID()"),{"k":key}):
                    return
                try:
                    if not await tick():
                        await asyncio.sleep(1.5)
                except Exception as exc:
                    logging.error("worker: %s",type(exc).__name__)
                    await asyncio.sleep(5)
        finally:
            task.cancel()
            keywords.cancel()
            diagnosis.cancel()
            knowledge.cancel()
            mining.cancel()
            publish.cancel()
            sync_index.cancel()
            content.cancel()
            await asyncio.gather(keywords, diagnosis, knowledge, mining, publish, sync_index, content, return_exceptions=True)
            guard.execute(text("SELECT RELEASE_LOCK(:k)"),{"k":key})


if __name__=="__main__":
    asyncio.run(main())

