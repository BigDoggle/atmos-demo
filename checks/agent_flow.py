"""在独立的空测试项目里通过工作台跑真实模型，验证派工、队列、追改及可点击的版本成果。"""

import argparse
import json
from pathlib import Path
from playwright.sync_api import expect, sync_playwright


def check(args):
    origin = args.workbench.rstrip("/")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chrome)
        one = browser.new_context(viewport={"width": 1280, "height": 800})
        two = browser.new_context(
            viewport={"width": 390, "height": 844}, is_mobile=True
        )
        desktop, phone = one.new_page(), two.new_page()
        initial = one.request.get(origin + "/api/project").json()
        if initial["messages"] or initial["execution"]["version"]:
            raise ValueError("此检查会创建作品和对话，请指定空的测试项目")
        for page in (desktop, phone):
            page.goto(origin)
            expect(page.locator(".feed")).to_have_attribute("data-sync", "已同步")
        draft = desktop.get_by_label("共享留言")

        def send(text):
            draft.fill(text)
            desktop.get_by_role("button", name="发送留言").click()

        send(
            "做一个阅读打卡网页，标题叫「书页记录」，初始显示「已读 0 页」，点击「读一页」就变成「已读 1 页」。请实际制作并验证。"
        )
        expect(phone.get_by_text("Mike · 本轮处理中")).to_be_visible(timeout=15000)
        # 执行中从工程师模式提交追改，出队后应由 Alex 接着当前源码做。
        desktop.get_by_label("更多输入选项").click()
        desktop.get_by_role("button", name="团队模式").click()
        send(
            "在刚做的作品上加「清零」按钮，点它恢复「已读 0 页」。请保留读一页的功能，实际点击两个按钮验证。"
        )
        expect(phone.locator(".run-queue")).to_contain_text("清零", timeout=15000)
        for _ in range(150):
            snapshot = one.request.get(origin + "/api/project").json()
            execution = snapshot["execution"]
            if execution["active"] and execution["active"]["status"] in (
                "failed",
                "interrupted",
            ):
                raise AssertionError(
                    [m["text"][:400] for m in snapshot["messages"][-4:]]
                )
            if (
                not execution["active"]
                and not execution["queue"]
                and execution["version"] >= 2
            ):
                break
            desktop.wait_for_timeout(2000)
        else:
            raise TimeoutError("等待两轮模型交付超时")
        rows = snapshot["messages"]
        assert any(m["author"] == "Mike" and m["kind"] == "handoff" for m in rows)
        assert any(m["author"] == "Alex" and m["kind"] == "delivery" for m in rows)
        reviews = [m for m in rows if m["kind"] == "review" and "验收通过" in m["text"]]
        assert {m["author"] for m in reviews} == {"Alex", "Mike"}, reviews
        phone.get_by_role("button", name="预览", exact=True).click()
        for page in (desktop, phone):
            frame = page.frame_locator("iframe")
            expect(frame.get_by_role("button", name="清零")).to_be_visible(
                timeout=15000
            )
            frame.get_by_role("button", name="读一页", exact=True).click()
            expect(frame.get_by_text("已读 1 页", exact=True)).to_be_visible()
            frame.get_by_role("button", name="清零", exact=True).click()
            expect(frame.get_by_text("已读 0 页", exact=True)).to_be_visible()
        source = one.request.get(
            origin + "/api/versions/" + str(execution["version"])
        ).json()
        assert "src/App.tsx" in source["files"] and source["parent"] > 0
        successful = [
            m for m in rows if m["kind"] == "check" and "检查通过" in m["text"]
        ]
        assert successful
        evidence = successful[-1]["text"].rsplit("#", 1)[1]
        image = one.request.get(origin + "/api/checks/" + evidence + "/image")
        assert image.ok and image.body().startswith(bytes.fromhex("ffd8"))
        args.evidence.mkdir(parents=True, exist_ok=True)
        (args.evidence / "agent-check.jpg").write_bytes(image.body())
        report = {
            "versions": execution["version"],
            "sourceFiles": list(source["files"]),
            "reviews": [m["text"] for m in reviews],
            "checks": [m["text"] for m in successful],
            "devices": ["desktop", "mobile"],
        }
        (args.evidence / "agent-flow.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            "PASS 默认派工、正式交付、队列、工程师追改、两端真实操作与截图",
            execution["version"],
            flush=True,
        )
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbench")
    parser.add_argument("--chrome")
    parser.add_argument("--evidence", type=Path, default=Path("artifacts/agent-flow"))
    check(parser.parse_args())
