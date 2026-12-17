"""Milvus REST v2 and DashScope. Live checks use synthetic input only."""
import math
import os
from uuid import uuid4
import requests
from ..monitoring import db  # load backend/.env

URI=os.getenv("MILVUS_URI","http://127.0.0.1:19530").rstrip("/")
MODEL=os.getenv("KB_EMBED_MODEL","qwen3.7-text-embedding")
DIM=int(os.getenv("KB_EMBED_DIMENSIONS","1024"))
KEY=os.getenv("KB_EMBED_API_KEY")
BASE=os.getenv("KB_EMBED_BASE_URL","https://dashscope.aliyuncs.com/compatible-mode/v1").rstrip("/")


def embed_documents(texts):
    if not KEY or not 1<=len(texts)<=20 or not all(t.strip() for t in texts):
        raise ValueError("向量密钥或输入无效")
    resp=requests.post(BASE+"/embeddings",json=dict(model=MODEL,input=texts,dimensions=DIM),
                       headers={"Authorization":"Bearer "+KEY},timeout=45,allow_redirects=False)
    resp.raise_for_status()
    body=resp.json()
    rows=sorted(body["data"],key=lambda x:x["index"])
    vectors=[x["embedding"] for x in rows]
    if [x["index"] for x in rows]!=list(range(len(texts))) or any(
            len(v)!=DIM or not all(map(math.isfinite,v)) or not any(v) for v in vectors):
        raise ValueError("向量返回数量、维度或数值异常")
    return vectors,body.get("usage",{})


def embed_query(text):
    return embed_documents([text])[0][0]


def milvus(path,timeout=25,**payload):
    token=os.getenv("MILVUS_TOKEN")
    headers={"Authorization":"Bearer "+token} if token else {}
    resp=requests.post(URI+"/v2/vectordb/"+path,json=payload,headers=headers,timeout=timeout,allow_redirects=False)
    resp.raise_for_status()
    body=resp.json()
    if body.get("code")!=0:
        raise RuntimeError(str(body.get("code"))+" "+body.get("message","")[:180])
    return body.get("data")


def health():
    try:
        milvus("collections/list",timeout=2)
        online=True
    except (requests.RequestException,RuntimeError,ValueError):
        online=False
    return dict(milvus=online,model=MODEL,dimensions=DIM,configured=bool(KEY))


def smoke():
    name="kb_check_"+uuid4().hex
    def call(endpoint,**params):
        return milvus(endpoint,collectionName=name,**params)
    call("collections/create",dimension=DIM,metricType="COSINE",autoId=False)
    try:
        vectors,usage=embed_documents(["文档权限管理支持限制访客编辑权限","今天的天气适合户外活动","如何限制访客修改文档？"])
        call("entities/insert",data=[dict(id=1,space_id=1,vector=vectors[0]),
             dict(id=2,space_id=1,vector=vectors[1]),dict(id=3,space_id=2,vector=vectors[2])])
        def query():
            return call("entities/search",data=[vectors[2]],filter="space_id == 1",limit=3,
                        consistencyLevel="Strong",outputFields=["space_id"])
        rows=query()
        if [int(x["id"]) for x in rows]!=[1,2]:
            raise RuntimeError("排序或空间隔离测试未通过")
        call("entities/delete",filter="id in [1]")
        if [int(x["id"]) for x in query()]!=[2]:
            raise RuntimeError("删除测试未通过")
        print("Milvus OK",MODEL,DIM,usage)
    finally:
        call("collections/drop")


if __name__=="__main__":
    smoke()
