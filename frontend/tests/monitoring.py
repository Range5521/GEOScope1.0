"""Pass --live to create a local demo with two paid samples. Otherwise inspect an existing project by ID."""
import sys
from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    browser=pw.chromium.launch(channel="chrome",headless=True)
    page=browser.new_page(viewport={"width":1440,"height":990},device_scale_factor=0.7)
    page.set_default_timeout(9000)
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    url="http://127.0.0.1:5173/monitoring"
    def click(label):
        page.get_by_role("button",name=label,exact=True).first.click()
    if "--live" in sys.argv:
        page.goto(url,wait_until="networkidle")
        click("新建项目")
        for selector,val in [("例如：飞书品牌监测","协作办公 · 飞书示例"),("飞书","飞书"),("在线协作工具","在线协作工具"),("feishu.cn","feishu.cn")]:
            page.get_by_placeholder(selector,exact=True).fill(val)
        click("创建项目")
        click("导入问题")
        page.locator(".sheet textarea").fill("请联网搜索国内适合 20 人团队使用的在线协作文档工具，按推荐优先级列出前三名并引用来源，200 字内。\n请联网查找飞书官网的云文档功能，和其他同类产品简短比较，附来源，200 字内。")
        click("预览并去重")
        click("确认导入")
        click("新建检测")
        click("预览调用量")
        click("确认并开始检测")
        page.locator(".live").wait_for()
        url=page.url
        print(url,flush=True)
        page.close()
        page=browser.new_page(viewport={"width":1440,"height":990},device_scale_factor=0.7)
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.goto(url,wait_until="networkidle")
        page.locator(".live").wait_for(state="hidden",timeout=500000)
    else:
        page.goto(url+"/"+sys.argv[1],wait_until="networkidle")
    print(page.url,flush=True)
    page.locator(".numbers").wait_for()
    page.screenshot(path=".preview-monitor.png",full_page=True)
    page.locator(".numbers button").first.click()
    click("查看证据")
    page.locator(".proof").wait_for()
    page.keyboard.press("Escape")
    click("竞品库")
    page.set_viewport_size({"width":390,"height":844})
    assert page.evaluate("document.documentElement.scrollWidth")<=390
    click("监测概览")
    page.locator(".numbers").wait_for()
    assert page.evaluate("document.documentElement.scrollWidth")<=390
    # Exercise the chart with a browser-only fixture. Never insert synthetic runs in MySQL.
    def trend(route):
        res=route.fetch()
        points=res.json()
        if len(points)==1:
            points.insert(0,dict(points[0],id=0))
        route.fulfill(response=res,json=points)
    page.route("**/trend?*",trend)
    page.reload(wait_until="networkidle")
    page.locator(".panes canvas").wait_for()
    with page.expect_response(lambda r: "/report?" in r.url and "natural=true" in r.url) as response:
        page.locator(".tools input[type=checkbox]").check()
    assert response.value.ok
    assert page.evaluate("document.documentElement.scrollWidth")<=390
    assert not errors,errors
    print("OK")
    browser.close()
