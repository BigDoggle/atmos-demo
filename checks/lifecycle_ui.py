"""在空闲的本地联调环境，用两个真实浏览器会话和 Pi 验证队列、引导、澄清与重启。"""
import argparse
import subprocess
import time
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


def verify(origin, chrome, stack):
    if urlsplit(origin).hostname not in ("localhost","127.0.0.1"):
        raise ValueError("请在本地测试项目运行")
    # 只重启传入地址对应的 API，避免影响另一套工作台。
    binding = subprocess.check_output(["docker","port",stack+"-gateway-1","80/tcp"],text=True)
    assert urlsplit(origin).port in [int(line.rsplit(":",1)[1]) for line in binding.splitlines()]
    nonce = uuid4().hex[:6]
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chrome)
        desktop = browser.new_page(viewport={"width":1280,"height":850})
        mobile = browser.new_page(viewport={"width":390,"height":844})
        def project():
            return desktop.request.get(origin+"/api/project").json()
        def wait(check, label, seconds=180):
            deadline = time.monotonic()+seconds
            while time.monotonic() < deadline:
                value = check(project())
                if value:
                    return value
                desktop.wait_for_timeout(500)
            raise AssertionError(label+"："+str(project()["execution"]["active"]))
        def send(page,text):
            page.get_by_label("共享留言").fill(text)
            page.get_by_label("共享留言").press("Enter")
            expect(page.get_by_label("共享留言")).to_have_value("")
        def button(page,name):
            return page.get_by_role("button",name=name,exact=True)
        def queued(page,text):
            return page.locator(".run-queue li").filter(has_text=text)
        state = project()["execution"]
        assert not state["active"] and not state["queue"] and not state["paused"]
        assert desktop.request.get(origin+"/api/runtime").json()["key_configured"]
        for page in (desktop,mobile):
            page.goto(origin)
            expect(page.locator(".feed")).to_have_attribute("data-sync","已同步")
        send(desktop,"@Mike 我还没决定本次口令。请用问题卡问我口令是什么，等待我回答。收到后在最终回复中原样给出口令及本轮追加的两个代号。只讨论。")
        ask = wait(lambda d:next(iter(d["execution"]["questions"]),None),"没有澄清卡")
        run = project()["execution"]["active"]["id"]
        send(desktop,"@Bob 请只回复 排队甲"+nonce)
        send(mobile,"@Emma 请只回复 排队乙"+nonce)
        send(desktop,"本轮追加代号 青"+nonce)
        send(desktop,"临时草稿"+nonce)
        button(queued(mobile,"临时草稿"),"删除").click()
        entry = queued(mobile,"排队乙")
        button(entry,"编辑").click()
        editor = mobile.get_by_label("编辑待发消息")
        editor.fill("@Emma 请只回复 排队丙"+nonce)
        button(mobile,"保存队列编辑").click()
        button(queued(desktop,"排队丙"),"上移").click()
        expect(mobile.locator(".run-queue li").first).to_contain_text("排队丙")
        expect(desktop.locator(".run-queue li").first).to_contain_text("排队丙")
        # 等两端收到排序快照，再在桌面把首条拖到第二行下沿。
        target=queued(desktop,"排队甲")
        queued(desktop,"排队丙").locator(".queue-grip").drag_to(target,target_position={"x":20,"y":int(target.bounding_box()["height"])-3})
        expect(mobile.locator(".run-queue li").first).to_contain_text("排队甲")
        button(queued(mobile,"排队丙"),"上移").click()
        expect(desktop.locator(".run-queue li").first).to_contain_text("排队丙")
        button(queued(mobile,"本轮追加代号"),"立即发送此条").click()
        desktop.get_by_label("共享留言").fill("另一个追加代号 紫"+nonce)
        button(desktop,"立即发送").click()
        expect(desktop.get_by_label("共享留言")).to_have_value("")
        button(mobile,"暂停队列").click()
        expect(button(desktop,"恢复队列")).to_be_visible()
        assert project()["execution"]["active"]["id"] == run
        subprocess.run(["docker","restart",stack+"-api-1"],check=True,capture_output=True)
        expect(button(desktop,"继续这轮")).to_be_visible(timeout=30000)
        button(desktop,"继续这轮").click()
        expect(button(mobile,"回复此问题")).to_be_visible(timeout=30000)
        button(mobile,"回复此问题").click()
        mobile.get_by_label("对这个问题的答复").fill("山"+nonce)
        button(mobile,"发送答复").click()
        def reply(d):
            return next((m for m in d["messages"] if m["kind"]=="reply" and m["run_id"]==run),None)
        final = wait(reply,"恢复后未完成本轮")
        assert all(v+nonce in final["text"] for v in ("青","紫","山")),final
        data=project()
        assert [m["reply_to"] for m in data["messages"] if m["kind"]=="answer" and m["run_id"]==run]==[ask["id"]]
        assert len([m for m in data["messages"] if m["kind"]=="guidance" and m["run_id"]==run])==2
        assert [q["recipient"] for q in data["execution"]["queue"]]==["Emma","Bob"]
        button(desktop,"恢复队列").click()
        wait(lambda d:not d["execution"]["active"] and not d["execution"]["queue"],"没有按顺序出队")
        rows=[m for m in project()["messages"] if m["id"]>final["id"] and m["kind"]=="reply"]
        assert [m["author"] for m in rows]==["Emma","Bob"],rows
        # 这次保留运行中的 Pi，会话应在 ask_user 工具返回后直接收到 steering。
        send(desktop,"@Mike 请立即用问题卡询问验收颜色，回答后将颜色和本轮追加指令中的标识一起复述。")
        wait(lambda d:d["execution"]["questions"],"未发出颜色问题")
        uninterrupted=project()["execution"]["active"]["id"]
        desktop.get_by_label("共享留言").fill("最终回复请带上标识 岩"+nonce)
        button(desktop,"立即发送").click()
        expect(desktop.get_by_label("共享留言")).to_have_value("")
        button(mobile,"回复此问题").click()
        mobile.get_by_label("对这个问题的答复").fill("蓝"+nonce)
        button(mobile,"发送答复").click()
        steered=wait(lambda d:next((m for m in d["messages"] if m["kind"]=="reply" and m["run_id"]==uninterrupted),None),"当前步骤结束后未处理追加指令")
        assert all(word+nonce in steered["text"] for word in ("岩","蓝")),steered
        send(mobile,"@Mike 请现在立刻调用 ask_user 发出问题卡，问我第二个口令是什么。发出卡片后再等我回复。")
        wait(lambda d:d["execution"]["questions"],"停止测试未进入等待")
        send(desktop,"本轮停止后保留"+nonce)
        button(mobile,"停止执行").click()
        wait(lambda d:not d["execution"]["active"] and d["execution"]["paused"],"停止未暂停队列")
        mobile.reload()
        expect(queued(mobile,"停止后保留")).to_be_visible()
        button(queued(mobile,"停止后保留"),"删除").click()
        expect(mobile.locator(".run-queue li")).to_have_count(0)
        button(mobile,"恢复队列").click()
        browser.close()
        print("PASS 桌面与手机队列编辑、调整顺序、删除、提前发送、直接引导、按原问题回答、暂停、停止、实际重启及正常出队",flush=True)
        print("Mike："+final["text"],flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--chrome")
    parser.add_argument("--stack",required=True)
    args=parser.parse_args()
    verify(args.origin,args.chrome,args.stack)
