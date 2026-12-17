import os
import unittest
from unittest.mock import patch
from uuid import uuid4
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app import keywords as kw
from backend.app.monitoring import db, catalog
from backend.app.agents.agent_1004 import build_graph, initial, Candidate

context = dict(category="协作", brands=[dict(name="青屿",aliases=[])], mode="natural", count=2, existing=[])
item = dict(keyword="协作文档", question="如何安全共享团队文档？", reason="共享场景", intent="usage")


async def mock(prompt, schema, data):
    if schema is Candidate:
        if data["feedback"]:
            assert data["slots"] == ["q2"]
            return {"q2":dict(item,keyword="权限管理",question="如何设置访客权限？")},1
        return {"q1":item,"q2":dict(item,question="青屿如何分享文档？")},1
    return {k:dict(score=90,action="通过") for k in data["pending"]},1


class Workflow(unittest.IsolatedAsyncioTestCase):
    async def test_partial(self):
        s = await build_graph(mock).ainvoke(initial(context))
        self.assertEqual((s["round"],len(s["accepted"]),s["tokens"]),(2,2,4))

    async def test_invalid(self):
        async def bad(*args):
            return {},1
        s = await build_graph(bad).ainvoke(initial(context))
        self.assertEqual((s["round"],len(s["review"])),(2,2))

    async def test_missing_review(self):
        async def bad(prompt,schema,data):
            return ({"q1":item},1) if schema is Candidate else ({},1)
        s = await build_graph(bad).ainvoke(initial(context))
        self.assertTrue(s["error"])
        self.assertFalse(s["accepted"])

    async def test_limit(self):
        async def revise(prompt,schema,data):
            if schema is Candidate:
                return {"q1":dict(item,question=item["question"]+uuid4().hex)},1
            return {"q1":dict(score=65,action="更换场景")},1
        s = await build_graph(revise).ainvoke(initial(dict(context,count=1)))
        self.assertEqual(s["round"],3)
        self.assertIn("q1",s["review"])

    @unittest.skipUnless(os.getenv("GEO_TEST_MYSQL")=="1","explicit MySQL test only")
    async def test_transfer(self):
        assert db.DB!=db.TEST and db.TEST.endswith("_test")
        with patch.object(db,"engine",return_value=db.engine(db.TEST)), patch.object(kw,"KEY","fake"), patch.object(kw.agent,"client",return_value=mock), patch.dict(catalog.MODELS["deepseek-flash"],available=True):
            c=TestClient(app)
            project=c.post("/api/v1/monitoring/projects",json=dict(name=uuid4().hex,brand="青屿",domain="vuejs.org",models=["deepseek-flash"])).json()
            path=f"/api/v1/keywords/projects/{project['id']}/runs"
            def submit():
                return c.post(path,json=dict(category="协作",count=2),headers={"Idempotency-Key":"test"}).json()["id"]
            r=submit()
            self.assertEqual(r,submit())
            url=path+"/"+str(r)
            await kw.tick()
            run=c.get(url).json()
            self.assertEqual(run["status"],"completed",run)
            self.assertEqual(c.patch(url+"/items/q1",json=dict(keyword="团队协作",question="团队如何共享文档？",version=run["version"])).status_code,200)
            data=dict(ids=["q1","q2"],version=run["version"]+1)
            self.assertEqual(c.post(url+"/import",json=data).json()["count"],2)
            data["dry_run"]=False
            self.assertEqual(c.post(url+"/import",json=data).json()["count"],2)
            self.assertEqual(c.post(url+"/import",json=data).status_code,409)
