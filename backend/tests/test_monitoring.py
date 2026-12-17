import os
import unittest
from unittest.mock import patch
from uuid import uuid4
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.monitoring import db,worker,runs,catalog
from backend.app.agents.agent_1002 import validate,Discovery
from backend.app.monitoring.metrics import score
from backend.app.monitoring.metrics import facts


class Metrics(unittest.TestCase):
    def test_primary_product(self):
        target=worker.AnalysisTarget(brand="飞书",aliases=[],domain="feishu.cn")
        self.assertEqual(target.model_dump()["brand"],"飞书")
        result=facts(dict(name="飞书",aliases=[],domain="feishu.cn",role="primary"),"推荐",
                     dict(text="首选飞书文档",finish="complete",sources=[],source_status="absent"),
                     dict(ordered=True,entities=[dict(name="飞书文档",rank=1,relation="primary")]))
        self.assertEqual(result["rank_no"],1)
    def test_metrics(self):
        rows=[dict(mention=m,citation=c,is_ordered=o,rank_no=r) for m,c,o,r in [
            ("yes","yes",1,1),("yes","no",1,3),("no","unknown",1,None),("yes","no",0,None)]]
        self.assertEqual([s["value"] for s in score(rows).values()],[75,33.3,33.3,2])
        self.assertIsNone(score([])["rank"]["value"])

    def test_invented(self):
        ai=Discovery(ordered=True,entities=[dict(name="云",quote="云",paragraph=1,rank=1,relation="competitor")])
        self.assertFalse(validate(ai,"星")["entities"])


@unittest.skipUnless(os.getenv("GEO_TEST_MYSQL")=="1","explicit MySQL test only")
class Batch(unittest.IsolatedAsyncioTestCase):
    async def test_workflow(self):
        assert db.DB!=db.TEST and db.TEST.endswith("_test")
        test_engine=db.engine(db.TEST)
        with patch.object(db,"engine",return_value=test_engine), patch.dict(catalog.KEYS,deepseek="fake"),patch.object(runs,"AGENT_KEY","fake"),patch.dict(catalog.MODELS["deepseek-flash"],available=True):
            await self.workflow()

    async def workflow(self):
        client=TestClient(app)
        def api(path,data=None,method=None,key="new"):
            res=client.request(method or ("POST" if data is not None else "GET"),"/api/v1/monitoring"+path,json=data,headers={"Idempotency-Key":key})
            assert res.is_success,(res.status_code,res.text)
            return res.json()
        p=api("/projects",dict(name="test"+uuid4().hex,brand="青屿",domain="vuejs.org",models=["deepseek-flash"]))["id"]
        base=f"/projects/{p}"
        self.assertEqual(api(base+"/questions/import",dict(lines=["甲","甲","乙"],dry_run=False))["count"],2)
        project=api(base)
        data=dict(revision=project["revision"],question_ids=[q["id"] for q in project["questions"]],model_config_ids=[project["models"][0]["id"]])
        rid=api(base+"/runs",data)["run_id"]
        self.assertEqual(api(base+"/runs",data)["run_id"],rid)
        url=f"/runs/{rid}"
        calls=[]
        async def fake(j):
            calls.append(j["stage"])
            if j["stage"]=="sample":
                return dict(text="青屿 海星",search_status="executed",finish="complete",source_status="absent",sources=[])
            if j["stage"]=="1001" and len(calls)==2:
                raise TimeoutError()
            if j["stage"]=="1002" and j["q"]=="乙":
                return dict(ordered=False,entities=[dict(relation="competitor",name="海星",rank=None)])
            return {}
        with patch.object(worker,"call",fake):
            for _ in range(7):
                await worker.tick()
            self.assertEqual(api(url)["status"],"partial")
            self.assertEqual(api(url+"/report")["brands"][1]["metrics"]["mention"]["n"],2)
            r2=api(url+"/retry",{},key="retry")["run_id"]
            await worker.tick()
            await worker.tick()
            self.assertEqual(len(calls),7)
            self.assertEqual(api(f"/runs/{r2}")["status"],"succeeded")
            self.assertEqual(len(api(base+"/trend")),1)
            data["revision"]=api(base)["revision"]
            r3=api(base+"/runs",data,key="cancel")["run_id"]
            api(f"/runs/{r3}/cancel",{})
            await worker.tick()
            self.assertEqual(api(f"/runs/{r3}")["status"],"cancelled")
            self.assertEqual(len(calls),7)
            # Simulate a crash after dispatch. A stale result must never overwrite a newer lease.
            data["question_ids"]=data["question_ids"][:1]
            r4=api(base+"/runs",data,key="crash")["run_id"]
            job=worker.claim()
            with db.transaction() as s:
                s.execute("UPDATE monitor_item SET lease_until=UTC_TIMESTAMP()-INTERVAL 1 SECOND WHERE id=:i",i=job["i"])
            await worker.tick()
            worker.finish(job,{"text":"stale"},None)
            self.assertEqual(api(f"/runs/{r4}")["uncertain"],1)
            self.assertIsNone(api(f"/items/{job['i']}")["answer"])
            self.assertEqual(len(calls),7)
            brand=api(base+"/brands")[1]
            api(base+"/brands/"+str(brand["id"]),dict(name="海星",domain="example.org",status="excluded"),"PATCH")
            self.assertIsNone(api(url+"/report")["brands"][1]["domain"])
            self.assertEqual(api(base+"/brands")[1]["status"],"excluded")

