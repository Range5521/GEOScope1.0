"""Serial worker lane. A lost lease never causes an automatic paid retry."""
import asyncio
import json
import logging

from .generation import reference
from .router import project, article, version
from ..agents.agent_1007 import build, Pause, MODEL, Draft
from ..knowledge.linked import bound
from ..knowledge.retrieval import Query, conflicts, semantic
from ..monitoring.catalog import digest
from ..monitoring.db import transaction, encode


class Stopped(Exception):
    pass


def claim():
    with transaction() as s:
        s.execute("""UPDATE content_job j JOIN content_generation_task t ON t.id=j.task_id
            SET t.status='paused',j.message='工作进程中断，请核实用量后手动继续',j.lease_until=NULL
            WHERE t.status='running' AND j.lease_until<UTC_TIMESTAMP(6)""")
        job = s.one("""SELECT j.task_id,j.input_json,j.attempt,b.project_id,b.brand_id
            FROM content_generation_task t JOIN content_job j ON j.task_id=t.id
            JOIN content_batch b ON b.id=j.batch_id WHERE t.status='queued' AND t.owner_id=1
            ORDER BY t.id LIMIT 1 FOR UPDATE SKIP LOCKED""")
        if job:
            job["attempt"] += 1
            s.execute("UPDATE content_generation_task SET status='running' WHERE id=:i",i=job["task_id"])
            s.execute("""UPDATE content_job SET attempt=:a,lease_until=UTC_TIMESTAMP(6)+INTERVAL 15 MINUTE
                WHERE task_id=:i""",a=job["attempt"],i=job["task_id"])
        return job


def locked(s, job):
    if not s.one("""SELECT t.id FROM content_generation_task t JOIN content_job j ON j.task_id=t.id
        WHERE t.id=:i AND t.status='running' AND j.attempt=:a AND j.lease_until>UTC_TIMESTAMP(6)
        FOR UPDATE""",i=job["task_id"],a=job["attempt"]):
        raise Stopped()


def facts(s, job, brief):
    pid = job["project_id"]
    p = project(s,pid)
    if p["brand_id"]!=job["brand_id"] or p["brand"]!=brief["brand"]:
        raise Pause("项目主品牌已变化，请重新选题")
    kb = bound(s,pid)
    if not kb:
        return {}
    ranked = kb.search_knowledge(brief["topic"]+" "+brief["keywords"]+" "+p["brand"])
    hits = [i for i in job.get("semantic_ids",[]) if i in kb.rows and kb.rows[i]["allow_llm"]
            and kb.rows[i]["allow_embedding"] and kb.k==job["space_id"]]
    selected = kb.fuse([i for i in ranked if kb.rows[i]["allow_llm"]], hits, 14)
    if conflicts(kb, selected):
        raise Pause("检索到同一范围内不一致的品牌事实，请先在知识库核实冲突")
    return {"K"+str(i):dict(text=x["text"],title=x["title"],version_id=x["version_id"],
            evidence_id=i,space_id=kb.k,hash=digest(encode([x["text"], x["quote"], x["version_id"]])),
            published_at=str(x["published_at"])) for i in selected for x in [kb.rows[i]]}


def finish(job, status, message=None, state=None):
    tid = job["task_id"]
    with transaction() as s:
        locked(s,job)
        vid = result = None
        if state:
            brief = state["brief"]
            expected = {k:v for k,v in state["evidence"].items() if k.startswith("K")}
            if not expected or facts(s, job, brief)!=expected:
                raise Pause("知识已变化，请重新生成")
            d = Draft.model_validate(state["draft"])
            aid = s.execute("""INSERT INTO content_article(owner_id,project_id,brand_id,question_id)
                VALUES (1,:p,:b,:q)""",p=job["project_id"],b=job["brand_id"],q=brief["question_id"]).lastrowid
            vid = s.execute("""INSERT INTO content_version(article_id,revision,title,body_md)
                VALUES (:a,1,:title,:body)""",a=aid,title=d.title,body=d.body_md).lastrowid
            s.execute("UPDATE content_article SET current_version_id=:v WHERE id=:a",v=vid,a=aid)
            result = encode(dict(model=MODEL,retrieval=job.get("retrieval",{}),outline=state["outline"],angles=state["angles"],
                claims=state["draft"]["claims"],evidence=state["evidence"],
                reference_id=brief.get("reference_id"),original_version_id=brief.get("version_id")))
        s.execute("UPDATE content_generation_task SET status=:st,version_id=:v WHERE id=:i",
                  st=status,v=vid,i=tid)
        s.execute("""UPDATE content_job SET message=:m,lease_until=NULL,result_json=:r,
            node=IF(:st='completed','已保存',node) WHERE task_id=:i""",
            m=message,st=status,r=result,i=tid)


async def execute(job):
    brief = json.loads(job["input_json"])

    def progress(node,tokens=0):
        with transaction() as s:
            locked(s,job)
            s.execute("""UPDATE content_job SET tokens=tokens+:n,node=COALESCE(:step,node),
                trace=IF(:step IS NULL,trace,JSON_ARRAY_APPEND(trace,'$',JSON_OBJECT(
                    'node',:step,'attempt',attempt,'at',UTC_TIMESTAMP(6))))
                WHERE task_id=:i""",n=tokens,step=node,i=job["task_id"])

    def load():
        with transaction() as s:
            return facts(s,job,brief)

    with transaction() as s:
        p = project(s,job["project_id"])
        brief["brand"] = p["brand"]
        if brief["reference_id"]:
            brief["reference"] = reference(s,p,brief["reference_id"])["excerpt"]
        if brief["article_id"]:
            article(s,p,brief["article_id"])
            brief["original"] = version(s,brief["article_id"],brief["version_id"])["body_md"]
    progress("检查知识权限")
    if not load():
        raise Pause("未找到匹配的公开知识，请核对品牌绑定、资料的模型使用权限和有效期，或在知识库中补充并发布事实")
    if brief.get("semantic"):
        progress("向量检索")
        with transaction() as s:
            kb = bound(s,job["project_id"])
        if not kb:
            raise Pause("知识库绑定已变化")
        job["space_id"] = kb.k
        stats = job["retrieval"] = {"notice":[]}
        query = Query(query=brief["topic"],limit=12)
        job["semantic_ids"] = await asyncio.to_thread(semantic,kb.k,query,kb,stats)
        stats["hits"] = len(job["semantic_ids"])
    state = await build(load,progress).ainvoke({"brief":brief})
    finish(job,"completed",state=state)


async def tick():
    job = claim()
    if not job:
        return False
    try:
        try:
            async with asyncio.timeout(800):
                await execute(job)
        except Pause as exc:
            finish(job,"paused",str(exc))
        except Stopped:
            pass
        except Exception as exc:
            logging.warning("content task %s: %s",job["task_id"],type(exc).__name__)
            finish(job,"failed","执行失败，请检查服务配置与用量后重试（"+type(exc).__name__+"）")
    except Stopped:
        pass
    return True


async def generation_loop():
    while True:
        try:
            if await tick():
                continue
        except Exception as exc:
            logging.warning("content: %s",type(exc).__name__)
        await asyncio.sleep(3)


async def loop():
    from .reviews import loop as review_loop
    from .variants import loop as variant_loop
    from .publications import loop as publication_loop
    async with asyncio.TaskGroup() as group:
        group.create_task(generation_loop())
        group.create_task(review_loop())
        group.create_task(variant_loop())
        group.create_task(publication_loop())


if __name__=="__main__":
    asyncio.run(loop())
