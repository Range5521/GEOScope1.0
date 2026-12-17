"""Node E. All object references are resolved inside the extraction's space."""
import json
import re
from ..monitoring.catalog import norm,digest
from ..monitoring.db import encode
from .extract import names

SENSITIVE=re.compile(r"1[3-9]\d{9}|[\w.-]+@[\w.-]+\.\w+|身份证|密码|密钥|sk-[\w.-]{8,}|\d{17}[\dX]",re.I)
WEIGHTS={"证据可靠性":30,"一致性":20,"来源权威性":15,"完整性":15,"时效性":10,"语义准确性":10}


def current(s,k,kind,obj):
    v=s.one("""SELECT id,snapshot,object_id,visibility FROM kb_version
        WHERE space_id=:k AND kind=:kind AND object_id=:o AND status='active'""",k=k,kind=kind,o=obj)
    if v:
        v["snapshot"]=json.loads(v["snapshot"])
    return v


def endpoint(s,row,ref):
    target=s.one("""SELECT v.object_id FROM kb_review_task t JOIN kb_candidate c ON c.id=t.candidate_id
        JOIN kb_version v ON v.id=t.version_id AND v.space_id=t.space_id AND v.kind='entity'
        WHERE t.space_id=:k AND c.id=:i AND c.extraction_id=:j AND t.status='published'""",
        k=row["space_id"],i=ref,j=row["extraction_id"])
    return current(s,row["space_id"],"entity",target["object_id"]) if target else None


def inspect(s,row,d):
    k,kind,r=row["space_id"],row["kind"],row["resolution"]
    action=d.get("decision")
    p={**row["payload"],**d.get("patch",{})}
    q=p["quote"]
    doc=s.one("""SELECT c.body,c.flags,d.visibility,d.allow_embedding,src.kind,
        NOT EXISTS(SELECT 1 FROM kb_document x WHERE x.source_id=d.source_id AND x.version>d.version) latest
        FROM kb_chunk c JOIN kb_capture a ON a.id=c.capture_id JOIN kb_document d ON d.id=a.document_id
        JOIN kb_source src ON src.id=d.source_id JOIN kb_extraction j ON j.run_id=a.run_id
        WHERE c.id=:i AND src.space_id=:k AND j.id=:j""",i=row["chunk_id"],k=k,j=row["extraction_id"])
    if not doc:
        raise ValueError("source mismatch")
    hard=[]
    issues=[]
    old=None
    targets=[]
    if r["status"] in ("review","conflict") and not action and r["reason"]!="关联实体待核对":
        issues.append(r["reason"])
    if SENSITIVE.search(q):
        hard.append("敏感信息，需提交脱敏资料")
    if json.loads(doc["flags"]) and not action:
        issues.append("清洗阶段存在风险提示")
    if kind=="entity":
        fields=[p["name"],p["identifier"],*p["aliases"]]
        code=norm(p["identifier"])
        ids=set()
        for name in names(p):
            ids.update(x["id"] for x in s.rows("""SELECT e.id FROM kb_entity e JOIN kb_entity_alias a ON a.entity_id=e.id
                WHERE e.space_id=:k AND e.category=:c AND a.alias_name=:n""",k=k,c=p["type"],n=name))
        if code:
            ids.update(x["id"] for x in s.rows("""SELECT id FROM kb_entity WHERE space_id=:k AND category=:c
                AND identifier=:n""",k=k,c=p["type"],n=code))
        linked=endpoint(s,row,r["target"]) if r.get("target")!=row["candidate_id"] and r.get("target") else None
        if linked:
            ids.add(linked["object_id"])
        elif r["status"]=="merge" and action!="split":
            hard.append("融合目标未核实")
        targets=[v for i in sorted(ids) if (v:=current(s,k,kind,i))]
        if action=="merge":
            old=next((t for t in targets if t["id"]==d.get("target_version")),None)
            if not old:
                hard.append("请选择当前库中的匹配版本")
        elif action=="split":
            if code and any(norm(t["snapshot"]["identifier"])==code for t in targets):
                hard.append("相同唯一标识不可拆分")
        elif targets:
            if len(targets)==1 and (linked or (len(code)>=6 and norm(targets[0]["snapshot"]["identifier"])==code)):
                old=targets[0]
            else:
                hard.append("已有相近实体，请选择合并或拆分")
        if old and code and old["snapshot"]["identifier"] and norm(old["snapshot"]["identifier"])!=code:
            hard.append("唯一标识不一致，禁止合并")
        if r.get("restore_from"):
            previous=s.one("""SELECT object_id FROM kb_version WHERE id=:v AND space_id=:k AND kind='entity'""",
                           v=r["restore_from"],k=k)
            obj=previous["object_id"]
            old=current(s,k,kind,obj)
            if targets and not old:
                hard.append("当前已有其他同名实体，请重新抽取核对")
            elif not old:
                p["existing_id"]=obj
        slot=None
    else:
        fields=[p.get(f,"") for f in ("value","unit","scope","period")]
        refs=["subject","object"] if kind=="relation" else ["subject"]
        for f in refs:
            v=endpoint(s,row,r[f])
            if not v:
                hard.append("关联实体未核实")
                continue
            p[f+"_id"]=v["object_id"]
            if not any(n in norm(q) for n in names(v["snapshot"])):
                hard.append("原句未明确指向关联实体")
            if v["visibility"]=="internal" and doc["visibility"]=="public":
                hard.append("公开知识不可关联内部实体")
        slot=digest(encode([norm(p.get(x,"")) for x in ("predicate","scope","period")]))
        if kind=="relation" and p.get("subject_id")==p.get("object_id"):
            hard.append("关系端点不能相同")
        if all(f+"_id" in p for f in refs):
            extra=" AND object_id=:obj" if kind=="relation" else ""
            found=s.one(f"SELECT id FROM kb_{kind} WHERE subject_id=:sub AND slot=:slot"+extra,
                        sub=p["subject_id"],obj=p.get("object_id"),slot=slot)
            if found:
                old=current(s,k,kind,found["id"])
                p["existing_id"]=found["id"]
        if kind=="fact":
            if re.fullmatch(r"[\d,.]+",p["value"]) and not p["unit"] and not action:
                issues.append("纯数值缺少单位")
            if p["period"] and not action:
                issues.append("请确认有效期及分期范围")
            if not action and not p["period"] and p.get("subject_id"):
                others=s.rows("""SELECT snapshot FROM kb_version WHERE space_id=:k AND kind='fact'
                    AND status='active' AND snapshot->>'$.subject_id'=:i""",k=k,i=str(p["subject_id"]))
                if any(v.get("period") and norm(v["predicate"])==norm(p["predicate"])
                       and norm(v["scope"])==norm(p["scope"]) for v in (json.loads(x["snapshot"]) for x in others)):
                    issues.append("已有分期属性，请明确适用时间")
            if action=="coexist" and (not p["period"] or old):
                hard.append("分期须有原文支持的独立时间范围")
            if old and any(old["snapshot"][x]!=p[x] for x in ("value","unit")) and not action:
                issues.append("与在用版本数值或单位冲突")
        if p["predicate"] not in q and not action and not r.get("verification",{}).get("equivalent"):
            issues.append("原句未逐字出现谓词")
    if old and action=="edit" and any(p[x]!=row["payload"][x] for x in ("period","scope")):
        hard.append("修订后的范围已有在用版本，请单独核对")
    if old and old["visibility"]!=doc["visibility"]:
        hard.append("禁止跨可见范围融合")
    valid=doc["body"][p["start"]:p["end"]]==q and all(f in q for f in fields)
    if kind=="fact" and re.fullmatch(r"[0-9.]+",p["value"]):
        valid=valid and bool(re.search(r"(?<![0-9.])"+re.escape(p["value"])+r"(?![0-9.])\s*"+re.escape(p["unit"]),q))
    if not valid:
        hard.append("原句或修订内容缺少证据")
    if not doc["latest"] and not action:
        issues.append("来源已有新版本")
    if re.search("不支持|不超过|并非|取消|停止|废止|已失效|不再",q) and not action:
        issues.append("原句含否定或限定条件")
    scores=[(int(valid),"原文定位与字段逐字核对"),(int(not hard and not issues),"冲突和归属检查"),
            (.8 if doc["kind"] in ("file","text") else .6,"用户提供资料或网页，未独立认证"),
            (int(not hard),"必填项及端点"),(int(doc["latest"]),"是否最新资料版本"),
            (int(not issues),"谓词与否定词规则或人工核对")]
    parts={key:dict(value=value,reason=reason) for key,(value,reason) in zip(WEIGHTS,scores)}
    score=round(sum(WEIGHTS[key]*part["value"] for key,part in parts.items()))
    problems=list(dict.fromkeys(hard+issues))
    if score<90 and not problems and not action:
        problems.append("综合评分不足 90")
    quality=dict(verification=r.get("verification"),score=score,parts=parts,issues=problems,targets=targets,current=old,
                 visibility=doc["visibility"],allow_embedding=bool(doc["allow_embedding"]))
    return quality,p,slot
