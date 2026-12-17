import json
import os
from .db import encode
from .catalog import project,brands,models,questions,require,digest,KEYS,AGENT_KEY,LIMIT

LIVE=("queued","running","aggregating","cancelling")


def lookup(s,r):
    row=s.one("""SELECT r.* FROM monitor_run r JOIN monitor_project p ON p.id=r.project_id
                 WHERE r.id=:r AND p.owner_id=1""",r=r)
    require(row,"批次不存在",404)
    row["snapshot"]=json.loads(row["snapshot"])
    return row


def summary(s,r):
    row=s.one("""SELECT r.id,r.project_id,r.created_at,r.finished_at,r.status,r.parent_run_id,
             count(*) total,sum(i.status NOT IN ('ready','leased')) completed,
             sum(i.answer_id IS NOT NULL) answered,sum(i.status IN ('failed','partial','uncertain')) failed,
             sum(i.status='uncertain') uncertain,sum(i.stage='sample' AND i.status IN ('ready','leased')) sampling
             FROM monitor_run r JOIN monitor_item i ON i.run_id=r.id WHERE r.id=:r GROUP BY r.id""",r=r)
    return row


def history(s,p):
    return [summary(s,row["id"]) for row in s.rows("SELECT id FROM monitor_run WHERE project_id=:p ORDER BY id DESC",p=p)]


def make_snapshot(s,p,data):
    qs=[q for q in questions(s,p) if q["id"] in data.question_ids and q["enabled"]]
    ms=[m for m in models(s,p) if m["id"] in data.model_config_ids]
    require(len(qs)==len(data.question_ids) and len(ms)==len(data.model_config_ids),"选择中包含无效或重复的项目")
    require(0<len(qs)*len(ms)<=LIMIT,f"请选择问题和模型，最多 {LIMIT} 个样本")
    return dict(questions=qs,models=ms,brands=[b for b in brands(s,p) if b["status"]=="active"],
                category=project(s,p)["category"],revision=data.revision,rule_version="monitor-v2",
                agent1=os.getenv("AGENT_1001_MODEL","deepseek-flash"),
                agent2=os.getenv("AGENT_1002_MODEL",os.getenv("AGENT_1001_MODEL","deepseek-flash")))


def submit(s,p,data,key=None,parent=None):
    proj=project(s,p,True)
    fingerprint=digest(encode(data.model_dump() if data else {"retry":parent}))
    if key:
        prev=s.one("SELECT * FROM monitor_run WHERE project_id=:p AND idempotency_key=:k",p=p,k=key)
        if prev:
            require(prev["payload_hash"]==fingerprint,"幂等键已被使用",409)
            return dict(run_id=prev["id"],**summary(s,prev["id"]))
    require(not proj["active_run_id"],"已有进行中的任务",409)
    old={}
    if parent:
        prior=lookup(s,parent)
        require(prior["project_id"]==p and prior["status"] in ("partial","failed"),"该批次不可重试",409)
        snap=prior["snapshot"]
        snap["rule_version"]="monitor-v2"
        snap["brands"]=json.loads(prior["final_brands"]) if prior["final_brands"] else snap["brands"]
        old={(x["question_id"],x["model_config_id"]):x for x in items(s,parent)}
    else:
        require(proj["revision"]==data.revision,"项目已更新，请刷新",409)
        snap=make_snapshot(s,p,data)
    require(AGENT_KEY and all(KEYS[m["provider"]] for m in snap["models"]),"模型密钥未配置",503)
    total=len(snap["questions"])*len(snap["models"])
    result=dict(total=total,estimated_model_calls=3*total,revision=snap["revision"])
    if not key:
        return result
    r=s.add("run",project_id=p,idempotency_key=key,payload_hash=fingerprint,parent_run_id=parent,
            snapshot=encode(snap),status="queued")
    for q in snap["questions"]:
        for m in snap["models"]:
            src=old.get((q["id"],m["id"]),{})
            aid=src.get("answer_id")
            saved=outputs(s,src["id"]) if aid else {}
            stage="sample" if not aid else next((n for n in ("1001","1002") if n not in saved),"finished")
            i=s.add("item",run_id=r,question_id=q["id"],model_config_id=m["id"],stage=stage,
                    status="success" if stage=="finished" else "ready",answer_id=aid)
            result["estimated_model_calls"]-=int(bool(aid))+len(saved)
            for agent,out in saved.items():
                s.add("analysis",item_id=i,agent_id=agent,output=encode(out))
    s.execute("UPDATE monitor_project SET active_run_id=:r WHERE id=:p",r=r,p=p)
    return dict(run_id=r,status="queued",completed=0,**result)


def items(s,r):
    return s.rows("SELECT id,run_id,question_id,model_config_id,stage,status,answer_id FROM monitor_item WHERE run_id=:r ORDER BY id",r=r)


def outputs(s,i):
    return {x["agent_id"]:json.loads(x["output"]) for x in s.rows("SELECT * FROM monitor_analysis WHERE item_id=:i",i=i)}


def answer(s,aid):
    return json.loads(s.one("SELECT payload FROM monitor_answer WHERE id=:a",a=aid)["payload"]) if aid else None


def pair(snap,item):
    return (next(q for q in snap["questions"] if q["id"]==item["question_id"]),
            next(m for m in snap["models"] if m["id"]==item["model_config_id"]))

