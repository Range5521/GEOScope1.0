import os
import unittest
from unittest.mock import patch
from uuid import uuid4
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.monitoring import db,worker,catalog,runs
from backend.app.diagnosis import worker as diag
from backend.app.diagnosis.data import measures,sources
from backend.app.diagnosis.web import allowed
from backend.app.agents.agent_1005 import verify


class Diagnosis(unittest.IsolatedAsyncioTestCase):
    def test_metrics(self):
        m=measures([dict(mention=mention,citation=citation,is_ordered=ordered,rank_no=rank) for mention,citation,ordered,rank in
            [("yes","yes",1,1),("yes","no",1,3),("no","unknown",1,None),("yes","no",0,None)]])
        self.assertEqual(m["score"],49.6)
        self.assertIsNone(measures([])["score"])
        self.assertFalse(verify({"evidence":{"s1":"虚构"}},{"s1":"原句"}))
        self.assertFalse(allowed("https://other.org","example.org"))
        self.assertEqual(sources([dict(id=7,question="Q",sources=[dict(url="https://example.org",cited=False)])])[0]["cited"],[])

    @unittest.skipUnless(os.getenv("GEO_TEST_MYSQL")=="1","test DB")
    async def test_run(self):
        assert db.DB!=db.TEST and db.TEST.endswith("_test")
        with patch.object(db,"engine",return_value=db.engine(db.TEST)),patch.dict(catalog.KEYS,deepseek="fake"),patch.object(runs,"AGENT_KEY","fake"),patch.dict(catalog.MODELS["deepseek-flash"],available=True):
            await self.exercise()

    async def exercise(self):
        c=TestClient(app)
        def api(path,body=None,method=None):
            res=c.request(method or ("POST" if body is not None else "GET"),"/api/v1/"+path,json=body,headers={"Idempotency-Key":"test"})
            self.assertTrue(res.is_success,(path,res.status_code,res.text[:200]))
            return res.json()
        p=api("monitoring/projects",dict(name=uuid4().hex,brand="青屿",domain="example.org",category="协作软件",models=["deepseek-flash"]))["id"]
        base=f"monitoring/projects/{p}"
        api(base+"/questions/import",dict(lines=["哪些协作软件适合小团队？"],dry_run=False))
        pr=api(base)
        mid=api(base+"/runs",dict(revision=pr["revision"],question_ids=[pr["questions"][0]["id"]],model_config_ids=[pr["models"][0]["id"]]))["run_id"]
        async def fake(j):
            if j["stage"]=="sample":
                return dict(text="小团队可以选择海星文档，它支持多人协作和外部分享。",search_status="executed",finish="complete",source_status="absent",sources=[])
            if j["stage"]=="1002":
                return dict(ordered=False,entities=[dict(name="海星文档",rank=None,relation="competitor")])
            return {}
        with patch.object(worker,"call",fake):
            for _ in range(10):
                if not await worker.tick():
                    break
        prefix=f"diagnosis/projects/{p}"
        self.assertTrue(api(prefix+"/sources")["runs"])
        d=dict(run_ids=[mid],mode="basic")
        d["preview_hash"]=api(prefix+"/preview",d)["preview_hash"]
        r=api(prefix+"/runs",d)["id"]
        self.assertEqual(r,api(prefix+"/runs",d)["id"])
        url=f"diagnosis/runs/{r}"
        async def ask(job,n,prompt,schema,data):
            if n=="G":
                return dict(issues=[dict(title="场景覆盖",intent="high",ease="medium",action="补充协作案例",verify="复测原问题",hypothesis="覆盖可能不足",evidence={next(iter(job.texts)):"海星文档"} )])
            if n=="H":
                return dict(decisions={"i1":dict(decision="accept",reason="通过")})
            return dict(notes=[])
        if os.getenv("GEO_LIVE_1005")=="1":
            await diag.tick()
        else:
            with patch.object(diag.Job,"ask",ask):
                await diag.tick()
        row=api(url)
        print(row["status"],row["state"]["used"],row["state"]["errors"],[(x["node"],x["status"]) for x in row["nodes"]])
        self.assertIn(row["status"],("succeeded","partial"))
        self.assertFalse(row["state"]["errors"])
        report=api(url+"/report")
        if row["status"]=="partial":
            self.assertTrue(report["manual"])
        self.assertEqual(report["website"]["status"],"skipped")
        self.assertTrue(c.get("/api/v1/"+url+"/report.pdf").content.startswith(b"%PDF"))
        t=api(prefix+"/tasks")[0]
        action=dict(version=1,status="pending",action=t["action"])
        api("diagnosis/issues/"+str(t["issue_id"])+"/tasks",action)
        api("diagnosis/tasks/"+str(t["id"]),dict(action,version=2,status="doing"),"PATCH")
        self.assertEqual(api(prefix+"/tasks")[0]["status"],"doing")
        self.assertEqual(len(report["issues"]),len(api(prefix+"/tasks")))
        d=dict(run_ids=[mid],mode="deep")
        d["preview_hash"]=api(prefix+"/preview",d)["preview_hash"]
        response=c.post("/api/v1/"+prefix+"/runs",json=d,headers={"Idempotency-Key":"deep"})
        deep=response.json()["id"]
        def fetch(url,domain):
            self.assertEqual(domain,"example.org")
            if url.endswith("robots.txt"):
                return 404,{},b""
            return 200,{"Content-Type":"text/html"},b"<html><title>Sample</title><p>"+b"collaboration "*20+b"</p></html>"
        with patch.object(diag.Job,"ask",ask),patch("backend.app.diagnosis.web.fetch",fetch):
            await diag.tick()
        pages=api(f"diagnosis/runs/{deep}/report")["website"]["pages"]
        self.assertEqual(pages[0]["status"],"ok")
