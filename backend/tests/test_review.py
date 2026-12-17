import asyncio
import os
import unittest
from unittest.mock import patch
from uuid import uuid4
from fastapi.testclient import TestClient

from backend.app.agents import agent_1008 as agent
from backend.app.content import reviews
from backend.app.main import app
from backend.app.monitoring import db


def context():
    return dict(title="青屿",body_md="青屿成立于1999年。",matches=[],auto=True,
                round=0,ai=False,blockers=[],notice=[],evidence={"K1":{"text":"青屿成立于1999年"}})


def report():
    return dict(scores=dict(agent.LIMITS),findings=[],summary="依据已核实",
                checks=[dict(quote="青屿成立于1999年",source="K1",verdict="支持")])


class Scoring(unittest.TestCase):
    def test_thresholds(self):
        for score,expected in [(100,"pass"),(90,"pass"),(89,"revise"),(75,"revise"),(74,"replan")]:
            r=report()
            r["scores"]["结构"]=max(0,score-90)
            r["scores"]["事实准确"]-=max(0,90-score)
            self.assertEqual(agent.evaluate(context(),r)["route"],expected)
        ctx=context()
        ctx["round"]=3
        fake=report()
        fake["checks"][0]["source"]="K999"
        self.assertEqual(agent.evaluate(ctx,fake)["route"],"manual")
        ctx["ai"]=True
        self.assertTrue(agent.evaluate(ctx,report())["blocked"])
        self.assertTrue(agent.guarded("测试手机号 13812345678"))

    def test_duplicate(self):
        body="设备日常检查需要逐项比对产品规格、使用情况和交接记录。请仔细核实每一个日期，记录运行状态，并填写相应负责人。"
        match=reviews.compare(body,[dict(id=8,title="旧稿",body_md=body)])
        self.assertEqual(match[0]["ratio"],1)
        self.assertTrue(agent.evaluate(dict(context(),matches=match),report())["blocked"])

    def test_disclosure_and_repair(self):
        ctx=dict(context(),brand="青屿",topic="年份",ai=True,body_md="青屿成立于1999年。\nAI 辅助创作")
        good=report()
        good["checks"].append(dict(quote="AI 辅助创作",source="",verdict="缺证"))
        answers=iter([{},good])
        async def ask(*args):
            return next(answers),12
        state=asyncio.run(agent.build(lambda *a:None,ask).ainvoke({"context":ctx}))
        self.assertEqual(state["report"]["route"],"pass")

    def test_bad_rewrite_preserves_assessment(self):
        async def score(*args):
            r=report()
            r["scores"]["事实准确"]=0
            return r,10
        async def bad(*args):
            return {},1
        ctx=dict(context(),brand="青屿",topic="年份")
        state=asyncio.run(agent.build(lambda *a:None,score,bad).ainvoke({"context":ctx}))
        self.assertEqual(state["report"]["score"],75)
        self.assertEqual(state["report"]["route"],"manual")
        self.assertNotIn("revision",state)


@unittest.skipUnless(os.getenv("GEO_TEST_MYSQL")=="1","test DB only")
class ReviewFlow(unittest.TestCase):
    def setUp(self):
        assert db.TEST!=db.DB and db.TEST.endswith("_test")
        self.enterContext(patch.object(db,"engine",return_value=db.engine(db.TEST)))
        self.c=self.enterContext(TestClient(app,base_url="http://testserver/api/content/"))
        with db.transaction() as s:
            self.pid=s.add("project",name="审核"+uuid4().hex)
            brand=s.add("brand",project_id=self.pid,name="青屿",role="primary")
            other=s.add("project",name="隔离")
            s.add("brand",project_id=other,name="测试",role="primary")
        self.query=f"?project_id={self.pid}"
        self.other=f"?project_id={other}"
        self.h={"Idempotency-Key":"test"}
        a=self.c.post("articles",headers=self.h,json=dict(project_id=self.pid,brand_id=brand,
            title="青屿",body_md=context()["body_md"])).json()
        self.aid=a["article_id"]
        self.vid=a["version_id"]
        self.path=f"versions/{self.vid}/review"
        self.enterContext(patch.object(agent,"AGENT_KEY","test"))

    def test_lifecycle(self):
        async def ask(*args):
            return report(),20

        def inputs(job):
            job["snapshot"]=snap
            return dict(context(),auto=False,topic="成立时间",brand="青屿"),[],{}

        with db.transaction() as s:
            snap=reviews.snapshot(s,reviews.project(s,self.pid))[1]
        self.enterContext(patch.object(reviews,"inputs",inputs))
        self.enterContext(patch.object(agent,"client",return_value=ask))
        submit=lambda: self.c.post(self.path+self.query,json={},headers=self.h)
        rid=submit().json()["id"]
        self.assertEqual(submit().json()["id"],rid)
        self.assertEqual(self.c.get(self.path+"s"+self.other).status_code,404)
        asyncio.run(reviews.tick())
        row=self.c.get(self.path+"s"+self.query).json()["items"][0]
        self.assertEqual(row["status"],"passed",row)
        decision=f"reviews/{rid}/decision"+self.query
        self.assertEqual(self.c.post(decision,json={"decision":"approve"}).status_code,200)
        self.c.post(f"articles/{self.aid}/versions"+self.query,json=dict(title="新版",body_md="变更",
            expected_version_id=self.vid),headers={"Idempotency-Key":"edit"}).raise_for_status()
        self.assertEqual(self.c.get(self.path+"s"+self.query).json()["items"][0]["status"],"outdated")
        self.assertEqual(self.c.post(decision,json={"decision":"approve"}).status_code,409)

    def test_manual(self):
        rid=self.c.post(self.path+self.query,json={},headers=self.h).json()["id"]
        asyncio.run(reviews.tick())
        url=f"reviews/{rid}/decision"+self.query
        self.assertEqual(self.c.post(url,json={"decision":"approve"}).status_code,409)
        self.assertEqual(self.c.post(url,json={"decision":"return","note":"补证"}).status_code,200)

    def test_revision_cap(self):
        with db.transaction() as s:
            snap=reviews.snapshot(s,reviews.project(s,self.pid))[1]

        def inputs(job):
            job["snapshot"]=snap
            return dict(context(),topic="成立时间",brand="青屿",round=job["round_no"],
                        body_md=context()["body_md"]+"续"*job["round_no"]),[],{}

        async def ask(prompt,schema,data):
            if schema==agent.Assessment:
                r=report()
                r["scores"]["事实准确"]=0
                return r,10
            return dict(title="修订",body_md=data["body"]+"续",
                        claims=[dict(quote="青屿",source="K1")]),5

        self.enterContext(patch.object(reviews,"inputs",inputs))
        self.enterContext(patch.object(agent,"client",return_value=ask))
        self.c.post(self.path+self.query,json={"auto_revise":True},headers=self.h).raise_for_status()
        for _ in range(4):
            self.assertTrue(asyncio.run(reviews.tick()))
        a=self.c.get(f"articles/{self.aid}"+self.query).json()
        self.assertEqual(a["version"]["revision"],4)
        self.assertEqual(a["status"],"manual")
