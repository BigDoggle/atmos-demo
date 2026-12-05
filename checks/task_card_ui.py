"""在已有任务卡联调记录的本地工作台验证两个视口、证据、复制和任务条叠层。"""

import argparse
from pathlib import Path
from playwright.sync_api import expect, sync_playwright


def verify(args):
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chrome)
        for width in (1280, 390):
            context = browser.new_context(viewport={"width": width, "height": 850}, has_touch=width == 390,
                                          permissions=["clipboard-read", "clipboard-write"])
            page = context.new_page()
            page.goto(args.origin)
            snap = context.request.get(args.origin + "/api/project").json()
            case = next(t for t in snap["execution"]["tasks"] if t["goal"] == "按上游要求实现按钮，并验证点击后的提示")
            detail = context.request.get(args.origin + "/api/tasks/" + str(case["id"])).json()
            original = next(m["text"] for m in reversed(snap["messages"]) if m["kind"] == "reply")
            turn = page.locator(".agent-turn").filter(has=page.get_by_role("button", name="复制回复")).last
            time = turn.locator("header time")
            if width != 390:
                page.mouse.move(0, 0)
                expect(time).to_have_css("opacity", "0")
                turn.locator("header").hover()
            expect(time).to_have_css("opacity", "1")
            turn.get_by_role("button", name="复制回复").click()
            expect(turn.get_by_text("已复制", exact=True)).to_be_visible()
            # Windows 系统剪贴板用 CRLF 保存多行文字。
            assert page.evaluate("navigator.clipboard.readText()").replace("\r\n", "\n") == original.replace("\r\n", "\n")
            # 滚动区必须延伸到固定的任务条下面，否则 backdrop-filter 看不到聊天内容。
            overlap = page.evaluate("""() => {
                const b=document.querySelector('.task-banner'),f=document.querySelector('.feed');
                const y=b.getBoundingClientRect().y, top=f.getBoundingClientRect().y;
                f.scrollTop=100;
                return [getComputedStyle(b).backdropFilter,Math.abs(y-top),f.scrollTop];
            }""")
            assert "blur(" in overlap[0] and overlap[1] < 2 and overlap[2] > 0, overlap
            page.locator(".task-banner button").first.click()
            page.locator(".task-list button").filter(has_text=f"#{case['id']} · Alex").click()
            dialog = page.get_by_role("dialog")
            expect(dialog.get_by_role("heading", name=f"任务 #{case['id']}")).to_be_visible()
            expect(dialog.get_by_text("受阻", exact=True)).to_be_visible()
            corrections = [e for e in detail["events"] if e["kind"] == "upstream_correction"]
            assert corrections
            expect(dialog.locator('[data-kind="upstream_correction"] p')).to_have_text([e["body"] for e in corrections])
            expect(dialog.get_by_text("开始返工", exact=True)).to_be_visible()
            old = detail["versions"][0]
            verdict = dialog.locator(".task-verdict").filter(has_text="退回原因")
            evidence = old["reviews"][0]["checks"][0]
            verdict.get_by_role("button", name=f"查看依据 #{evidence}").click()
            proof = dialog.locator(f"#evidence-{evidence}")
            expect(proof).to_have_attribute("open", "")
            res = context.request.get(args.origin + proof.get_by_role("link").get_attribute("href"))
            assert res.ok and res.body().startswith(bytes.fromhex("ffd8"))
            assert context.request.get(dialog.get_by_role("link", name="打开此版预览").last.get_attribute("href")).ok
            args.evidence.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=args.evidence / f"task-evidence-{width}.png")
            dialog.locator(".task-history").scroll_into_view_if_needed()
            page.screenshot(path=args.evidence / f"task-history-{width}.png")
            upstream = detail["upstream"][0]
            dialog.get_by_role("button", name=f"任务 #{upstream}").click()
            expect(dialog.locator('[data-kind="correction"] strong').last).to_have_text("更正原交付")
            dialog.get_by_role("button", name=f"任务 #{case['id']}").click()
            expect(dialog.get_by_role("heading", name=f"任务 #{case['id']}")).to_be_visible()
            dialog.get_by_role("button", name="关闭", exact=True).click()
            page.locator(".feed").evaluate("el=>el.scrollTop=el.scrollHeight")
            turn.locator("header").hover()
            page.screenshot(path=args.evidence / f"chat-{width}.png")
            context.close()
        browser.close()
    print("PASS 桌面和手机任务卡、上游往返、退回截图、版本预览、真实剪贴板、时间和毛玻璃叠层")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--chrome")
    parser.add_argument("--evidence", type=Path, default=Path("artifacts/task-cards-live"))
    verify(parser.parse_args())
