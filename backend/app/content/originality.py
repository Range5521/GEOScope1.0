"""Project-local overlap checks. Only opted-in versions go to embeddings."""
import re
from ..knowledge import vectors
from ..monitoring.catalog import digest
from ..monitoring import db

COLLECTION = "content_v1_"+digest(f"{db.DB}:{vectors.MODEL}:{vectors.DIM}")[:16]


def fragments(text):
    compact = re.sub(r"[\W_]+","",text.casefold())
    return {compact[i:i+10] for i in range(len(compact)-9)}


def compare(body, others):
    base=fragments(body)
    if not base:
        return []
    matches=[]
    for row in others:
        common = base & fragments(row["body_md"])
        if len(common)<8:
            continue
        snippet=next((line[:100] for line in body.splitlines() if common & fragments(line)), "")
        matches.append(dict(title=row["title"],version_id=row["id"],ratio=round(len(common)/len(base),3),
                            length=len(body),snippet=snippet))
    return sorted(matches,key=lambda x:x["ratio"],reverse=True)[:5]


def vector_matches(pid,aid,vid,body,others):
    if COLLECTION not in vectors.milvus("collections/list",timeout=4):
        vectors.milvus("collections/create",collectionName=COLLECTION,dimension=vectors.DIM,
                       metricType="COSINE",autoId=False)
    parts=[body[i:i+700] for i in range(0,len(body),700) if body[i:i+700].strip()]
    vecs,_=vectors.embed_documents(parts)
    rows=[dict(id=vid*32+i,project_id=pid,article_id=aid,version_id=vid,vector=v)
          for i,v in enumerate(vecs)]
    vectors.milvus("entities/upsert",collectionName=COLLECTION,data=rows)
    known={x["id"]:x["title"] for x in others}
    found={}
    for vec in vecs:
        hits=vectors.milvus("entities/search",collectionName=COLLECTION,data=[vec],
            filter=f"project_id == {int(pid)} and article_id != {int(aid)}",
            outputFields=["version_id"],limit=5,consistencyLevel="Strong",timeout=6)
        for h in hits:
            other,score=int(h["version_id"]),float(h["distance"])
            if other in known and score>=0.82:
                found[other]=max(found.get(other,0),score)
    return [dict(title=known[i],version_id=i,similarity=round(found[i],3))
            for i in sorted(found,key=found.get,reverse=True)[:5]]
