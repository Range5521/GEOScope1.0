"""Bound-project adapters. Original answers, mention and citation scores stay immutable."""
import re
from .service import KnowledgeService,canonical,terms
from ..monitoring.catalog import norm,brands
from ..monitoring.db import transaction
from ..providers import hostname


def bound(s,p):
    row=s.one("""SELECT k.id,k.brand FROM kb_space_project b JOIN kb_space k ON k.id=b.space_id
        JOIN monitor_project p ON p.id=b.project_id WHERE b.project_id=:p AND k.owner_id=1 AND p.owner_id=1""",p=p)
    if not row:
        return
    primary=next((b for b in brands(s,p) if b["role"]=="primary"),None)
    if not primary or norm(row["brand"]) not in [norm(n) for n in [primary["name"],*primary["aliases"]]]:
        return
    return KnowledgeService(s,row["id"])


def ref(x):
    return dict(text=x["text"],version_id=x["version_id"],evidence_id=x["id"],
                period=x["period"],published_at=str(x["published_at"]),source=x["title"])


def compare(service,question,text):
    rows=[]
    seen=set()
    for i in service.search_knowledge(question+" "+text[:1500]):
        x=service.rows[i]
        if x["kind"]!="fact" or x["version_id"] in seen:
            continue
        sentences=re.split("[。！？；\\n]",text)
        matched=[v for v in sentences if canonical(x["predicate"]) in canonical(v)
                 and any(norm(n) in norm(v+" "+question) for n in x["names"])]
        if not matched:
            continue
        value=re.escape(norm(x["value"]))
        same=any(re.search(r"(?<![0-9.])"+value+r"(?![0-9.])",norm(v)) for v in matched)
        rows.append(dict(**ref(x),comparison="检出相同字面值" if same else "数值或表达不同，需核对"))
        seen.add(x["version_id"])
        if len(rows)>=5:
            break
    return rows


def detection(target,q,text):
    with transaction() as s:
        matches=s.rows("""SELECT b.project_id,b.domain FROM monitor_brand b JOIN monitor_brand_name n
            ON n.brand_id=b.id JOIN kb_space_project z ON z.project_id=b.project_id
            WHERE b.role='primary' AND n.normalized_name=:n""",n=norm(target.brand))
        ids=[b["project_id"] for b in matches if b["domain"] and hostname(b["domain"])==hostname(target.domain)]
        if len(ids)==1 and (service:=bound(s,ids[0])):
            return compare(service,q,text)
    return []


def aliases(service):
    brand=norm(service.space["brand"])
    candidates=[x for x in service.get_brand_profile() if x["category"] in ("Brand","Organization")
                and brand in [norm(n) for n in x["names"]]]
    if len({v["object_id"] for v in candidates})!=1:
        return {}
    return {norm(n):x for x in candidates for n in x["names"] if len(norm(n))>=2 and norm(n)!=brand}


def enrich(s,project,stage,result,q,text):
    service=bound(s,project)
    if not service:
        return
    if stage=="1001":
        result["knowledge"]=compare(service,q,text)
    else:
        known=aliases(service)
        competing={norm(n) for b in brands(s,project) if b["role"]!="primary" for n in [b["name"],*b["aliases"]]}
        for entity in result.get("entities",[]):
            n=norm(entity["name"])
            if n in known and n not in competing and n in norm(text):
                entity.update(relation="primary",alias_version=known[n]["version_id"])


def topics(s,p):
    service=bound(s,p)
    if not service:
        return {}
    rows=[v for v in service.rows.values() if v["allow_llm"] and
          (v["category"] in ("Feature","Scenario","Technology","Solution") or
           (v["kind"]!="entity" and re.search("场景|功能|支持|适用|用途|技术",v["predicate"])))]
    names={n for x in service.rows.values() if x["allow_llm"] and x["category"] in ("Organization","Brand","Competitor")
           for n in x["names"]}
    if not rows and not names:
        return {}
    return dict(space_id=service.k,versions=sorted({x["version_id"] for x in rows[:10]}),
                topics=list(dict.fromkeys(v["text"] for v in rows[:10])),brand_names=sorted(names)[:40])


def diagnosis(s,p,items):
    service=bound(s,p)
    if not service:
        return []
    queries=[terms(i["question"]) for i in items]
    rows=[]
    seen=set()
    for x in service.rows.values():
        if x["kind"]=="entity" or x["version_id"] in seen:
            continue
        linked=[i["id"] for i,q in zip(items,queries) if terms(x["text"]) & q]
        if linked:
            rows.append(dict(**ref(x),related_samples=linked))
            seen.add(x["version_id"])
        if len(rows)>=8:
            break
    return rows
