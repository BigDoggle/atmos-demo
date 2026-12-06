"""在本地工作台用两个浏览器和真实 Agent 检查独立对话、队列、版本及项目列表。"""
import argparse
import re
import time
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


def verify(origin, chrome, evidence):
    if urlsplit(origin).hostname != "localhost":
        raise ValueError("此检查会创建两个项目，请使用本地测试环境")
    evidence.mkdir(parents=True, exist_ok=True)
    marker = uuid4().hex[:6]
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chrome)
        desktop = browser.new_context(viewport={"width":1440,"height":900})
        mobile = browser.new_context(**p.devices["Pixel 7"])
        desk, phone = desktop.new_page(), mobile.new_page()
        request = desktop.request
        def create(page, text):
            page.goto(origin+"/home")
            page.get_by_label("共享留言").fill(text)
            with page.expect_response(lambda r:r.url == origin+"/api/projects" and r.request.method=="POST") as result:
                page.get_by_label("共享留言").press("Enter")
            assert result.value.ok, result.value.text()
            # 未确认的首次发送若被重放，只产生原项目和原首条消息。
            duplicate = request.post(origin+"/api/projects", data=result.value.request.post_data_json)
            assert duplicate.ok
            address=origin+"/p/"+duplicate.json()["id"]
            page.wait_for_url(address+"/")
            expect(page.locator(".feed")).to_contain_text(text,timeout=30000)
            return address

        first = create(desk, f"@Alex 项目甲{marker}。请调用 ask_user 问我喜欢什么颜色，等我回答。暂时不要改代码。")
        stop = desk.get_by_role("button",name="停止执行")
        expect(stop).to_be_visible()
        expect(desk.locator(".run-queue")).to_have_count(0)
        queued = "稍后处理甲的颜色 "+marker
        desk.get_by_label("共享留言").fill(queued)
        desk.get_by_label("共享留言").press("Enter")
        expect(desk.locator(".run-queue")).to_contain_text(queued)
        expect(desk.locator(".run-strip")).to_have_count(0)
        desk.screenshot(path=evidence/"queue.png")

        second = create(phone,f"@Alex 项目乙{marker}。请只回复“乙已就绪”，不用改代码。")
        expect(phone.locator(".run-queue")).to_have_count(0)
        expect(phone.locator(".feed")).not_to_contain_text("项目甲"+marker)
        expect(phone.locator(".feed")).to_contain_text("乙已就绪")
        deadline=time.monotonic()+120
        while True:
            snapshot=request.get(second+"/api/project").json()
            if any(m["author"]=="Alex" and m["kind"]=="reply" for m in snapshot["messages"]): break
            assert time.monotonic()<deadline, snapshot["execution"]
            time.sleep(.5)
        assert request.get(first+"/api/project").json()["execution"]["active"]
        phone.goto(first+"/")
        expect(phone.locator(".run-queue")).to_contain_text(queued)
        phone.get_by_role("button",name="停止执行").click()
        expect(stop).to_have_count(0,timeout=15000)
        expect(desk.get_by_role("button",name="发送留言")).to_be_visible()
        desk.locator(".run-queue").get_by_role("button",name="删除").click()
        expect(phone.locator(".run-queue")).to_have_count(0,timeout=15000)
        expect(desk.locator(".feed")).not_to_contain_text("项目乙"+marker)

        visitors=[]
        for root, label in ((first,"甲"),(second,"乙")):
            snapshot=request.get(root+"/api/project").json()
            assert snapshot["execution"]["version"] == 0
            template=request.get(root+"/api/versions/0?details=false").json()["files"]["src/App.tsx"]
            source=(template.replace("交互计数器", "阅读计数" if label=="甲" else "创作计数")
                    .replace('<span aria-hidden="true">＋</span>', "").replace("增加一次","作品"+label+marker))
            saved=request.post(root+"/api/versions",data={"operation_id":str(uuid4()),"base":0,"epoch":0,
                                                 "changes":{"src/App.tsx":source}})
            assert saved.ok and saved.json()["id"]==1
            deadline=time.monotonic()+40
            while request.get(root+"/api/versions/head").json()["previewVersion"]!=1:
                assert time.monotonic()<deadline, "等待构建超时"
                time.sleep(.4)
            visitor=desktop.new_page()
            visitor.goto(snapshot["artifactOrigin"]+"/v/1/index.html")
            expect(visitor.get_by_role("button")).to_have_text("作品"+label+marker)
            visitors.append(visitor)
        assert visitors[0].url!=visitors[1].url
        visitors[0].evaluate("localStorage.setItem('project-check','first')")
        assert visitors[1].evaluate("localStorage.getItem('project-check')") is None

        prefix="scope-"+marker
        link=request.post(first+"/api/shares",data={"prefix":prefix,"version":1}).json()["links"][0]
        assert request.get(second+"/api/shares").json()["links"]==[]
        assert request.post(second+"/api/shares",data={"prefix":prefix,"version":1}).status==409
        visitors[0].goto(link["url"])
        expect(visitors[0].get_by_role("button")).to_have_text("作品甲"+marker)
        assert request.patch(second+"/api/shares/"+prefix,data={"revision":1,"enabled":False}).status==404

        desk.goto(origin+"/home")
        desk.locator(".sidebar").get_by_role("button",name="项目",exact=True).click()
        gallery=desk.get_by_role("region",name="项目列表")
        card=gallery.locator(".gallery-card").filter(has_text="项目甲"+marker)
        expect(card).to_contain_text("已发布")
        card.get_by_role("button",name=re.compile("^项目操作")).click()
        card.get_by_role("button",name="收藏项目").click()
        gallery.get_by_role("button",name="已收藏",exact=True).click()
        expect(card).to_be_visible()
        expect(gallery.locator(".gallery-card").filter(has_text="项目乙"+marker)).to_have_count(0)
        gallery.get_by_role("button",name="全部",exact=True).click()
        desk.wait_for_function("(img)=>img.complete && img.naturalWidth>0", arg=card.locator("img").element_handle(),timeout=60000)
        desk.screenshot(path=evidence/"projects-desktop.png")
        phone.goto(origin+"/projects")
        expect(phone.get_by_role("heading",name="项目")).to_be_visible()
        assert phone.evaluate("document.documentElement.scrollWidth <= innerWidth")
        phone.screenshot(path=evidence/"projects-mobile.png")
        phone.locator(".gallery-card").filter(has_text="项目乙"+marker).get_by_role("link").click()
        expect(phone.locator(".feed")).to_contain_text("项目乙"+marker)
        expect(phone.locator(".feed")).not_to_contain_text("项目甲"+marker)
        assert request.patch(first+"/api/shares/"+prefix,data={"revision":1,"enabled":False}).ok
        print("PASS 独立会话、并行 Agent、队列启停、独立 V1 与浏览器存储、发布归属及双端项目列表", first, second)
        browser.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--chrome")
    parser.add_argument("--evidence",type=Path,default=Path("artifacts/projects"))
    args=parser.parse_args()
    verify(args.origin.rstrip("/"),args.chrome,args.evidence)
