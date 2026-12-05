"""在隔离的本地工作台通过真实输入框验证角色续聊、接手和专家协作。"""

import argparse
import json
import re
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def check(args):
    origin = args.workbench.rstrip("/")
    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chrome)
        page = browser.new_page()

        def snapshot():
            return page.request.get(origin + "/api/project").json()

        if snapshot()["messages"]:
            raise ValueError("请在独立的空工作台运行；本测试会写入真实对话。")
        page.goto(origin)
        expect(page.locator(".feed")).to_have_attribute("data-sync", "已同步")

        def send(text, owner):
            cursor = snapshot()["cursor"]
            page.get_by_label("共享留言").fill(text)
            page.get_by_role("button", name="发送留言").click()
            deadline = time.monotonic() + 240
            while time.monotonic() < deadline:
                data = snapshot()
                rows = [m for m in data["messages"] if m["id"] > cursor]
                if any(m["kind"] == "error" for m in rows):
                    raise AssertionError([m["text"] for m in rows if m["kind"] == "error"])
                replies = [m for m in rows if m["kind"] == "reply"]
                if replies and not data["execution"]["active"]:
                    break
                page.wait_for_timeout(500)
            else:
                raise TimeoutError(f"{owner} 未完成本轮，最后事件 {[(m['author'], m['kind']) for m in rows[-5:]]}")
            assert len(replies) == 1 and replies[0]["author"] == owner, replies
            answer = replies[0]["text"]
            expect(page.locator(f'.agent-turn[data-author="{owner}"] .agent-result').last).to_be_visible()
            assert not re.match(r"^(已经?查[过询阅]|项目记录里没有|I (have )?(checked|reviewed) (the )?project)", answer, re.I), answer
            assert not re.search(r"(?:共享记录|项目记录|消息编号)\s*#\d+", answer), answer
            assert data["execution"]["version"] == 0
            results.append(dict(request=text, reply=answer, author=owner, events=rows))
            args.evidence.parent.mkdir(parents=True, exist_ok=True)
            args.evidence.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8")
            print(f"{owner} | {answer[:180]} | {[m['kind'] for m in rows]}", flush=True)
            return answer, rows

        def history(rows, role):
            return [m for m in rows if m["author"] == role and m["kind"] == "tool"
                    and m["text"].startswith("查阅项目记录")]

        answer, rows = send("Our pilot workshop has 24 seats. What is half its capacity? Use a short sentence.", "Mike")
        assert "12" in answer and re.search(r"[a-z]{3}", answer, re.I) and not re.search(r"[\u3400-\u9fff]", answer)
        assert not history(rows, "Mike")
        answer, rows = send("把刚才工作坊的总名额平均分三组，每组有多少人？", "Mike")
        assert re.search("8|八", answer) and not history(rows, "Mike")
        assert answer.strip(" .。") == "8" or re.search(r"[\u3400-\u9fff]", answer)

        _, rows = send("@Bob 请给两个失败恢复方案。第一条叫蓝桥，清空后重填；第二条叫橘灯，保留输入并允许原地重试。请列出这两条，先只讨论。", "Bob")
        bob_reply = next(m["id"] for m in rows if m["kind"] == "reply")
        answer, rows = send("@Alex 按 Bob 的第二条，失败后用户看到什么、可以怎么操作？请带上他给的方案名，先只解释。", "Alex")
        spans = [re.search(r"#(\d+) 至 #(\d+)", m["text"]) for m in history(rows, "Alex")]
        assert any(s and int(s[1]) <= bob_reply <= int(s[2]) for s in spans), spans
        assert "橘灯" in answer and re.search("重试|重提|再.*提交", answer), answer

        answer, rows = send("@Sarah What is a sitemap?", "Sarah")
        assert "sitemap" in answer.lower() and not re.search(r"[\u3400-\u9fff]", answer) and not history(rows, "Sarah")

        answer, rows = send("@Emma 活动页有 800 人访问，120 人开始填写，30 人报名成功。请让 David 核算漏斗，再由你决定第一版优先验证哪一步，给一条验收条件。只讨论。", "Emma")
        questions = [m for m in rows if m["kind"] == "consultation" and m["author"] == "Emma" and "David" in m["text"]]
        advice = [m for m in rows if m["kind"] == "advice" and m["author"] == "David"]
        assert questions and history(rows, "David") and advice
        assert any(f"#{q['id']}" in m["text"] for q in questions for m in advice)
        for rate in (15, 25):
            assert re.search(rf"(?<![\d.]){rate}(?:\.0+)?\s*[%％]", advice[-1]["text"]), advice
        assert re.search(r"(?<![\d.])3\.750*\s*[%％]", advice[-1]["text"]), advice
        assert re.search("优先|首版|第一版", answer) and re.search("验收|标准", answer), answer
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbench")
    parser.add_argument("--chrome")
    parser.add_argument("--evidence", type=Path, default=Path("artifacts/agent-dialogue/real-replies.json"))
    check(parser.parse_args())
    print("PASS 连续对话、跨角色接手、独立新话题、双语答复及点名专家协作")
