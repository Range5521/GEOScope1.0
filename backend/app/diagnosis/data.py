import json
from collections import defaultdict
from ..monitoring.catalog import brands, project, require, digest
from ..monitoring.db import encode
from ..monitoring.metrics import report, score
from ..monitoring.runs import lookup
from ..providers import hostname


def prepare(s,p,d):
    require(len(set(d.run_ids))==len(d.run_ids),"请勿重复选择批次")
    pr = project(s,p,True)
    bs = [b for b in brands(s,p) if b["status"]=="active"]
    sites = []
    if d.mode=="deep":
        sites = [dict(id=b["id"],name=b["name"],domain=b["domain"],role=b["role"]) for b in bs
                 if b["domain"] and (b["role"]=="primary" or b["id"] in d.competitor_ids)]
    require({b["id"] for b in sites if b["role"]!="primary"}==set(d.competitor_ids),"竞品或模式无效，请检查官网配置")
    runs = [lookup(s,r) for r in d.run_ids]
    require(all(r["project_id"]==p for r in runs),"批次不属于当前项目",404)
    require(all(r["status"] in ("partial","succeeded") for r in runs),"请选择已完成批次")
    unique, signatures, groups, changed = {}, {}, {}, []
    total = valid = 0
    for r in sorted(runs,key=lambda v:(v["finished_at"],v["id"]),reverse=True):
        rep = report(s,r,natural=d.natural_only)
        require(rep["valid"],f"批次 {r['id']} 无符合条件的联网回答")
        sig = rep["signature"]
        signatures[str(r["id"])] = sig
        groups[sig] = [{k:b[k] for k in ("id","role","name","domain")} for b in rep["brands"]]
        for b in sites:
            if not any(x["id"]==b["id"] and x["domain"]==b["domain"] for x in groups[sig]):
                changed.append(f"批次 {r['id']} 与当前 {b['name']} 官网配置不同")
        ids = {v["id"]:v["answer_id"] for v in s.rows("SELECT id,answer_id FROM monitor_item WHERE run_id=:r",r=r["id"])}
        total += rep["total"]
        valid += rep["valid"]
        for i in rep["items"]:
            if i["search_status"]!="executed":
                continue
            a = ids[i["id"]]
            unique.setdefault(a,dict(**i,answer_id=a,signature=sig,run_id=r["id"],origins=[]))["origins"].append(r["id"])
    require(0<len(unique)<=100,"请选择 1 至 100 条有效回答，可缩小批次范围")
    snap = dict(**d.model_dump(exclude={"preview_hash"}),project=pr["name"],sites=sites,changed=changed,
                signatures=signatures,groups=groups,items=list(unique.values()),total=total,
                valid=len(unique),duplicates=valid-len(unique),excluded=total-valid)
    snap["preview_hash"] = digest(encode(snap))
    return snap


def measures(rows):
    m = score(rows)
    ordered = [f for f in rows if f["is_ordered"]]
    reciprocal = sum(1/f["rank_no"] for f in ordered if f["rank_no"])
    m["rr"] = dict(n=reciprocal,d=len(ordered),value=round(reciprocal*100/len(ordered),1) if ordered else None)
    weights = {k:v for k,v in dict(mention=35,citation=30,first=20,rr=15).items() if m[k]["d"]}
    m["score"] = round(100*sum(w*m[k]["n"]/m[k]["d"] for k,w in weights.items())/sum(weights.values()),1) if weights else None
    m["weights"] = weights
    return m


def statistics(snap):
    result = []
    for sig, brands_ in snap["groups"].items():
        items = [i for i in snap["items"] if i["signature"]==sig]
        if not items:
            continue
        facts = defaultdict(list)
        for i in items:
            for f in i["facts"]:
                facts[f["brand_id"]].append(f)
        primary = next(b["id"] for b in brands_ if b["role"]=="primary")
        ranks = {f["item_id"]:f["rank_no"] for f in facts[primary] if f["rank_no"]}
        rows = []
        for b in brands_:
            fs = facts[b["id"]]
            pairs = [f["rank_no"]<ranks[f["item_id"]] for f in fs if f["rank_no"] and f["item_id"] in ranks]
            rows.append(dict(**b,metrics=measures(fs),lead=[sum(pairs),len(pairs)]))
        models = {m:measures([f for i in items if i["model"]==m for f in i["facts"] if f["brand_id"]==primary])
                  for m in sorted({i["model"] for i in items})}
        result.append(dict(signature=sig,count=len(items),brands=rows,models=models))
    return result


def channel(domain,official):
    if any(domain==host or domain.endswith("."+host) for host in official if host):
        return "品牌官网"
    for suffix,label in [("baike.baidu.com","百科"),("wikipedia.org","百科"),("zhihu.com","问答"),
                         ("csdn.net","技术社区"),("juejin.cn","技术社区"),("sohu.com","新闻"),
                         ("sina.com.cn","新闻"),("36kr.com","行业媒体"),("g2.com","测评"),
                         ("xiaohongshu.com","社交"),("mp.weixin.qq.com","社交")]:
        if domain==suffix or domain.endswith("."+suffix):
            return label
    return "其他"


def sources(items,official=()):
    domains = {}
    for i in items:
        for v in i["sources"]:
            host = hostname(v["url"])
            if not host:
                continue
            d = domains.setdefault(host,dict(domain=host,cited=set(),retrieved=set(),urls={},questions=set()))
            d["cited" if v.get("cited") else "retrieved"].add(i["id"])
            if v.get("cited"):
                d["questions"].add(i["question"])
                d["urls"].setdefault(v["url"].split("#")[0],set()).add(i["id"])
    return sorted([dict(domain=d["domain"],channel=channel(d["domain"],official),cited=sorted(d["cited"]),retrieved=sorted(d["retrieved"]-d["cited"]),
                        questions=len(d["questions"]),urls={u:len(ids) for u,ids in d["urls"].items()})
                   for d in domains.values()],key=lambda x:-len(x["cited"]))


def samples(s,snap):
    out = []
    for i in snap["items"]:
        a = json.loads(s.one("SELECT payload FROM monitor_answer WHERE id=:a",a=i["answer_id"])["payload"])
        out.append(dict(**i,text=a["text"],sources=a["sources"]))
    return out
