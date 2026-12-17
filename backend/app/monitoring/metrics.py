import json
from types import SimpleNamespace
from .catalog import brands,norm,save_names,bump,digest
from .db import encode
from .runs import items,answer,outputs,pair
from ..agents.agent_1001 import evidence


def facts(b,q,a,analysis):
    target=SimpleNamespace(brand=b["name"],aliases=b["aliases"],domain=b["domain"] or "")
    result=evidence(target,q,a)
    if not b["domain"] or (result["citation"]!="yes" and a["source_status"]!="available"):
        result["citation"]="unknown"
    names={norm(n) for n in [b["name"],*b["aliases"]]}
    ordered=analysis.get("ordered",False) and a["finish"]=="complete"
    def ranked_entity(e):
        name=norm(e["name"])
        if name in names:
            return True
        return (b["role"]=="primary" and e["relation"]=="primary" and
                any(name.startswith(n) for n in names) and result["mention"]=="yes")
    rank=next((e["rank"] for e in analysis.get("entities",[]) if ranked_entity(e)),None)
    return dict(mention=result["mention"],citation=result["citation"],prompted=result["prompted"],
                is_ordered=ordered,rank_no=rank if ordered else None,evidence=encode(result["evidence"]))


def aggregate(s,run):
    r,p,snap=run["id"],run["project_id"],run["snapshot"]
    rows=items(s,r)
    active=list(snap["brands"])
    current=brands(s,p)
    known={norm(n):b for b in current for n in [b["name"],*b["aliases"]]}
    ids={b["id"] for b in active}
    samples=[]
    for row in rows:
        if not row["answer_id"]:
            continue
        ans=answer(s,row["answer_id"])
        ai=outputs(s,row["id"]).get("1002",{})
        samples.append((row,ans,ai))
        for entity in ai.get("entities",[]):
            if entity["relation"]!="competitor":
                continue
            name=entity["name"].strip()
            k=norm(name)
            if k not in known:
                bid=s.add("brand",project_id=p,role="competitor",name=name,origin="1002",first_item_id=row["id"])
                save_names(s,p,bid,[name])
                known[k]=dict(id=bid,name=name,aliases=[],role="competitor",domain=None,status="active")
                bump(s,p)
            b=known[k]
            if b["status"]=="active" and b["id"] not in ids:
                active.append(b)
                ids.add(b["id"])
    for row,ans,ai in samples:
        q,_=pair(snap,row)
        for b in active:
            s.add("fact",item_id=row["id"],brand_id=b["id"],**facts(b,q["body"],ans,ai))
    state="cancelled" if run["status"]=="cancelling" else "failed" if not samples else (
        "succeeded" if all(i["status"]=="success" for i in rows) else "partial")
    s.execute("UPDATE monitor_run SET status=:st,finished_at=UTC_TIMESTAMP(6),final_brands=:b WHERE id=:r",
              st=state,b=encode(active),r=r)
    s.execute("UPDATE monitor_project SET active_run_id=NULL WHERE id=:p AND active_run_id=:r",p=p,r=r)


def score(rows):
    def ratio(values,percent=True):
        n=sum(values)
        d=len(values)
        return dict(n=n,d=d,value=round(n*(100 if percent else 1)/d,1) if d else None)
    return dict(mention=ratio([x["mention"]=="yes" for x in rows if x["mention"]!="unknown"]),
                citation=ratio([x["citation"]=="yes" for x in rows if x["citation"]!="unknown"]),
                first=ratio([x["rank_no"]==1 for x in rows if x["is_ordered"]]),
                rank=ratio([x["rank_no"] for x in rows if x["rank_no"]],False))


def report(s,run,model="",natural=False,question=0):
    r=run["id"]
    snap=run["snapshot"]
    bs=json.loads(run["final_brands"]) if run["final_brands"] else snap["brands"]
    rows=[]
    by_item={}
    for f in s.rows("""SELECT f.item_id,f.brand_id,f.mention,f.citation,f.prompted,f.is_ordered,f.rank_no
                        FROM monitor_fact f JOIN monitor_item i ON i.id=f.item_id WHERE i.run_id=:r""",r=r):
        by_item.setdefault(f["item_id"],[]).append(f)
    for i in s.rows("""SELECT i.id,i.status,i.question_id,i.model_config_id,
                      a.payload->>'$.search_status' AS search_status
                      FROM monitor_item i LEFT JOIN monitor_answer a ON a.id=i.answer_id WHERE i.run_id=:r ORDER BY i.id""",r=r):
        q,m=pair(snap,i)
        if (model and m["model_id"]!=model) or (question and q["id"]!=question):
            continue
        fs=by_item.get(i["id"],[])
        if natural and any(f["prompted"] for f in fs):
            continue
        rows.append(dict(**i,question=q["body"],model=m["model_id"],facts=fs))
    valid=[i for i in rows if i["search_status"]=="executed"]
    def calc(group,b):
        return score([f for i in group for f in i["facts"] if f["brand_id"]==b["id"]])
    signature=digest(encode([[q["body"] for q in snap["questions"]],snap["models"],snap["rule_version"],
                             [(b["name"],b["aliases"],b["domain"]) for b in bs]]))
    return dict(items=rows,valid=len(valid),total=len(rows),signature=signature,
                brands=[dict(**b,metrics=calc(valid,b)) for b in bs],
                models=[dict(model=m["model_id"],metrics=calc([i for i in valid if i["model"]==m["model_id"]],bs[0]))
                        for m in snap["models"] if not model or m["model_id"]==model],
                questions=snap["questions"],options=snap["models"])

