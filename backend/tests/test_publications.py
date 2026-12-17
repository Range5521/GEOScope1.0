import asyncio
import io
import os
import unittest
import zipfile
from datetime import datetime,timezone,timedelta
from uuid import uuid4
from PIL import Image
from backend.tests import test_variants
from backend.app.content import publications as pub,variants
from backend.app.monitoring import db


@unittest.skipUnless(os.getenv("GEO_TEST_MYSQL")=="1","test DB only")
class Publish(unittest.TestCase):
    def setUp(self):
        test_variants.Variants.setUp(self)
        self.c.post(f"reviews/{self.rid}/decision"+self.q,json=dict(decision="approve")).raise_for_status()
        self.variant=self.c.post(self.path+"adapt"+self.q,headers=self.headers,
            json=dict(targets=["zhihu"],mode="upload")).json()["ids"][0]
        asyncio.run(variants.tick())
        self.payload=dict(variant_id=self.variant,revision=3)
        self.assertEqual(self.post("",self.payload).status_code,409)
        for i in range(2):
            buf=io.BytesIO()
            Image.new("RGB",(600,480),"teal").save(buf,format="PNG")
            self.c.post(f"variants/{self.variant}/images/{i}"+self.q+f"&revision={i+1}",
                files={"file":("test.png",buf.getvalue(),"image/png")},
                headers={"Idempotency-Key":uuid4().hex}).raise_for_status()
            asyncio.run(variants.tick())
        self.c.post(f"variants/{self.variant}/actions"+self.q,json=dict(operation="approve",revision=3),
                    headers=self.headers).raise_for_status()
        self.pool="pools/zhihu"
        self.accounts=[self.c.post(self.pool+"/accounts"+self.q,
            json=dict(name=n,external_id=uuid4().hex)).json()["id"] for n in ["甲号","乙号"]]

    def post(self,path,data,key=None):
        return self.c.post("publications"+path+self.q,json=data,headers={"Idempotency-Key":key or uuid4().hex})

    def detail(self):
        return self.c.get("publications/"+str(self.tid)+self.q).json()

    def start(self):
        self.tid=self.post("",self.payload,"create").json()["id"]
        self.assertEqual(self.post("",self.payload,"create").json()["id"],self.tid)
        self.assertEqual(self.post("",self.payload).status_code,409)
        self.assertEqual(self.c.get(f"publications/{self.tid}"+self.other).status_code,404)
        self.assertTrue(pub.tick())
        self.assertEqual(self.detail()["status"],"awaiting_confirmation")

    def act(self,op,**kw):
        d=self.detail()
        return self.post(f"/{self.tid}/actions",dict(revision=d["revision"],account_id=d["account_id"],action=op,**kw))

    def test_publish(self):
        self.start()
        self.assertEqual(self.c.post(f"http://testserver/api/v1/monitoring/projects/{self.p}/archive").status_code,409)
        self.assertEqual(self.detail()["account_id"],self.accounts[0])
        data=self.c.get(f"publications/{self.tid}/package"+self.q)
        self.assertEqual(zipfile.ZipFile(io.BytesIO(data.content)).namelist(),["title.txt","body.md","01.png","02.png"])
        self.assertEqual(self.act("confirm").status_code,409)
        self.act("confirm",checked=True).raise_for_status()
        self.assertEqual(self.act("cancel").status_code,409)
        self.act("submitted").raise_for_status()
        self.act("unknown",note="断网").raise_for_status()
        self.assertFalse(self.c.get(self.pool+self.q).json()["order"])
        self.act("retry",checked=True,note="确认未发").raise_for_status()
        self.assertEqual(self.detail()["account_id"],self.accounts[0])
        self.act("confirm",checked=True).raise_for_status()
        self.act("submitted").raise_for_status()
        at=datetime.now(timezone.utc).isoformat()
        self.assertEqual(self.act("verify",url="https://example.com/p/123",checked=True,published_at=at).status_code,422)
        work=uuid4().int
        body=dict(revision=self.detail()["revision"],account_id=self.accounts[0],action="verify",
                  checked=True,url=f"https://zhuanlan.zhihu.com/p/{work}?a=b",published_at=at)
        for _ in range(2):
            self.assertEqual(self.post(f"/{self.tid}/actions",body,"receipt").json()["status"],"published")
        self.assertEqual(self.detail()["url"],f"https://zhuanlan.zhihu.com/p/{work}")
        pool=self.c.get(self.pool+self.q).json()
        self.assertEqual(pool["order"],self.accounts[::-1])
        self.assertEqual(pool["members"][0]["used"],1)

    def test_schedule(self):
        self.start()
        self.act("reschedule",due_at=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()).raise_for_status()
        with db.transaction() as s:
            s.execute("UPDATE publish_task SET due_at=UTC_TIMESTAMP(),wake_at=UTC_TIMESTAMP() WHERE id=:i",i=self.tid)
        self.assertTrue(pub.tick())
        self.assertEqual(self.detail()["status"],"awaiting_confirmation")
        self.act("cancel").raise_for_status()
        self.assertEqual(self.post("",self.payload).json()["id"],self.tid)
        self.c.post(f"articles/{self.aid}/versions"+self.q,json=dict(expected_version_id=self.vid,
            title="改稿",body_md="新版"),headers={"Idempotency-Key":"edit"}).raise_for_status()
        self.assertTrue(pub.tick())
        self.assertEqual(self.detail()["status"],"failed")

    def test_expiry(self):
        self.start()
        def expire():
            with db.transaction() as s:
                s.execute("UPDATE publish_task SET wake_at=UTC_TIMESTAMP() WHERE id=:i",i=self.tid)
                s.execute("UPDATE publish_reservation SET lease_until=UTC_TIMESTAMP() WHERE account_id=:a",
                          a=self.accounts[0])
            self.assertTrue(pub.tick())
        expire()
        self.assertEqual(self.detail()["status"],"expired")
        self.assertEqual(self.c.get(self.pool+self.q).json()["order"],self.accounts)
        self.act("reschedule").raise_for_status()
        pub.tick()
        self.act("confirm",checked=True).raise_for_status()
        expire()
        self.assertEqual(self.detail()["status"],"unknown")
        self.assertFalse(self.c.get(self.pool+self.q).json()["order"])
        self.act("not_sent",checked=True,note="平台未收录，确认未发").raise_for_status()
        self.assertEqual(self.c.get(self.pool+self.q).json()["order"],self.accounts)

    @unittest.skipUnless(os.getenv("GEO_TEST_BROWSER")=="1","Edge test")
    def test_browser(self):
        from playwright.sync_api import sync_playwright,expect
        def handle(route):
            req=route.request
            headers={k:v for k,v in req.headers.items() if k in ("content-type","idempotency-key")}
            res=self.c.request(req.method,req.url,headers=headers,content=req.post_data)
            route.fulfill(status=res.status_code,body=res.content,
                          content_type=res.headers.get("content-type","text/plain"))
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel="msedge",headless=True)
            page=browser.new_page()
            page.route("**/*",handle)
            page.on("dialog",lambda d:d.accept())
            page.set_default_timeout(7000)
            page.goto(f"http://localhost/publications?project={self.p}&variant={self.variant}")
            page.get_by_text("加入队列").click()
            expect(page.locator(".detail b").first).to_have_text("已排期")
            self.assertTrue(pub.tick())
            page.get_by_label("刷新任务").click()
            expect(page.locator(".detail b").first).to_have_text("待确认")
            page.get_by_text("发布日历",exact=True).click()
            expect(page.locator(".days button")).to_have_count(42)
            expect(page.locator(".images img")).to_have_count(2)
            for w in (1440,375):
                page.set_viewport_size({"width":w,"height":860})
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            page.get_by_label("我已核对本次账号与图文").check()
            page.get_by_text("确认并准备人工提交").click()
            expect(page.locator(".detail b").first).to_have_text("待人工提交")
            page.get_by_text("已在平台提交",exact=True).first.click()
            expect(page.locator(".detail b").first).to_have_text("等待公开")
            page.get_by_label("公开链接",exact=True).fill("https://zhuanlan.zhihu.com/p/"+str(uuid4().int))
            dt=datetime.now(timezone(timedelta(hours=8)))
            page.get_by_label("实际发布时间").fill(dt.strftime("%Y-%m-%dT%H:%M"))
            page.get_by_label("我已打开公开链接").check()
            page.get_by_text("确认已发布并轮转").click()
            expect(page.locator(".detail b").first).to_have_text("已发布")
            browser.close()
