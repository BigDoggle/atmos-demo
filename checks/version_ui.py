"""在独立本地项目通过真实 CodeMirror、SQLite、隔离构建器和两个 Chromium 会话验收 A06～A08。"""
import argparse
import re
import time
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import expect, sync_playwright

APP = """export default function App(){
  const title = '版本联调';
  const count = 10;
  return <button onClick={e=>e.currentTarget.textContent=String(count+1)}>{title}{count}</button>;
}
"""


def run(args):
    origin = args.origin.rstrip("/")
    if urlsplit(origin).hostname not in ("localhost","127.0.0.1"):
        raise ValueError("请使用独立本地工作台")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chrome)
        contexts = [browser.new_context(viewport={"width":w,"height":850},is_mobile=w<500,has_touch=w<500) for w in (1366,390)]
        desktop, phone = [c.new_page() for c in contexts]
        request = contexts[0].request
        def head(): return request.get(origin+"/api/versions/head").json()
        def source(n): return request.get(origin+"/api/versions/"+str(n)).json()
        def await_version(n,status="built"):
            deadline=time.monotonic()+35
            while time.monotonic()<deadline:
                if head()["version"]==n and source(n)["status"]==status:
                    return
                desktop.wait_for_timeout(180)
            raise AssertionError((n,status,head(),request.get(origin+"/api/versions").json()[:2]))
        initial=head()["version"]
        if initial and "版本联调" not in source(initial)["files"].get("src/App.tsx",""):
            raise ValueError("请使用空项目或版本联调专用项目")
        editor=lambda page: page.get_by_role("textbox",name="编辑 src/App.tsx")
        def tool(page,name): page.get_by_role("toolbar").get_by_role("button",name=name,exact=True).click()
        def history():
            desktop.locator(".chat-bar").get_by_role("button",name="历史记录").click()
        def card(page,n): return page.locator(f'.history-card[data-version="{n}"]')
        args.evidence.mkdir(parents=True,exist_ok=True)
        for page in (desktop,phone):
            page.goto(origin)
            expect(page.locator(".feed")).to_have_attribute("data-sync","已同步")
        phone.get_by_role("button",name="预览",exact=True).click()
        for page in (desktop,phone): tool(page,"代码")
        one=max((r["id"] for r in request.get(origin+"/api/versions").json()),default=0)+1
        app=APP if not initial else APP.replace("10;",f"{initial+10};")
        editor(phone).fill(app+" ")
        editor(phone).fill(app)
        await_version(one)
        expect(editor(desktop).locator(".cm-line")).to_have_text(app.rstrip().splitlines()+[""])
        phone.reload()
        phone.get_by_role("button",name="预览",exact=True).click()
        tool(phone,"代码")
        expect(editor(phone).locator(".cm-line")).to_have_text(app.rstrip().splitlines()+[""])
        editor(phone).fill(app+"\nconst broken = ;")
        await_version(one+1,"error")
        expect(phone.locator(".source-error")).to_contain_text("src/App.tsx")
        phone.get_by_role("button",name=re.compile("定位到第")).click()
        expect(editor(phone)).to_be_focused()
        assert head()["previewVersion"]==one
        fixed=app.replace("版本联调","版本联调已修复")
        editor(phone).fill(fixed)
        await_version(one+2)
        tool(phone,"预览")
        expect(phone.frame_locator("iframe").get_by_role("button")).to_contain_text("版本联调已修复")
        phone.get_by_role("button",name="返回对话").click()
        phone.locator(".chat-bar .project-name").click()
        phone.locator(".project-menu").get_by_role("button",name="历史记录").click()
        expect(card(phone,one+2)).to_have_attribute("data-selected","true")
        expect(card(phone,one+1)).to_contain_text("构建失败")
        phone.screenshot(path=args.evidence/"mobile-history.png",animations="disabled")
        card(phone,one).get_by_role("button",name=re.compile("查看版本")).click()
        expect(phone.get_by_role("button",name="结束历史预览")).to_be_visible(timeout=30000)
        expect(phone.frame_locator("iframe").get_by_role("button")).to_have_text(re.compile("版本联调"))
        expect(phone.get_by_text("版本详情",exact=True)).to_have_count(0)
        phone.get_by_role("button",name="返回对话").click()
        expect(phone.locator(f'[data-chat-version="{one}"]')).to_be_in_viewport()
        phone.locator(".viewing-version").get_by_role("button",name="返回当前版本").click()
        phone.get_by_role("button",name="预览",exact=True).click()
        history()
        expect(desktop.get_by_role("dialog",name="历史记录")).to_be_visible()
        expect(desktop.get_by_role("button",name=re.compile("版本详情"))).to_have_count(0)
        card(desktop,one).get_by_role("button",name=f"克隆 V{one}",exact=True).click()
        clone=desktop.get_by_role("dialog",name="从当前版本重新制作")
        expect(clone.get_by_label("项目名称")).to_have_value(re.compile(f"^V{one} - .+"))
        expect(clone.get_by_label("目标工作区")).to_have_value("shared")
        desktop.screenshot(path=args.evidence/"clone-dialog.png")
        clone.get_by_role("button",name="取消").click()
        expect(desktop.get_by_role("dialog",name="历史记录")).to_be_visible()
        # 在手机打开同一历史版本，核对新对话及作品。桌面继续停留在原项目。
        phone.get_by_role("button",name="返回对话").click()
        phone.locator(".chat-bar .project-name").click()
        phone.locator(".project-menu").get_by_role("button",name="历史记录").click()
        card(phone,one).get_by_role("button",name=f"克隆 V{one}",exact=True).click()
        clone=phone.get_by_role("dialog",name="从当前版本重新制作")
        clone.get_by_label("项目名称").fill(f"独立的 V{one} 作品")
        phone.screenshot(path=args.evidence/"mobile-clone.png")
        clone.get_by_role("button",name="克隆",exact=True).click()
        phone.wait_for_url(re.compile(r"/p/[0-9a-f]{32}/$"))
        new=phone.url.rstrip("/")
        expect(phone.locator(".feed")).to_have_attribute("data-sync","已同步")
        assert any(p["id"]==new.rsplit("/",1)[-1] and p["title"]==f"独立的 V{one} 作品"
                   for p in request.get(origin+"/api/projects").json())
        assert request.get(new+"/api/versions/head").json()["version"]==1
        assert request.get(new+"/api/versions/1").json()["files"]==source(one)["files"]
        messages=request.get(new+"/api/project").json()["messages"]
        assert len(messages)==1 and messages[0]["text"]==f"从 V{one} 克隆"
        phone.get_by_role("button",name="预览",exact=True).click()
        button=phone.frame_locator("iframe").get_by_role("button")
        count=int(re.search(r"const count = (\d+);",app)[1])
        expect(button).to_have_text(f"版本联调{count}")
        # 已加载的作品按钮随外层手机面板一起滑动，需等画框到位再用指针点击。
        frame_element = phone.locator("iframe")
        expect(frame_element).to_be_in_viewport(ratio=0.99)
        frame_element.element_handle().wait_for_element_state("stable")
        button.click()
        expect(button).to_have_text(str(count+1))
        tool(phone,"代码")
        editor(phone).fill(app.replace("版本联调","独立项目"))
        expect(phone.locator(".version-strip")).to_contain_text("当前源码 V2")
        assert request.get(new+"/api/versions/2").json()["parent"]==1
        assert head()["version"]==one+2 and source(one)["files"]["src/App.tsx"]==app
        phone.goto(origin)
        expect(phone.locator(".feed")).to_have_attribute("data-sync","已同步")
        phone.get_by_role("button",name="预览",exact=True).click()
        card(desktop,one).get_by_role("button",name=re.compile("查看版本")).click()
        expect(desktop.get_by_role("dialog",name="历史记录")).to_have_count(0)
        expect(desktop.get_by_role("link",name="在浏览器中打开预览")).to_have_attribute("href",re.compile(f"/v/{one}/index.html$"))
        tool(desktop,"代码")
        expect(editor(desktop).locator(".cm-line")).to_have_text(app.rstrip().splitlines()+[""])
        assert editor(desktop).get_attribute("contenteditable")=="false"
        assert head()["version"]==one+2
        expect(phone.locator(".version-strip")).to_contain_text(f"当前源码 V{one+2} · 预览 V{one+2}")
        desktop.get_by_role("button",name="恢复到此版本").click()
        confirm=desktop.get_by_role("dialog",name="要恢复到此版本吗？")
        expect(confirm).to_contain_text(f"V{one}")
        confirm.get_by_role("button",name="取消").click()
        assert head()["version"]==one+2
        expect(phone.frame_locator("iframe").get_by_role("button")).to_contain_text("版本联调已修复")
        desktop.get_by_role("button",name="恢复到此版本").click()
        confirm.get_by_role("button",name="恢复",exact=True).click()
        await_version(one)
        expect(phone.frame_locator("iframe").get_by_role("button")).to_contain_text("版本联调")
        expect(phone.locator(".version-strip")).to_contain_text(f"当前源码 V{one} · 预览 V{one}")
        expect(desktop.locator(".feed")).to_contain_text(f"恢复到 V{one}")
        v4=one+3
        editor(desktop).fill(app.replace("版本联调","版本联调分支"))
        await_version(v4)
        assert source(v4)["parent"]==one
        tool(phone,"代码")
        expect(editor(phone)).to_contain_text("版本联调分支")
        base=source(v4)["files"]["src/App.tsx"]
        # 暂扣手机的正常保存请求，确保两端均以同一个快照开始编辑。
        deferred=[]
        phone.route("**/api/versions",lambda r:deferred.append(r) if r.request.method=="POST" else r.continue_())
        mine=base.replace("const count","const quantity").replace("count+","quantity+").replace("{count}","{quantity}")
        editor(phone).fill(mine)
        desktop.wait_for_timeout(900)
        editor(desktop).fill(base.replace("版本联调分支","版本联调桌面"))
        await_version(v4+1)
        phone.wait_for_timeout(100)
        deferred.pop().continue_()
        await_version(v4+2)
        both=source(v4+2)["files"]["src/App.tsx"]
        assert "quantity" in both and "版本联调桌面" in both
        expect(editor(phone)).to_contain_text("版本联调桌面")
        editor(phone).fill(both.replace("版本联调桌面","版本联调乙"))
        phone.wait_for_timeout(900)
        editor(desktop).fill(both.replace("版本联调桌面","版本联调甲"))
        await_version(v4+3)
        deferred.pop().continue_()
        conflict=phone.locator(".source-conflict")
        expect(conflict).to_be_visible()
        expect(editor(phone)).to_contain_text("版本联调乙")
        args.evidence.mkdir(parents=True,exist_ok=True)
        phone.screenshot(path=args.evidence/"mobile-conflict.png")
        phone.unroute("**/api/versions")
        phone.get_by_role("button",name="使用我的修改").click()
        await_version(v4+4)
        expect(editor(desktop)).to_contain_text("版本联调乙")
        assert not desktop.locator(".connection-strip").count()
        gap=desktop.locator(".composer").evaluate("e=>document.querySelector('.canvas').getBoundingClientRect().left-e.getBoundingClientRect().right")
        assert gap>=8, gap
        history()
        image=card(desktop,v4).locator("img")
        image.scroll_into_view_if_needed()
        desktop.wait_for_function("(img) => img.complete && img.naturalWidth > 0",arg=image.element_handle(),timeout=60000)
        assert image.evaluate("img => img.naturalWidth")<=400
        assert "immutable" in request.get(origin+f"/api/versions/{v4}/thumbnail").headers["cache-control"]
        card(desktop,v4).get_by_role("button",name=f"恢复 V{v4}").click()
        confirm.get_by_role("button",name="取消").click()
        expect(desktop.get_by_role("dialog",name="历史记录")).to_be_visible()
        assert head()["version"]==v4+4
        desktop.screenshot(path=args.evidence/"desktop-history.png")
        print(f"PASS 手机克隆历史 V{one}、独立对话与可操作预览、修改副本生成 V2；真实双端自动保存、编译错误和修复；恢复 V{one} 后生成 V{v4}；两端合并、冲突保留与选择。间距 {gap:g}px")
        browser.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--chrome")
    parser.add_argument("--evidence",type=Path,default=Path("artifacts/version-control"))
    run(parser.parse_args())
