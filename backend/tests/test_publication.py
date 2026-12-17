import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.monitoring import db
from backend.app.knowledge import router,pipeline,publication as pub,indexing,vectors


@unittest.skipUnless(os.getenv("GEO_TEST_MYSQL")=="1","independent test DB")
class Publication(unittest.TestCase):
    def setUp(self):
        assert db.DB!=db.TEST and db.TEST.endswith("_test")
        self.enterContext(patch.object(db,"engine",return_value=db.engine(db.TEST)))
        self.enterContext(patch.object(router,"FILES",Path(self.enterContext(TemporaryDirectory()))))
        self.c=TestClient(app)
        self.k=self.api("/spaces",dict(name=uuid4().hex,brand="青屿"),code=201)["id"]
        base=f"/spaces/{self.k}"
        self.quote="青屿企业版成员上限为300人。青屿企业版成员上限为500人。"
        content="、".join(f"测试产品{i:03}" for i in range(100))+"。"+self.quote
        doc=self.api(base+"/documents",form=dict(kind="text",title="测试",content=content,
                    allow_llm=True,allow_embedding=True))["id"]
        data=dict(document_ids=[doc])
        data["preview_hash"]=self.api(base+"/runs/preview",data)["preview_hash"]
        r=self.api(base+"/runs",data,code=202)["id"]
        pipeline.tick()
        self.chunk=self.api(f"/runs/{r}/chunks")["rows"][0]
        with db.transaction() as s:
            self.j=s.execute("""INSERT INTO kb_extraction(run_id,request_key,status,stage,snapshot,usage_data)
                VALUES(:r,'test','succeeded','D',:snap,'{}')""",r=r,snap=db.encode(dict(space_id=self.k))).lastrowid
        self.path=f"/extractions/{self.j}/publication"

    def api(self,path,body=None,form=None,code=200,key=None):
        res=self.c.request("POST" if body is not None or form else "GET","/api/v1/knowledge"+path,json=body,data=form,
                           headers={"Idempotency-Key":key or uuid4().hex})
        self.assertEqual(res.status_code,code,res.text[:250])
        return res.json()

    def add(self,s,name,review=False,subject=None):
        quote=name if not subject else f"青屿企业版成员上限为{name}人。"
        start=self.chunk["body"].index(quote)
        p=dict(quote=quote,start=start,end=start+len(quote))
        if subject:
            p.update(subject="p",predicate="成员上限",value=name,unit="人",scope="",period="")
        else:
            p.update(name=name,id=name,type="Product",identifier="",aliases=[])
        res=dict(status="conflict" if review else "new",reason="存在冲突",subject=subject)
        return s.execute("""INSERT INTO kb_candidate(extraction_id,chunk_id,kind,payload,resolution)
            VALUES(:j,:i,:k,:p,:r)""",j=self.j,i=self.chunk["id"],k="fact" if subject else "entity",
            p=db.encode(p),r=db.encode(res)).lastrowid

    def decision(self,t,action,**kw):
        path=f"/reviews/{t['id']}"
        info=self.api(path)
        return path+"/decision",dict(decision=action,reason="复查原句",expected_version=info["revision"],
            baseline=info["baseline"],evidence_ids=[self.chunk["id"]],**kw)

    def test_batch(self):
        with db.transaction() as s:
            for i in range(100):
                self.add(s,f"测试产品{i:03}",i>=95)
        for _ in range(2):
            self.api(self.path,{},code=202)
        while pub.tick():
            pass
        rows=self.api(self.path)["tasks"]
        self.assertEqual(len(rows),100)
        self.assertEqual(sum(t["status"]=="published" for t in rows),95)
        self.assertEqual(len(self.api(f"/spaces/{self.k}/reviews")),5)
        url,d=self.decision(rows[-1],"reject")
        first=self.api(url,d,key="test",code=202)
        pub.tick()
        self.assertEqual(self.api(url,d,key="test",code=202),first)
        self.api(url,d,code=409)
        row=self.api(self.path)["tasks"][-1]
        self.assertEqual(row["status"],"rejected")
        self.assertIsNone(row["version_id"])
        url,d=self.decision(rows[-2],"accept")
        self.api(url,d,code=202)
        pub.tick()
        self.assertEqual(self.api(self.path)["tasks"][-2]["status"],"published")

    def test_conflict(self):
        with db.transaction() as s:
            subject=self.add(s,"青屿企业版")
            for n in ("300","500"):
                self.add(s,n,True,subject)
        self.api(self.path,{},code=202)
        while pub.tick():
            pass
        _,a,b=self.api(self.path)["tasks"]
        stale,data=self.decision(b,"accept")
        for action,patch_value in [("edit",{"value":"800"}),("accept",{})]:
            url,d=self.decision(a,action,patch=patch_value)
            self.api(url,d,code=202)
            pub.tick()
        self.api(stale,data,code=409)
        url,d=self.decision(b,"accept")
        self.api(url,d,code=202)
        pub.tick()
        ent,a,b=self.api(self.path)["tasks"]
        self.assertEqual(a["version_status"],"superseded")
        self.assertEqual(b["version_status"],"active")
        self.api(f"/versions/{ent['version_id']}/withdraw",{},code=409)
        path=f"/versions/{a['version_id']}/restore"
        request=self.api(path,{},key="restore",code=202)
        self.assertEqual(self.api(path,{},key="restore",code=202),request)
        self.api(path,{},code=409)
        pub.tick()
        row=self.api(self.path)["tasks"][-1]
        self.assertEqual(row["status"],"waiting_review")
        url,d=self.decision(row,"accept")
        self.api(url,d,code=202)
        pub.tick()
        latest=self.api(self.path)["tasks"][-1]["version_id"]
        version=self.api(f"/versions/{latest}/evidence")
        self.assertEqual(version["previous_id"],b["version_id"])
        self.assertEqual(version["snapshot"]["value"],"300")
        self.assertEqual(len(version["sources"]),1)

    def test_dependencies(self):
        with db.transaction() as s:
            s.execute("""UPDATE kb_document d JOIN kb_source src ON src.id=d.source_id
                SET d.allow_embedding=0 WHERE src.space_id=:k""",k=self.k)
            subject=self.add(s,"青屿企业版",True)
            self.add(s,"300",False,subject)
        self.api(self.path,{},code=202)
        while pub.tick():
            pass
        rows=self.api(self.path)["tasks"]
        self.assertEqual([x["status"] for x in rows],["waiting_review"]*2)
        url,d=self.decision(rows[0],"accept")
        self.api(url,dict(d,evidence_ids=[0]),code=404)
        self.api(url,d,code=202)
        while pub.tick():
            pass
        report=self.api(self.path)
        self.assertEqual([x["status"] for x in report["tasks"]],["published"]*2)
        self.assertFalse(report["index"])

    def test_auto_workspace(self):
        from backend.app.knowledge import mining,extract
        base=f"/spaces/{self.k}"
        docs=self.api(base+"/documents")
        data=dict(document_ids=[docs[0]["id"]],automation=dict(max_chunks=1,max_tokens=2000,verify=True))
        with patch.object(mining,"AGENT_KEY","test"):
            data["preview_hash"]=self.api(base+"/runs/preview",data)["preview_hash"]
            r=self.api(base+"/runs",data,code=202)["id"]
            pipeline.tick()
        q="青屿企业版成员上限为300人。"
        batch=extract.Batch.model_validate(dict(entities=[dict(name="青屿企业版",id="p",type="Product",quote=q)],
            facts=[dict(subject="p",predicate="人数上限",value="300",unit="人",quote=q)],relations=[]))
        def answer(prompt,data,*args):
            if "body" in data:
                return batch,12
            return mining.Opinions(items={i:dict(equivalent=True,reason="语义一致") for i in data}),8
        with patch.object(extract,"ask",side_effect=answer) as ask:
            mining.tick()
            self.assertEqual(ask.call_count,2)
        while pub.tick():
            pass
        w=self.api(base+"/workspace")
        self.assertEqual(len(w["items"]),2)
        self.assertEqual(w["runs"][0]["jobs"][0]["usage_data"]["verify_tokens"],8)
        graph=self.api(base+"/graph?limit=2")
        self.assertEqual(len(graph["edges"]),1)
        v=graph["edges"][0]["version"]
        self.assertEqual(self.api(base+f"/versions/{v}")["snapshot"]["value"],"300")
        self.api(f"/versions/{v}/revise",{},code=202)
        pub.tick()
        self.assertEqual(len(self.api(base+"/workspace")["waiting"]),1)
        self.assertTrue(any(x.get("review") for x in self.api(base+"/graph?pending=true")["edges"]))
        other=self.api("/spaces",dict(name=uuid4().hex,brand="测试"),code=201)["id"]
        self.api(f"/spaces/{other}/versions/{v}",code=404)
        self.api(f"/spaces/{other}/graph?root="+graph["edges"][0]["source"],code=404)

    def test_qa(self):
        from backend.app.knowledge import retrieval as rag,extract
        with db.transaction() as s:
            s.execute("""UPDATE kb_document d JOIN kb_source src ON src.id=d.source_id
                SET d.visibility='public' WHERE src.space_id=:k""",k=self.k)
            subject=self.add(s,"青屿企业版")
            self.add(s,"300",False,subject)
            self.add(s,"500",True,subject)
        self.api(self.path,{},code=202)
        while pub.tick():
            pass
        base=f"/spaces/{self.k}"
        q=dict(query="青屿企业版成员上限是多少人？",scope="public")
        def query(d):
            return dict(d,preview_hash=self.api(base+"/query-preview",d)["preview_hash"])
        def choose(prompt,body,*args):
            hits=[int(i) for i,x in body["evidence"].items() if x["kind"]=="fact"]
            return rag.Choice(evidence_ids=hits+[9999999]),13
        with patch.object(extract,"ask",side_effect=choose) as model,patch.object(vectors,"embed_documents") as embedding:
            items=self.api(base+"/search",q)["evidence"]
            self.assertFalse(model.called or embedding.called)
            self.assertFalse(any("500人" in v["text"] for v in items))
            d=query(dict(q,allow_llm=True))
            out=self.api(base+"/ask",d,key="same")
            self.assertEqual(self.api(base+"/ask",d,key="same"),out)
            self.assertEqual(model.call_count,1)
            self.assertEqual(len(out["claims"]),1)
            self.assertIn("300人",out["claims"][0]["text"])
            url,decision=self.decision(self.api(self.path)["tasks"][-1],"accept")
            self.api(url,decision,code=202)
            pub.tick()
            self.api(base+"/ask",d,code=409)
            updated=self.api(base+"/ask",query(d))
            self.assertIn("500人",updated["claims"][0]["text"])
            self.assertNotIn("300人",str(updated["evidence"]))
            v=next(x for x in updated["evidence"] if x["kind"]=="fact")
            with db.transaction() as s:
                s.execute("UPDATE kb_index_event SET status='done' WHERE evidence_id=:e",e=v["id"])
            with patch.object(vectors,"milvus",side_effect=ConnectionError()):
                fallback=self.api(base+"/search",query(dict(q,semantic=True)))
                self.assertIn("降级",fallback["usage"]["notice"][0])
                self.assertTrue(fallback["evidence"])
            self.api(f"/versions/{v['version_id']}/withdraw",{})
            self.assertFalse(self.api(base+"/ask",query(d))["claims"])
            self.assertFalse(self.api(base+"/ask",query(dict(d,query="无关天气")) )["claims"])

    def test_agents(self):
        from backend.app.knowledge import linked
        from backend.app.monitoring import catalog
        from backend.app.agents.agent_1004 import check
        with patch.dict(catalog.MODELS["deepseek-flash"],available=True):
            p=self.c.post("/api/v1/monitoring/projects",json=dict(name=uuid4().hex,brand="青屿",
                domain="example.org",models=["deepseek-flash"])).json()["id"]
        path=f"/api/v1/knowledge/spaces/{self.k}/projects/{p}"
        self.assertEqual(self.c.put(path).status_code,200)
        with db.transaction() as s:
            s.execute("""UPDATE kb_document d JOIN kb_source src ON src.id=d.source_id
                SET d.visibility='public' WHERE src.space_id=:k""",k=self.k)
            sub=self.add(s,"青屿企业版")
            self.add(s,"300",False,sub)
            self.add(s,"测试产品001")
            s.execute("""UPDATE kb_candidate SET payload=JSON_SET(payload,'$.type','Feature')
                WHERE extraction_id=:j AND payload->>'$.name'='测试产品001'""",j=self.j)
            s.execute("""UPDATE kb_candidate SET payload=JSON_SET(payload,'$.type','Brand','$.aliases',JSON_ARRAY('青屿'))
                WHERE id=:i""",i=sub)
        self.api(self.path,{},code=202)
        while pub.tick():
            pass
        with db.transaction() as s:
            text="青屿企业版成员上限为500人。"
            a=dict(mention="no",citation="unknown")
            linked.enrich(s,p,"1001",a,"成员上限",text)
            self.assertEqual(a["mention"],"no")
            self.assertIn("需核对",a["knowledge"][0]["comparison"])
            b=dict(entities=[dict(name="青屿企业版",relation="competitor")])
            linked.enrich(s,p,"1002",b,"",text)
            self.assertEqual(b["entities"][0]["relation"],"primary")
            knowledge=linked.topics(s,p)
            self.assertTrue(knowledge["topics"])
            issue=check(dict(question="青屿企业版如何使用",keyword="使用说明"),
                        dict(mode="natural",brands=[],knowledge=knowledge),set())
            self.assertTrue(issue)
            self.assertTrue(linked.diagnosis(s,p,[dict(question="成员上限",id=1)]))
        self.assertEqual(self.c.delete(path).status_code,200)
        with db.transaction() as s:
            self.assertFalse(linked.topics(s,p))

    def test_permission_change_during_answer(self):
        from backend.app.knowledge import retrieval,extract
        with db.transaction() as s:
            s.execute("""UPDATE kb_document d JOIN kb_source src ON src.id=d.source_id
                SET d.visibility='public' WHERE src.space_id=:k""",k=self.k)
            self.add(s,"青屿企业版")
        self.api(self.path,{},code=202)
        pub.tick()
        base=f"/spaces/{self.k}"
        def revoked(prompt,data,*_):
            with db.transaction() as s:
                s.execute("""UPDATE kb_document d JOIN kb_source src ON src.id=d.source_id
                    SET d.allow_llm=0 WHERE src.space_id=:k""",k=self.k)
            return retrieval.Choice(evidence_ids=[int(next(iter(data["evidence"])))]),1
        d=dict(query="青屿企业版",allow_llm=True)
        d["preview_hash"]=self.api(base+"/query-preview",d)["preview_hash"]
        with patch.object(extract,"ask",side_effect=revoked):
            self.api(base+"/ask",d,code=409)
        d["preview_hash"]=self.api(base+"/query-preview",d)["preview_hash"]
        with patch.object(extract,"ask") as llm:
            self.assertFalse(self.api(base+"/ask",d)["claims"])
            self.assertFalse(llm.called)

    def test_local_scope(self):
        from backend.app.knowledge import extract
        with db.transaction() as s:
            self.add(s,"青屿企业版")
        self.api(self.path,{},code=202)
        pub.tick()
        base=f"/spaces/{self.k}"
        q=dict(query="青屿企业版")
        self.assertFalse(self.api(base+"/search",q)["evidence"])
        d=dict(q,scope="all",semantic=True,allow_llm=True)
        d.update(preview_hash=self.api(base+"/query-preview",d)["preview_hash"])
        with patch.object(vectors,"embed_documents") as vec,patch.object(extract,"ask") as model:
            res=self.api(base+"/ask",d)
            self.assertTrue(res["evidence"])
            self.assertFalse(res["claims"] or vec.called or model.called)

    def test_auto_authorization(self):
        from backend.app.knowledge import mining
        base=f"/spaces/{self.k}"
        doc=self.api(base+"/documents",form=dict(kind="text",title="内部",content="不可外发"))["id"]
        d=dict(document_ids=[doc],automation=dict(max_chunks=1,max_tokens=200,verify=True))
        with patch.object(mining,"AGENT_KEY","test"):
            self.api(base+"/runs/preview",d,code=403)
            d["document_ids"]=[self.chunk["document_id"]]
            d["preview_hash"]=self.api(base+"/runs/preview",d)["preview_hash"]
            d["automation"]["max_chunks"]=10
            self.api(base+"/runs",d,code=409)
            d["automation"]["max_chunks"]=1
            r=self.api(base+"/runs",d,code=202)["id"]
            pipeline.tick()
            self.assertEqual(self.api(f"/runs/{r}/extractions"),[])
            self.assertEqual(self.api(f"/runs/{r}")["snapshot"]["selected"],[])

    def test_index(self):
        live=os.getenv("GEO_LIVE_INDEX")=="1"
        name="kb_test_"+uuid4().hex
        self.enterContext(patch.object(indexing,"COLLECTION",name))
        with db.transaction() as s:
            self.add(s,"测试产品001")
        self.api(self.path,{},code=202)
        pub.tick()
        v=self.api(self.path)["tasks"][0]["version_id"]
        def isolate():
            with db.transaction() as s:
                s.execute("""UPDATE kb_index_event SET retry_at=UTC_TIMESTAMP(6)
                    WHERE collection_name=:n""",n=name)
        with patch.object(vectors,"milvus",side_effect=ConnectionError()):
            indexing.tick(name)
        self.assertEqual(self.api(self.path)["index"][0]["status"],"queued")
        isolate()
        if not live:
            self.enterContext(patch.object(vectors,"milvus",return_value=[name]))
            self.enterContext(patch.object(vectors,"embed_documents",return_value=([[1.]],{"total_tokens":1})))
        try:
            indexing.tick(name)
            self.assertEqual(self.api(self.path)["index"][0]["status"],"done")
            with db.transaction() as s:
                eid=s.one("SELECT id FROM kb_evidence WHERE version_id=:v",v=v)["id"]
                self.assertTrue(indexing.eligible(s,eid))
            def query():
                return vectors.milvus("entities/query",collectionName=name,filter=f"id in [{eid}]",
                                      outputFields=["id"],consistencyLevel="Strong")
            if live:
                self.assertEqual(len(query()),1)
            self.api(f"/versions/{v}/withdraw",{})
            with db.transaction() as s:
                self.assertFalse(indexing.eligible(s,eid))
            indexing.tick(name)
            if live:
                self.assertEqual(query(),[])
        finally:
            if live and name in vectors.milvus("collections/list"):
                vectors.milvus("collections/drop",collectionName=name)
