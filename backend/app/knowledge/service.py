"""Current evidence is a capability: never trust a stale index hit or agent snapshot."""
import json
import re
from datetime import date,datetime,timezone,timedelta
from ..monitoring.catalog import require,norm,digest
from ..monitoring.db import encode
from .router import space
from . import indexing


def effective(period):
    """Unparseable periods stay in the management UI until explicitly clarified."""
    if not period:
        return True
    today=datetime.now(timezone(timedelta(hours=8))).date()
    value=period.strip().replace("年","-").replace("月","-").replace("日","").rstrip("-")
    if re.fullmatch(r"\d{4}",value):
        return int(value)==today.year
    if re.fullmatch(r"\d{4}-\d{1,2}",value):
        return list(map(int,value.split("-")))==[today.year,today.month]
    years=re.fullmatch(r"(\d{4})-?[至到~—-](\d{4})",value)
    if years:
        return int(years[1])<=today.year<=int(years[2])
    parts=re.split(r"[至到~—]",value)
    try:
        days=[date(*map(int,x.rstrip("-").split("-"))) for x in parts]
        return len(days)<=2 and days[0]<=today<=days[-1]
    except (ValueError,TypeError,OverflowError):
        return False


def canonical(text):
    t=norm(text)
    for a,b in (("创立","成立"),("创建","成立"),("人数上限","成员上限"),("容纳","成员上限"),("多少人","成员上限"),("哪一年","时间"),("什么时候","时间")):
        t=t.replace(a,b)
    return t


def terms(text):
    result=set()
    for w in re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+",canonical(text)):
        if w.isascii() or len(w)<2:
            result.add(w)
        else:
            result.update(w[i:i+2] for i in range(len(w)-1))
    return result


def relevance(q,item):
    query=canonical(q)
    title=canonical(item["text"])
    return (len(terms(q)&terms(title))+int(query in title)*8+
            sum(4 for n in item["names"] if canonical(n) in query)+
            (6 if item["predicate"] and canonical(item["predicate"]) in query else 0))


class KnowledgeService:
    def __init__(self,s,k,scope="public"):
        self.space=space(s,k)
        self.k=k
        require(scope in ("public","all"),"范围无效")
        rows=s.rows("""SELECT e.id,e.version_id,e.chunk_id,e.quote,e.start_pos,v.kind,v.object_id,
            v.snapshot,v.created_at published_at,v.visibility,c.locations,c.body,
            d.id document_id,d.version,d.allow_llm,d.allow_embedding,a.locator,src.title,
            a.created_at captured_at,ix.status index_status
            FROM kb_version v JOIN kb_evidence e ON e.version_id=v.id
            JOIN kb_chunk c ON c.id=e.chunk_id JOIN kb_capture a ON a.id=c.capture_id
            JOIN kb_document d ON d.id=a.document_id JOIN kb_source src ON src.id=d.source_id
            LEFT JOIN kb_index_event ix ON ix.evidence_id=e.id AND ix.operation='upsert' AND ix.collection_name=:name
            WHERE v.space_id=:k AND src.space_id=:k AND v.status='active' AND d.visibility=v.visibility
            AND (:scope='all' OR v.visibility='public') ORDER BY v.id DESC,e.id""",
            k=k,scope=scope,name=indexing.COLLECTION)
        valid=[]
        entities={}
        for x in rows:
            p=json.loads(x.pop("snapshot"))
            start=x["start_pos"]
            end=start+len(x["quote"])
            if x.pop("body")[start:end]!=x["quote"] or not effective(p.get("period","")):
                continue
            x["locations"]=[l["label"] for l in json.loads(x["locations"]) if l["start"]<end and l["end"]>start]
            if x["kind"]=="entity":
                entities[x["object_id"]]=p
            valid.append((x,p))
        self.rows={}
        for x,p in valid:
            q=x["quote"]
            kind=x["kind"]
            ids=[p.get("subject_id")] if kind!="entity" else [x["object_id"]]
            if kind=="relation":
                ids.append(p.get("object_id"))
            if any(i not in entities for i in ids):
                continue
            names=[]
            for i in ids:
                ent=entities[i]
                choices=[n for n in [ent["name"],*ent["aliases"]] if n in q]
                if choices:
                    names.append(choices[0])
            if len(names)!=len(ids):
                continue
            value=p.get("value","")+p.get("unit","")
            pred=p.get("predicate","")
            if kind=="fact" and any(p[f] not in q for f in ("value","unit","scope","period")):
                continue
            aliases=[a for a in p.get("aliases",[]) if a in q]
            fields=[names[0],pred,value or "、".join(names[1:]),p.get("scope"),p.get("period")]
            if kind=="entity":
                fields.extend(aliases)
                # Entity evidence may contain numbers belonging to a superseded fact.
                # Cite the exact name span instead of exposing those stale values.
                if not aliases:
                    x["start_pos"]+=q.index(names[0])
                    x["quote"]=names[0]
            x.update(text=" · ".join(f for f in fields if f),names=names+aliases,
                     predicate=pred,value=value,period=p.get("period",""),category=p.get("type"),
                     subject_id=ids[0],object_ref=p.get("object_id"),scope=p.get("scope",""))
            self.rows[x["id"]]=x
        self.hash=digest(encode([self.k,scope,self.rows]))

    def get_knowledge_snapshot(self):
        return dict(space_id=self.k,hash=self.hash,versions=sorted({x["version_id"] for x in self.rows.values()}))

    def get_evidence(self,i):
        return self.rows.get(i)

    def search_entities(self,name):
        return [x for x in self.rows.values() if x["kind"]=="entity" and any(norm(name) in norm(n) for n in x["names"])]

    def get_entity_facts(self,i):
        return [x for x in self.rows.values() if x["kind"]=="fact" and x["subject_id"]==i]

    def get_related_entities(self,i):
        return [x for x in self.rows.values() if x["kind"]=="relation" and i in (x["subject_id"],x["object_ref"])]

    def get_brand_profile(self):
        return self.search_entities(self.space["brand"])

    def search_knowledge(self,query):
        scored=[(relevance(query,x),i) for i,x in self.rows.items()]
        return [i for score,i in sorted(scored,reverse=True) if score>0]

    def fuse(self,local,semantic,limit):
        scores={}
        for ranking in (local,semantic):
            for rank,i in enumerate(ranking):
                if i in self.rows:
                    scores[i]=scores.get(i,0)+1/(30+rank)
        hits=[]
        seen=set()
        for i in sorted(scores,key=scores.get,reverse=True):
            x=self.rows[i]
            if x["version_id"] in seen:
                continue
            hits.append(i)
            seen.add(x["version_id"])
            if len(hits)>=limit:
                break
        return hits
