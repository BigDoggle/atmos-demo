"""验证工作台、独立预览与两个浏览器会话，保存真实截图供模型识图。"""

import argparse
import json
import secrets
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


def check(args):
    origin = args.workbench.rstrip("/")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chrome)
        desktop = browser.new_context(viewport={"width": 1280, "height": 800})
        mobile = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True)
        left, right = desktop.new_page(), mobile.new_page()
        for page in (left, right):
            page.goto(origin)
            expect(page.locator(".feed")).to_have_attribute("data-sync", "已同步")

        snapshot = desktop.request.get(origin + "/api/project").json()
        preview = snapshot["preview"]
        assert preview != origin
        assert desktop.request.get(preview + "/api/health").status == 404
        refused = desktop.request.post(origin + "/api/messages", headers={"Origin": preview},
                                       data={"operation_id": str(uuid4()), "text": "跨源测试"})
        assert refused.status == 403
        if args.write_message:
            # 两个独立浏览器上下文没有共享缓存，第二个窗口靠 SSE 收到这次操作。
            left.get_by_label("共享留言").fill(args.write_message)
            with left.expect_response(lambda r: r.url == origin + "/api/messages") as sent:
                left.get_by_role("button", name="发送留言").click()
            assert sent.value.ok
            saved = sent.value.json()
            expect(right.get_by_text(args.write_message, exact=True).last).to_be_visible()
            repeated = desktop.request.post(origin + "/api/messages", data=sent.value.request.post_data_json)
            assert repeated.ok and repeated.json()["id"] == saved["id"]
            right.reload()
            expect(right.get_by_text(args.write_message, exact=True).last).to_be_visible()
            print("PASS cross-device sync, replay and reload, id", saved["id"], flush=True)

        right.get_by_role("button", name="预览", exact=True).click()
        for page in (left, right):
            # 按钮在 iframe 内可以已经静止，手机上的外层工作区此时仍在滑入。
            # 先等真实画框到位，再用指针验证作品按钮，避免点击过时的屏幕坐标。
            preview_frame = page.locator("iframe")
            expect(preview_frame).to_be_in_viewport(ratio=0.99)
            preview_frame.element_handle().wait_for_element_state("stable")
            frame = preview_frame.content_frame
            frame.get_by_role("button", name="增加一次").click()
            device = "手机" if page is right else "桌面"
            expect(frame.locator("output"), f"{device}预览计数器的首次点击").to_have_text("01")

        # 普通连通性检查只读；共享编辑和恢复在独立的版本验收项目里执行。
        toolbar = left.get_by_role("toolbar", name="工作区工具")
        toolbar.get_by_role("button", name="代码").click()
        expect(left.get_by_role("textbox", name="编辑 src/App.tsx")).to_be_visible()
        toolbar.get_by_role("button", name="预览").click()
        expect(left.frame_locator("iframe").locator("output")).to_have_text("01")
        right.get_by_role("button", name="返回对话").click()
        expect(right.get_by_label("共享留言")).to_be_visible()

        # 预期值仅由测试端保存，传给模型的图片不携带文件名或文字提示中的答案。
        marker = str(secrets.randbelow(900_000) + 100_000)
        sample = desktop.new_page()
        sample.goto(preview + "/?sample=" + marker)
        expect(sample.get_by_text("SAMPLE " + marker)).to_be_visible()
        args.evidence.mkdir(parents=True, exist_ok=True)
        sample.locator(".specimen").screenshot(path=args.evidence / "sample.png")
        (args.evidence / "sample.json").write_text(json.dumps({"marker": marker}), encoding="utf-8")
        print("PASS desktop, mobile layout, iframe interaction and isolated preview", flush=True)
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbench")
    parser.add_argument("--chrome", help="使用本机现有的 Chrome 可执行文件")
    parser.add_argument("--write-message", help="将给定正文作为一条真实留言提交")
    parser.add_argument("--evidence", type=Path, default=Path("artifacts"))
    check(parser.parse_args())
