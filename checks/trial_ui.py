"""验证两个独立浏览器会话的固定版本试玩。公网仅对指定版本及未占用的前缀执行发布和停用。"""
import argparse
import re
import time
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


def choose(scope, label, option):
    scope.get_by_role("combobox", name=label, exact=True).click()
    scope.get_by_role("listbox", name=label).get_by_role("option", name=option, exact=isinstance(option,str)).click()


def run(args):
    origin = args.origin.rstrip("/")
    local = urlsplit(origin).hostname == "localhost"
    if not local and not (args.version and args.prefix):
        raise ValueError("公网联调必须明确指定版本和测试前缀")
    prefix = args.prefix or "check-" + uuid4().hex[:10]
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chrome)
        desktop = browser.new_context(viewport={"width": 1366, "height": 850})
        mobile = browser.new_context(**p.devices["Pixel 7"])
        request = desktop.request
        project = request.get(origin + "/api/project").json()
        versions = request.get(origin + "/api/versions").json()
        version = args.version or next(row["id"] for row in versions if row["status"] == "built")
        assert not any(row["prefix"] == prefix for row in request.get(origin + "/api/shares").json()["links"])
        pages = [desktop.new_page(), mobile.new_page()]
        for page in pages:
            page.goto(origin, wait_until="domcontentloaded")
            expect(page.locator(".feed")).to_have_attribute("data-sync", "已同步", timeout=30000)
            if page == pages[1]:
                page.get_by_role("button", name="预览", exact=True).click()
            page.get_by_role("button", name="概览", exact=True).click()
        desk, phone = pages
        existing = request.get(origin + "/api/shares").json()["links"]
        desk.get_by_role("button", name="更新" if existing else "发布", exact=True).click()
        if existing:
            desk.get_by_role("button", name=f"管理 {len(existing)} 个域名").click()
            desk.get_by_role("button", name="添加域名").click()
        choose(desk,"作品版本",re.compile(rf"^V{version} · "))
        desk.get_by_label("子域名前缀").fill(prefix)
        desk.get_by_role("button", name="确认发布").click()
        expect(desk.get_by_role("dialog").locator(f'[data-trial="{prefix}"]')).to_be_visible()
        desk.get_by_role("dialog").get_by_role("button",name="关闭").click()
        rows = [page.locator(f'.release-overview [data-trial="{prefix}"]') for page in pages]
        expect(rows[1]).to_contain_text("在线", timeout=15000)
        url = rows[0].get_by_role("link").get_attribute("href")
        print(f"已发布 V{version} {url}", flush=True)
        args.evidence.mkdir(parents=True, exist_ok=True)
        for page, name in zip(pages, ("desktop", "mobile")):
            page.screenshot(path=args.evidence / f"{name}-publish.png")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

        def asset(tab, path):
            response = tab.goto(url + path, timeout=90000)
            assert response.status == 200 and response.headers["cache-control"] == "no-store"
            return response.body()

        visitors = [desktop.new_page(), mobile.new_page()]
        for tab in visitors:
            asset(tab, "/")
            expect(tab.locator("#root button").first).to_be_visible()
            tab.locator("#root button").first.click()
        visitors[0].evaluate("localStorage.setItem('trial-ui-probe','desktop')")
        assert visitors[1].evaluate("localStorage.getItem('trial-ui-probe')") is None
        for tab, name in zip(visitors, ("desktop", "mobile")):
            tab.screenshot(path=args.evidence / f"{name}-work.png")
        probe = desktop.new_page()
        api_versions = origin + "/api/versions"
        if local:
            # 在本地实际生成不同的构建产物；公网只使用传入的版本。
            head = request.get(api_versions + "/head").json()
            original = request.get(api_versions + "/" + str(head["version"])).json()["files"]["src/App.tsx"]
            addition = f'\ndocument.documentElement.dataset.trialBuild="{prefix}";\n'
            saved = request.post(api_versions, data={"operation_id":str(uuid4()), "base":head["version"],
                                 "epoch":head["epoch"], "changes":{"src/App.tsx":original + addition}})
            assert saved.ok, saved.text()
            other = saved.json()["id"]
        try:
            if local:
                deadline = time.monotonic() + 45
                while request.get(api_versions + "/" + str(other)).json()["status"] != "built":
                    assert time.monotonic() < deadline, "新版本未构建成功"
                    time.sleep(.3)
                newer = request.get(project["preview"] + f"/v/{other}/app.js")
                assert newer.ok and newer.body() != asset(probe, "/app.js")
            for path in ("app.js", "app.css"):
                built = request.get(project["preview"] + f"/v/{version}/{path}")
                assert built.ok and asset(probe, "/" + path) == built.body()
            # 空的 404 页面会被桌面 Chrome 替换成自己的网络错误页，直接核对响应状态。
            for path in ("/api/project", f"/v/{version}/index.html"):
                target = project["preview"] if local else url
                assert request.get(target + path, headers={"Host":urlsplit(url).netloc}).status == 404
        finally:
            if local:
                current = request.get(api_versions + "/head").json()
                assert current["version"] == other, "有其他编辑，保留当前版本"
                restored = request.post(api_versions + f"/{head['version']}/restore", data={
                    "current":other, "epoch":current["epoch"], "operation_id":str(uuid4())})
                assert restored.ok, restored.text()
        if local:
            # 显式更新才替换线上产物。改名前后都用真正的访客地址访问。
            desk.get_by_role("button", name="更新", exact=True).click()
            publish = desk.get_by_role("dialog")
            if existing:
                choose(publish,"选择发布地址",prefix)
            choose(publish,"作品版本",re.compile(rf"^V{other} · "))
            publish.get_by_role("button",name="更新发布").click()
            expect(publish).to_contain_text(f"已发布 V{other}")
            publish.get_by_role("button", name="关闭").click()
            assert asset(probe, "/app.js") == newer.body()
            original_url = url
            rows[0].get_by_role("button",name="编辑域名").click()
            settings = desk.get_by_role("dialog")
            prefix += "-new"
            settings.get_by_label("子域名前缀").fill(prefix)
            settings.get_by_role("button",name="保存更改").click()
            expect(settings).to_contain_text("发布设置已保存")
            settings.get_by_role("button",name="关闭").click()
            rows = [page.locator(f'.release-overview [data-trial="{prefix}"]') for page in pages]
            expect(rows[1]).to_contain_text("在线",timeout=15000)
            url = rows[0].get_by_role("link").get_attribute("href")
            assert probe.goto(original_url).ok and probe.url.rstrip("/") == url
            if not existing:
                choose(phone,"应用状态","离线")
                expect(rows[0]).to_contain_text("离线",timeout=15000)
                assert probe.goto(original_url).status == 410
                choose(desk,"应用状态","在线")
                expect(rows[1]).to_contain_text("在线",timeout=15000)
            for tab in visitors:
                assert tab.goto(url).ok
        rows[1].get_by_role("button", name="编辑域名").click()
        dialog = phone.get_by_role("dialog")
        dialog.locator(".release-setting").filter(has_text=prefix+".").get_by_role("button",name="停用此域名").click()
        expect(rows[0]).to_contain_text("离线", timeout=15000)
        for tab in visitors:
            assert tab.reload().status == 410
            expect(tab.get_by_role("heading", name="试玩已停用")).to_be_visible()
        for path in ("/app.js", "/app.css"):
            assert probe.goto(url + path).status == 410
        assert request.get(project["preview"] + f"/v/{version}/index.html").ok
        duplicate = request.post(origin + "/api/shares", data={"prefix":prefix, "version":max(row["id"] for row in versions)+100})
        assert duplicate.status == 409
        print("PASS 双端发布与停用同步、独立访客、固定产物逐字节一致、入口与资源撤销、历史预览保留", flush=True)
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--version", type=int)
    parser.add_argument("--prefix")
    parser.add_argument("--chrome")
    parser.add_argument("--evidence", type=Path, default=Path("artifacts/trial"))
    run(parser.parse_args())
