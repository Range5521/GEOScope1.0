import os
import asyncio
from backend.app.content import worker
from backend.app.agents import agent_1007
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.monitoring import db


@unittest.skipUnless(os.getenv("GEO_TEST_MYSQL") == "1", "explicit MySQL test only")
class Content(unittest.TestCase):
    def setUp(self):
        assert db.TEST != db.DB and db.TEST.endswith("_test")
        self.enterContext(patch.object(db, "engine", return_value=db.engine(db.TEST)))
        self.client = self.enterContext(TestClient(app, base_url="http://testserver/api/content/"))
        with db.transaction() as s:
            self.p = s.add("project", name="内容测试"+uuid4().hex)
            self.b = s.add("brand", project_id=self.p, role="primary", name="青屿")
            self.q = s.add("question", project_id=self.p, body="如何选型？", normalized_hash=uuid4().hex)
            self.other = s.add("project", name="隔离测试")
            s.add("brand", project_id=self.other, role="primary", name="山海")
        self.data = dict(project_id=self.p, brand_id=self.b, question_id=self.q,
                         title="青屿", body_md="  # 初稿\n\n保留空白  ")
        self.result = self.post("articles", self.data, "first").json()
        self.path = "articles/"+str(self.result["article_id"])
        self.url = self.path+"/versions?project_id="+str(self.p)
        self.vid = self.result["version_id"]

    def post(self, url, data, key):
        return self.client.post(url, json=data, headers={"Idempotency-Key": key})

    def test_versions(self):
        self.assertEqual(self.post("articles", self.data, "first").json(), self.result)
        self.assertEqual(self.post("articles", dict(self.data, title="改"), "first").status_code, 409)
        self.assertEqual(self.post("articles", dict(self.data, body_md=" "), "bad").status_code, 422)
        self.assertEqual(self.client.get(f"articles?project_id={self.p}&q=青").json()["total"], 1)
        self.assertEqual(self.client.get(f"topics?project_id={self.p}").json()[0]["id"], self.q)
        edit = dict(expected_version_id=self.vid, title="新版", body_md="正文")
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(lambda k: self.post(self.url, edit, k), ["a", "b"]))
        self.assertEqual(sorted(r.status_code for r in responses), [201, 409])
        vid = next(r.json()["version_id"] for r in responses if r.is_success)
        restore = dict(expected_version_id=vid, restore_version_id=self.vid)
        self.assertEqual(self.post(self.url, restore, "restore").status_code, 201)
        row = self.client.get(self.path+f"?project_id={self.p}").json()
        self.assertEqual(row["version"]["body_md"], self.data["body_md"])
        self.assertEqual([x["revision"] for x in row["history"]], [3, 2, 1])
        self.assertEqual(row["history"][0]["restored_revision"], 1)

    def test_scope(self):
        for path in (self.path, "tasks/"+str(self.result["task_id"])):
            self.assertEqual(self.client.get(path+f"?project_id={self.other}").status_code, 404)
        invalid = dict(expected_version_id=self.vid, restore_version_id=self.vid)
        self.assertEqual(self.post(self.path+f"/versions?project_id={self.other}", invalid, "x").status_code, 404)
        another = self.post("articles", self.data, "second").json()
        invalid["restore_version_id"] = another["version_id"]
        self.assertEqual(self.post(self.url, invalid, "bad").status_code, 404)
        self.assertEqual(self.post("articles", dict(self.data, brand_id=0), "x").status_code, 422)
        with db.transaction() as s:
            s.execute("UPDATE monitor_project SET owner_id=2 WHERE id=:p", p=self.p)
        self.assertEqual(self.client.get(self.path+f"?project_id={self.p}").status_code, 404)

    def test_generation(self):
        def get(path):
            r = self.client.get(path+f"?project_id={self.p}")
            self.assertEqual(r.status_code, 200, r.text)
            return r.json()

        source = dict(project_id=self.p, origin="manual", title="同行案例", excerpt="如何选择工具")
        rid = self.post("references",source,"ref").json()["id"]
        self.assertEqual(get(f"references/{rid}")["excerpt"],source["excerpt"])
        items = [dict(mode="knowledge",topic="暂停测试"),
                 dict(mode="reference",topic="选型",reference_id=rid,rights_confirmed=True),
                 dict(mode="manual",topic="润色",article_id=self.result["article_id"],version_id=self.vid)]
        data = dict(project_id=self.p,brand_id=self.b,items=items)
        result = self.post("batches",data,"one").json()
        self.assertEqual(result,self.post("batches",data,"one").json())
        ids = result["task_ids"]
        self.assertEqual(len(get("batches/"+str(result["batch_id"]))),3)
        async def ask(prompt, schema, state):
            if schema==agent_1007.Angles:
                return dict(questions=["如何选型"]),3
            if schema==agent_1007.Plan:
                return dict(outline=["选择工具"],gaps=[]),5
            return dict(title="选择",body_md="青屿工具",claims=[dict(quote="青屿",source="K1")]),7

        self.enterContext(patch.object(agent_1007,"client",return_value=ask))
        self.enterContext(patch.object(agent_1007,"AGENT_KEY","test"))
        self.enterContext(patch.object(worker,"facts",side_effect=lambda s,j,b:
            {} if j["task_id"]==ids[0] and j["attempt"]==1 else {"K1":{"text":"青屿"}}))
        for _ in ids:
            self.assertTrue(asyncio.run(worker.tick()))
        rows = get("batches/"+str(result["batch_id"]))
        self.assertEqual([r["status"] for r in rows],["completed","completed","paused"],rows)
        self.assertEqual(get(self.path)["current_version_id"],self.vid)
        self.assertIn("K1",get("articles/"+str(rows[0]["article_id"]))["generation"]["evidence"])
        url = f"tasks/{ids[0]}/resume?project_id={self.p}"
        self.assertEqual(self.post(url,dict(attempt=1),"retry").status_code,200)
        self.assertEqual(self.post(url,dict(attempt=1),"retry").status_code,409)
        asyncio.run(worker.tick())
        self.assertEqual(get(f"tasks/{ids[0]}")["status"],"completed")
