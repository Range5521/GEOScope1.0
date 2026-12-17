import asyncio
import io
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch,AsyncMock
from uuid import uuid4

from PIL import Image
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.monitoring import db
from backend.app.content import variants as api, artwork, reviews
from backend.app.agents import agent_1008,agent_1009


async def ask(prompt,schema,data):
    if schema==agent_1009.Copy:
        return dict(title="青屿成立时间",body_md="青屿成立于1999年。"),20
    if schema==agent_1009.Plan:
        return dict(cards=[dict(caption=t,prompt="简约日历静物") for t in ("青屿","成立于1999年")]),10
    return dict(scores=agent_1008.LIMITS,summary="已核实",findings=[],
                checks=[dict(quote="青屿成立于1999年",source="K1",verdict="支持")]),20


class Protocol(unittest.IsolatedAsyncioTestCase):
    async def test_wan(self):
        class Reply:
            is_success=True
            def __init__(self,output):
                self.output=output
            def json(self):
                return {"output":self.output}
            def raise_for_status(self):
                pass
        class Stream(Reply):
            async def __aenter__(self):
                return self
            async def __aexit__(self,*args):
                pass
            async def aiter_bytes(self):
                out=io.BytesIO()
                Image.new("RGB",(300,300),"teal").save(out,format="PNG")
                yield out.getvalue()
        with TemporaryDirectory() as tmp,patch.object(artwork,"STORE",Path(tmp)),patch.dict(os.environ,WAN_API_KEY="dummy"),patch.object(artwork.httpx,"AsyncClient") as client,patch.object(asyncio,"sleep",new=AsyncMock()):
            http=client.return_value.__aenter__.return_value
            http.post=AsyncMock(return_value=Reply({"task_id":"mock-id"}))
            http.get=AsyncMock(return_value=Reply({"task_status":"SUCCEEDED","results":[{"url":"https://oss.aliyuncs.com/mock"}]}))
            from unittest.mock import Mock
            http.stream=Mock(return_value=Stream({}))
            ids=[]
            key=await artwork.generate("静物","zhihu",ids.append)
            self.assertEqual(ids,["mock-id"])
            self.assertEqual(artwork.decode(artwork.read(key)).size,(300,300))
            await artwork.generate("静物","zhihu",ids.append,"mock-id")
            self.assertEqual(http.post.await_count,1)


@unittest.skipUnless(os.getenv("GEO_TEST_MYSQL")=="1","independent test database")
class Variants(unittest.TestCase):
    def setUp(self):
        assert db.TEST!=db.DB and db.TEST.endswith("_test")
        self.enterContext(patch.object(db,"engine",return_value=db.engine(db.TEST)))
        self.enterContext(patch.object(artwork,"STORE",Path(self.enterContext(TemporaryDirectory()))))
        self.c=self.enterContext(TestClient(app,base_url="http://testserver/api/content/"))
        with db.transaction() as s:
            self.p=s.add("project",name="图文"+uuid4().hex)
            b=s.add("brand",project_id=self.p,name="青屿",role="primary")
            other=s.add("project",name="隔离")
            s.add("brand",project_id=other,name="其他",role="primary")
            self.other=f"?project_id={other}"
            snap=reviews.snapshot(s,reviews.project(s,self.p))[1]
        self.q=f"?project_id={self.p}"
        self.headers={"Idempotency-Key":"first"}
        a=self.c.post("articles",headers=self.headers,json=dict(project_id=self.p,brand_id=b,
            title="青屿",body_md="青屿成立于1999年。")).json()
        self.vid=a["version_id"]
        self.aid=a["article_id"]
        self.path=f"versions/{self.vid}/"
        ev={"K1":{"title":"公司资料","text":"青屿成立于1999年"}}
        with db.transaction() as s:
            self.rid=s.execute("""INSERT INTO content_review(version_id,request_key,auto_revise,semantic,
               status,node,snapshot_hash,report) VALUES (:v,'test',0,0,'passed','结束',:h,:r)""",
               v=self.vid,h=snap,r=db.encode(dict(evidence=ev))).lastrowid
        self.enterContext(patch.object(reviews,"inputs",side_effect=lambda j:(dict(brand="青屿",topic="成立年份",
             evidence=ev,auto=False,round=0,notice=[],blockers=[]),[],{})))
        for module in (agent_1008,agent_1009):
            self.enterContext(patch.object(module,"client",return_value=ask))
            self.enterContext(patch.object(module,"AGENT_KEY","dummy"))
        self.generate=self.enterContext(patch.object(artwork,"generate",new=AsyncMock()))

    def test_workflow(self):
        def adapt():
            return self.c.post(self.path+"adapt"+self.q,headers=self.headers,
                               json=dict(targets=["xiaohongshu","zhihu"],mode="demo"))
        def rows():
            return self.c.get(self.path+"variants"+self.q).json()["items"]
        self.assertEqual(adapt().status_code,409)
        self.c.post(f"reviews/{self.rid}/decision"+self.q,json=dict(decision="approve")).raise_for_status()
        ids=adapt().json()["ids"]
        self.assertEqual(adapt().json()["ids"],ids)
        for _ in ids:
            asyncio.run(api.tick())
        current=rows()
        self.assertEqual([r["status"] for r in current],["passed","passed"],current)
        x=current[0]
        url=f"variants/{x['id']}/"
        cards=x["payload"]["cards"]
        asset=url+"assets/"+cards[0]["output"]
        self.assertEqual(self.c.get(asset+self.other).status_code,404)
        self.assertEqual(Image.open(io.BytesIO(self.c.get(asset+self.q).content)).size,artwork.SIZES[x["platform"]])
        def post(**data):
            return self.c.post(url+"actions"+self.q,json=data,headers={"Idempotency-Key":uuid4().hex})
        self.assertEqual(post(operation="approve",revision=1).status_code,409)
        edit=[dict(caption=c["caption"],prompt=c["prompt"]) for c in cards]
        edit[0]["caption"]="新封面"
        post(operation="edit",revision=1,copy_text=dict(title="青屿",body_md=x["payload"]["body_md"]),cards=edit).raise_for_status()
        asyncio.run(api.tick())
        updated=rows()[0]
        self.assertEqual(updated["revision"],2)
        self.assertEqual(updated["payload"]["cards"][0]["source"],cards[0]["source"])
        self.assertNotEqual(updated["payload"]["cards"][0]["output"],cards[0]["output"])
        self.assertEqual(updated["payload"]["cards"][1],cards[1])
        self.assertEqual(post(operation="review",revision=1).status_code,409)
        for slot in (0,1):
            image=io.BytesIO()
            Image.new("RGB",(640,480),"teal").save(image,format="PNG")
            self.c.post(url+f"images/{slot}"+self.q+f"&revision={slot+2}",
                files={"file":("test.png",image.getvalue(),"image/png")},
                headers={"Idempotency-Key":uuid4().hex}).raise_for_status()
            asyncio.run(api.tick())
        self.assertEqual(post(operation="approve",revision=4).status_code,202)
        self.assertEqual(rows()[0]["status"],"approved")
        self.generate.assert_not_called()
        self.c.post(f"articles/{self.aid}/versions"+self.q,json=dict(expected_version_id=self.vid,
            title="新稿",body_md="正文"),headers={"Idempotency-Key":"edit"}).raise_for_status()
        self.assertTrue(rows()[0]["stale"])
        self.assertEqual(post(operation="review",revision=2).status_code,409)
