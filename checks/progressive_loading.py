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
        entry, history, preview_entry = [], [], []
        page.route("**/assets/workbench-*.js", lambda route: entry.append(route))
        page.route("**/api/project", lambda route: history.append(route))
        page.route("**/assets/preview-*.js", lambda route: preview_entry.append(route))
        with page.expect_request(lambda r: "/assets/preview-" in r.url and r.url.endswith(".js")):
            page.goto(args.workbench, wait_until="commit")
        expect(page.locator(".chat-skeleton")).to_be_visible()
        expect(page.locator(".preview-skeleton")).to_be_visible()
        assert page.locator(".chat-skeleton").evaluate("el => getComputedStyle(el).animationName") == "none"
        expect(page.locator(".chat-empty")).to_have_count(0)
        # 聊天和工作台脚本仍在等待时，桌面预览已能独立响应点击。
        preview_entry.pop().continue_()
        frame = page.frame_locator("iframe")
        expect(page.locator(".preview-skeleton")).to_be_hidden()
        frame.get_by_role("button", name="增加一次").click()
        expect(frame.locator("output")).to_have_text("01")
        draft = page.get_by_label("共享留言")
        draft.fill("先写下的草稿")
        entry.pop().continue_()
        expect(page.get_by_label("在浏览器中打开预览")).to_be_visible()
        expect(frame.locator("output")).to_have_text("01")
        expect(page.locator(".chat-skeleton")).to_be_visible()
        expect(draft).to_have_value("先写下的草稿")
        expect(draft).to_be_focused()
        assert len(history) == 1, "历史请求应复用 HTML 中提前发起的请求"
        history.pop().fulfill(status=503)
        expect(page.get_by_text("未能读取对话记录")).to_be_visible()
        preview_origin = desktop.request.get(args.workbench.rstrip("/") + "/api/project").json()["preview"]
        snapshot = {"preview": preview_origin, "cursor": 0, "messages": [], "execution": {
            "active": None, "queue": [], "activeTools": [], "version": 0, "previewVersion": 0,
        }}
        page.unroute("**/api/project")
        page.route("**/api/project", lambda route: route.fulfill(json=snapshot))
        page.get_by_role("button", name="重新获取对话").click()
        expect(page.locator(".chat-empty")).to_be_visible()
        expect(draft).to_have_value("先写下的草稿")
        expect(frame.locator("output")).to_have_text("01")
        desktop.close()

        mobile = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True)
        mobile.route("**/api/events?*", end_events)
        page = mobile.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        messages = [{"id": 1, "text": "历史消息", "created_at": datetime.now(timezone.utc).isoformat()}]
        page.route("**/api/project", lambda route: route.fulfill(json={**snapshot, "cursor": 1, "messages": messages}))
        preview = []
        release_preview = False
        def hold_mobile_preview(route):
            # 请求可能在手机切回预览后才到达；放行已挂起和随后到达的两种情况。
            if release_preview:
                route.continue_()
            else:
                preview.append(route)
        page.route("**/assets/preview-*.js", hold_mobile_preview)
        page.goto(args.workbench)
        expect(page.get_by_text("历史消息", exact=True)).to_be_visible()
        expect(page.locator("iframe[src]")).to_have_count(0)
        page.get_by_role("button", name="预览", exact=True).click()
        expect(page.locator(".preview-skeleton")).to_be_visible()
        page.get_by_role("button", name="返回对话").click()
        expect(page.get_by_text("历史消息", exact=True)).to_be_visible()
        page.get_by_label("共享留言").fill("预览等待时仍可输入")
        page.get_by_role("button", name="预览", exact=True).click()
        release_preview = True
        for route in preview:
            route.continue_()
        expect(page.locator(".preview-skeleton")).to_have_count(0)
        frame_element = page.locator("iframe")
        expect(frame_element).to_be_in_viewport(ratio=0.99)
        frame_element.element_handle().wait_for_element_state("stable")
        frame_element.content_frame.get_by_role("button", name="增加一次").click()
        expect(page.frame_locator("iframe").locator("output")).to_have_text("01")
        assert not errors, errors
        browser.close()
        print("PASS 首屏骨架、草稿接管、两种完成次序、失败重试、手机按需预览与减少动态效果")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbench")
    parser.add_argument("--chrome")
    check(parser.parse_args())
