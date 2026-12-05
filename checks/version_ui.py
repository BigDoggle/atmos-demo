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
        expect(phone.locator(".history-context")).to_contain_text(f"正在查看 V{one}")
        phone.get_by_role("button",name="返回对话").click()
        expect(phone.locator(f'[data-chat-version="{one}"]')).to_be_in_viewport()
        phone.locator(".viewing-version").get_by_role("button",name="返回当前版本").click()
        phone.get_by_role("button",name="预览",exact=True).click()
        history()
        expect(desktop.get_by_role("dialog",name="历史记录")).to_be_visible()
        desktop.get_by_role("button",name=f"V{one} 版本详情").click()
        desktop.locator(".version-details details summary").first.click()
        expect(desktop.locator(".version-details pre").first).to_be_visible()
        desktop.get_by_role("dialog",name=f"V{one} 版本详情").get_by_role("button",name="关闭",exact=True).click()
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
        print(f"PASS 真实双端自动保存、编译错误和修复；恢复 V{one} 后生成 V{v4}；两端合并、冲突保留与选择。间距 {gap:g}px")
        browser.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--chrome")
    parser.add_argument("--evidence",type=Path,default=Path("artifacts/version-control"))
    run(parser.parse_args())
