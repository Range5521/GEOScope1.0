import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch, AsyncMock
from urllib.parse import urlsplit,parse_qs
from uuid import uuid4

import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.monitoring import db
from backend.app.content import pools,zhihu


@unittest.skipUnless(os.getenv("GEO_TEST_MYSQL")=="1","independent MySQL")
class Pools(unittest.TestCase):
    def setUp(self):
        assert db.DB!=db.TEST and db.TEST.endswith("_test")
        self.enterContext(patch.object(db,"engine",return_value=db.engine(db.TEST)))
        self.client=self.enterContext(TestClient(app,base_url="http://127.0.0.1:5173/api/content/"))
        self.prefix=uuid4().hex
        def create(s):
            p=s.add("project",name=self.prefix)
            s.add("brand",project_id=p,role="primary",name="青屿")
            return p
        with db.transaction() as s:
            self.p,self.other=create(s),create(s)
        self.code="xiaohongshu"

    def url(self,p=None,action="",code=None):
        return "pools/"+(code or self.code)+action+"?project_id="+str(p or self.p)

    def add(self,name,quota=3):
        r=self.client.post(self.url(action="/accounts"),json=dict(name=name,external_id=self.prefix+name,quota=quota))
        r.raise_for_status()
        return r.json()["id"]

    def read(self,p=None):
        return self.client.get(self.url(p)).json()

    def change(self,action,aid,p=None,**kw):
        return self.client.post(self.url(p,"/bindings"),json=dict(action=action,account_id=aid,
            revision=self.read(p)["revision"],**kw))

    def reserve(self,k,p=None):
        with db.transaction() as s:
            return pools.reserve(s,p or self.p,self.code,k)

    def settle(self,k,status):
        with db.transaction() as s:
            pools.settle(s,self.p,self.code,k,status,self.prefix+k if status=="success" else None)

    def test_receipt_and_rotation(self):
        a,b,c=[self.add(n) for n in "abc"]
        self.assertEqual(self.read()["order"],[a,b,c])
        self.assertEqual(self.reserve("first"),a)
        self.assertEqual(self.reserve("first"),a)
        self.settle("first","submitted")
        self.settle("first","unknown")
        self.assertFalse(self.read()["order"])
        self.assertIsNone(self.read()["last_id"])
        with self.assertRaises(HTTPException):
            self.reserve("second")
        for _ in range(2):
            self.settle("first","success")
        self.assertEqual(self.read()["order"],[b,c,a])
        self.assertEqual(self.read()["members"][0]["used"],1)
        self.reserve("second")
        self.settle("second","cancelled")
        self.assertEqual(self.read()["order"],[b,c,a])
        self.change("toggle",b).raise_for_status()
        self.assertEqual(self.read()["order"],[c,a])
        self.change("detach",a).raise_for_status()
        self.assertEqual(self.read()["order"],[c])

    def test_shared(self):
        a=self.add("a",1)
        self.change("bind",a,self.other).raise_for_status()
        self.reserve("first")
        self.assertFalse(self.read(self.other)["order"])
        self.settle("first","submitted")
        self.settle("first","success")
        self.assertFalse(self.read(self.other)["order"])
        with db.transaction() as s:
            s.execute("UPDATE publish_reservation SET published_at=UTC_TIMESTAMP()-INTERVAL 1 DAY WHERE account_id=:a",a=a)
        self.assertEqual(self.read(self.other)["order"],[a])
        self.assertEqual(self.client.post(self.url(action="/bindings",code="zhihu"),
            json=dict(action="bind",account_id=a,revision=0)).status_code,404)

    def test_concurrent(self):
        a=self.add("a")
        self.change("bind",a,self.other).raise_for_status()
        def run(p):
            try:
                return self.reserve("different",p)
            except HTTPException:
                return None
        with ThreadPoolExecutor(2) as workers:
            self.assertCountEqual(list(workers.map(run,[self.p,self.other])),[a,None])

    def test_oauth(self):
        self.enterContext(patch.multiple(zhihu,APP_ID="example",APP_KEY="dummy",
             PROFILE="https://openapi.zhihu.com/example",REDIRECT="http://127.0.0.1:5173/accounts"))
        r=self.client.post("zhihu/start?project_id="+str(self.p),headers={"origin":"http://127.0.0.1:5173"})
        state=parse_qs(urlsplit(r.json()["url"]).query)["state"][0]
        def response(body):
            return httpx.Response(200,json=body,request=httpx.Request("GET","https://openapi.zhihu.com"))
        body=dict(state=state,authorization_code="test")
        self.assertEqual(self.client.post("zhihu/finish",json=dict(body,state="a"*40)).status_code,403)
        with patch.object(zhihu.httpx,"AsyncClient") as mock:
            client=mock.return_value.__aenter__.return_value
            client.post=AsyncMock(return_value=response(dict(expires_in=3600,access_token="secret")))
            client.get=AsyncMock(return_value=response(dict(id=self.prefix,name="验证账号")))
            self.client.post("zhihu/finish",json=body).raise_for_status()
            self.assertEqual(self.client.post("zhihu/finish",json=body).status_code,403)
        self.code="zhihu"
        a=self.read()["members"][0]
        self.assertEqual(a["auth_mode"],"oauth")
        self.assertNotIn("secret",str(a))
        with db.transaction() as s:
            s.execute("UPDATE publish_account SET expires_at=UTC_TIMESTAMP()-INTERVAL 1 HOUR WHERE id=:i",i=a["id"])
        self.assertFalse(self.read()["order"])

    @unittest.skipUnless(os.getenv("GEO_TEST_BROWSER")=="1","requires Edge")
    def test_browser(self):
        from playwright.sync_api import sync_playwright,expect

        def handle(route):
            req=route.request
            headers={k:v for k,v in req.headers.items() if k in ("content-type","idempotency-key")}
            response=self.client.request(req.method,req.url,headers=headers,content=req.post_data)
            route.fulfill(status=response.status_code,body=response.content,
                          content_type=response.headers.get("content-type","text/plain"))

        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel="msedge",headless=True)
            page=browser.new_page()
            page.route("**/*",handle)
            page.on("dialog",lambda d:d.accept())
            page.set_default_timeout(6000)
            page.goto(f"http://127.0.0.1:5173/accounts?project={self.p}")
            for n,label in enumerate(["甲号","乙号"],1):
                page.get_by_role("button",name="添加账号",exact=True).click()
                page.get_by_label("账号昵称").fill(label)
                page.get_by_label("公开账号 ID").fill(self.prefix+str(n))
                page.get_by_text("确认绑定").click()
                expect(page.locator(".member")).to_have_count(n)
            page.get_by_label("下移").first.click()
            expect(page.locator(".member").first).to_contain_text("乙号")
            page.get_by_text("暂停",exact=True).first.click()
            expect(page.locator(".rotation b")).to_have_text(["甲号"])
            page.reload()
            expect(page.locator(".rotation b")).to_have_text(["甲号"])
            for w in [1440,375]:
                page.set_viewport_size({"width":w,"height":880})
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            page.get_by_text("解绑",exact=True).first.click()
            expect(page.locator(".member")).to_have_count(1)
            page.locator(".tabs button").last.click()
            expect(page.locator(".empty")).to_contain_text("尚未绑定知乎账号")
            browser.close()
