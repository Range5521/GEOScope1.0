"""Optional smoke test against the built Vue app. No network beyond MySQL."""
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.monitoring import db


@unittest.skipUnless(os.getenv("GEO_TEST_BROWSER") == "1" and os.getenv("GEO_TEST_MYSQL") == "1",
                     "requires Playwright, Edge, frontend build and migrated test DB")
class Studio(unittest.TestCase):
    def test_editor(self):
        from playwright.sync_api import sync_playwright, expect

        assert db.DB != db.TEST and db.TEST.endswith("_test")
        self.enterContext(patch.object(db, "engine", return_value=db.engine(db.TEST)))
        with db.transaction() as s:
            pid = s.add("project", name="测试选型")
            s.add("brand", project_id=pid, role="primary", name="青屿")
            q = s.add("question", project_id=pid, body="如何选型？", normalized_hash="test")
        client = self.enterContext(TestClient(app, base_url="http://localhost"))

        def local(route):
            request = route.request
            headers = {k: v for k, v in request.headers.items()
                       if k in ("content-type", "idempotency-key")}
            response = client.request(request.method, request.url, headers=headers, content=request.post_data)
            route.fulfill(status=response.status_code, body=response.content,
                          content_type=response.headers.get("content-type", "text/plain"))

        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.route("**/*", local)
            page.on("dialog", lambda dialog: dialog.accept())
            page.goto(f"http://localhost/content?project={pid}")
            page.get_by_label("关联问题").select_option(str(q))
            expect(page.get_by_label("文章标题")).to_have_value("如何选型？")
            body = page.get_by_label("正文")
            save = page.get_by_role("button", name="保存草稿")
            body.fill("第一版")
            save.click()
            expect(page.locator(".entry")).to_have_count(1)
            page.reload()
            expect(body).to_have_value("第一版")
            body.fill("第二版")
            save.click()
            expect(page.get_by_role("status")).to_have_text("已保存为 V2")
            page.get_by_text("版本记录").click()
            page.locator(".versions button").last.click()
            expect(body).to_have_value("第一版")
            page.get_by_text("恢复此版本").click()
            expect(page.get_by_role("status")).to_have_text("已保存为 V3")
            for width in [1366, 375]:
                page.set_viewport_size({"width": width, "height": 800})
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            page.reload()
            expect(body).to_have_value("第一版")
            browser.close()
