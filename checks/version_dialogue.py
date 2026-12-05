"""在已跑过 version_ui 的本地独立工作台验收恢复后的真实 Pi 续聊。会调用模型。"""
import argparse
import json
import re
import time
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


def verify(origin, chrome, evidence):
    if urlsplit(origin).hostname not in ("localhost", "127.0.0.1"):
        raise ValueError("请选择本地版本联调专用项目")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chrome)
        page = browser.new_page()
        def read(path):
            response = page.request.get(origin + path)
            assert response.ok, response.status
            return response.json()
        head = read("/api/versions/head")
        rows = read("/api/versions")
        project = read("/api/project")["execution"]
        if project["active"] or project["queue"] or not read("/api/runtime")["key_configured"]:
            raise ValueError("需要空闲、已配置模型的版本联调工作台")
        # 只操作浏览器验收生成并标记的样例，不改动普通本地项目。
        path = "src/App.tsx"
        old = next((row for row in rows if row["id"] < head["version"] and row["status"] == "built" and
                    "版本联调分支" in read("/api/versions/"+str(row["id"]))["files"].get(path,"")), None)
        if not old or "版本联调" not in read("/api/versions/"+str(head["version"]))["files"].get(path,""):
            raise ValueError("请先在独立项目运行 version_ui.py")
        baseline = read("/api/versions/"+str(old["id"]))["files"]
        choice = "版本联调·青栀" + uuid4().hex[:4]
        page.goto(origin)
        expect(page.locator(".feed")).to_have_attribute("data-sync", "已同步")
        def send(text):
            cursor = read("/api/project")["cursor"]
            page.get_by_label("共享留言").fill(text)
            page.get_by_role("button", name="发送留言").click()
            deadline = time.monotonic()+300
            while time.monotonic() < deadline:
                data = read("/api/project")
                events = [e for e in data["messages"] if e["id"] > cursor]
                errors = [e["text"] for e in events if e["kind"]=="error"]
                assert not errors, errors
                if any(e["kind"]=="reply" and e["author"]=="Alex" for e in events) and not data["execution"]["active"]:
                    return events
                page.wait_for_timeout(800)
            raise TimeoutError("Alex 未在五分钟内交付")
        before = send(f"@Alex 我给按钮标题准备了两个候选。第一条是「晴岚」，第二条是「{choice}」。先复述两个选项即可，这一轮只讨论。")
        assert read("/api/versions/head")["version"] == head["version"]
        response = page.request.post(f"{origin}/api/versions/{old['id']}/restore",data={
            "operation_id":str(uuid4()),"current":head["version"],"epoch":head["epoch"]})
        assert response.ok, response.text()
        after = send("@Alex 按上一轮的第二条改刚刚恢复的页面。只替换 src/App.tsx 已有的 title 字符串，数字和点击行为保持原样。请实际修改并验证。")
        final = read("/api/versions/head")
        saved = read("/api/versions/"+str(final["version"]))
        assert saved["parent"] == old["id"] and final["reviewVersion"] == final["previewVersion"] == final["version"]
        expected = re.sub(r"(const title\s*=\s*['\"])[^'\"]+",lambda m:m[1]+choice,baseline[path],count=1)
        assert saved["files"] == {**baseline,path:expected} and choice in saved["files"][path]
        evidence.parent.mkdir(parents=True,exist_ok=True)
        evidence.write_text(json.dumps({"before":before,"restored":old["id"],"after":after,
            "saved":final["version"],"parent":saved["parent"],"title":choice,"checks":saved["checks"]},
            ensure_ascii=False,indent=2),encoding="utf8")
        print(f"PASS 真实 Alex 记住第二条文案，恢复 V{old['id']} 后只改标题，生成并验收 V{saved['id']}。",flush=True)
        browser.close()


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--chrome")
    parser.add_argument("--evidence",type=Path,default=Path("artifacts/version-control/agent-restore.json"))
    args=parser.parse_args()
    verify(args.origin.rstrip("/"),args.chrome,args.evidence)
