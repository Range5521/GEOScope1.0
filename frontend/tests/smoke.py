"""Run from project root with the local server running. --live spends API credits."""
import sys
from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome", headless=True)
    page = browser.new_page(viewport={"width":1440,"height":990},device_scale_factor=0.65)
    page.set_default_timeout(5000)
    page.goto("http://127.0.0.1:8765",wait_until="networkidle")
    page.screenshot(path=".preview.png",full_page=True)
    page.get_by_text("本地已配置").wait_for()
    page.get_by_text("ChatGPT",exact=True).click()
    page.locator("#key").fill("test")
    page.get_by_text("千问",exact=True).click()
    assert page.locator("#key").input_value()==""
    page.get_by_text("重置").click()
    page.set_viewport_size({"width":390,"height":844})
    assert page.evaluate("document.documentElement.scrollWidth")<=390
    page.get_by_text("填入示例").click()
    page.locator("#domain").fill("invalid")
    page.locator(".primary").click()
    page.locator(".error").wait_for()
    page.get_by_text("填入示例").click()
    if "--live" in sys.argv:
        page.locator(".primary").click()
        page.locator(".status").filter(has_text="已完成").wait_for(timeout=190000)
        assert page.locator("article").inner_text()
        print(page.locator(".verdicts").inner_text().encode("unicode_escape"))
    page.get_by_text("重置").click()
    assert not page.locator("#brand").input_value()
    browser.close()
    print("OK")
