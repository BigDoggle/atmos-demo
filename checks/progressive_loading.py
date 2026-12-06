"""控制单个请求的返回次序，验证骨架、真实空态以及在工作台接管前键入的草稿。"""

import argparse
from datetime import datetime, timezone

from playwright.sync_api import expect, sync_playwright


def check(args):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chrome)
        # 两个首屏场景使用指定的历史快照。204 让 EventSource 结束，避免真实任务状态混入。
        def end_events(route):
            route.fulfill(status=204)

        desktop = browser.new_context(reduced_motion="reduce")
        desktop.route("**/api/events?*", end_events)
        page = desktop.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        entry, history = [], []
        origin = desktop.request.get(args.workbench.rstrip("/") + "/api/project").json()["preview"]
        snapshot = {"preview": origin, "artifactOrigin": origin, "cursor": 0, "messages": [],
                    "execution": {"active": None, "queue": [], "version": 0, "previewVersion": 0}}
        page.route("**/assets/workbench-*.js", lambda route: entry.append(route))
        page.route("**/api/project", lambda route: history.append(route))
        page.route("**/api/versions/head", lambda route: route.fulfill(json={"version":0,"previewVersion":0,"artifactOrigin":origin}))
        page.goto(args.workbench, wait_until="commit")
        expect(page.locator(".chat-skeleton")).to_be_visible()
        expect(page.locator(".preview-skeleton")).to_be_visible()
        assert page.locator(".chat-skeleton").evaluate("el => getComputedStyle(el).animationName") == "none"
        expect(page.locator("iframe")).to_have_count(0)
        draft = page.get_by_label("共享留言")
        draft.fill("先写下的草稿")
        entry.pop().continue_()
        expect(page.get_by_role("heading", name="创建点什么吧")).to_be_visible()
        expect(page.locator(".chat-skeleton")).to_be_visible()
        expect(draft).to_have_value("先写下的草稿")
        expect(draft).to_be_focused()
        assert len(history) == 1
        history.pop().fulfill(status=503)
        expect(page.get_by_text("未能读取对话记录")).to_be_visible()
        page.unroute("**/api/project")
        page.route("**/api/project", lambda route: route.fulfill(json=snapshot))
        page.get_by_role("button", name="重新获取对话").click()
        expect(page.locator(".chat-empty")).to_be_visible()
        expect(draft).to_have_value("先写下的草稿")
        expect(page.locator("iframe")).to_have_count(0)
        desktop.close()

        mobile = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True)
        mobile.route("**/api/events?*", end_events)
        page = mobile.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        messages = [{"id": 1, "text": "历史消息", "created_at": datetime.now(timezone.utc).isoformat()}]
        built = {**snapshot["execution"], "version":1, "previewVersion":1}
        page.route("**/api/project", lambda route: route.fulfill(json={**snapshot,"execution":built,"messages":messages}))
        url = origin.rstrip("/") + "/v/1/index.html"
        pending = []
        page.route(url, lambda route: pending.append(route))
        page.goto(args.workbench)
        expect(page.get_by_text("历史消息", exact=True)).to_be_visible()
        expect(page.locator("iframe[src]")).to_have_count(0)
        with page.expect_request(url):
            page.get_by_role("button", name="预览", exact=True).click()
        expect(page.locator(".preview-skeleton")).to_be_visible()
        page.get_by_role("button", name="返回对话").click()
        page.get_by_label("共享留言").fill("预览等待时仍可输入")
        page.get_by_role("button", name="预览", exact=True).click()
        pending.pop().fulfill(content_type="text/html; charset=utf-8", body="""<button onclick="this.textContent='已点击'">打开作品</button>
            <script>parent.postMessage('atoms:preview-ready','*')</script>""")
        frame = page.locator("iframe")
        expect(frame).to_have_attribute("tabindex","0")
        expect(frame).to_be_in_viewport(ratio=0.99)
        frame.element_handle().wait_for_element_state("stable")
        frame.content_frame.get_by_role("button", name="打开作品").click()
        expect(frame.content_frame.get_by_text("已点击")).to_be_visible()
        assert not errors, errors
        browser.close()
        print("PASS 首屏骨架、草稿接管、两种完成次序、失败重试、手机按需预览与减少动态效果")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbench")
    parser.add_argument("--chrome")
    check(parser.parse_args())
