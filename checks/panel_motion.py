"""在本地工作台检查双向侧栏动效、对话间距，以及切换前后的草稿和阅读位置。"""
import argparse
from urllib.parse import urlsplit
from playwright.sync_api import expect, sync_playwright


def transition(page, button, element, edge, motion):
    # 逐帧采样几何位置；只有终点正确，仍有可能是直接切换。
    element.evaluate("node=>Promise.all(node.getAnimations().map(a=>a.finished))")
    element.evaluate("""(node,edge)=>{
        window.panelPositions=[];
        function sample(){
            window.panelPositions.push(node.getBoundingClientRect()[edge]);
            window.panelFrame=requestAnimationFrame(sample);
        }
        sample();
    }""",edge)
    button.click()
    page.wait_for_timeout(350)
    values=page.evaluate("()=>{cancelAnimationFrame(window.panelFrame);return window.panelPositions}")
    low,high=sorted((values[0],values[-1]))
    assert high-low>8,(edge,values)
    intermediate={round(v) for v in values if low+1<v<high-1}
    if motion=="reduce":
        assert not intermediate, values
    else:
        assert len(intermediate)>=2,values


def run(origin, chrome):
    if urlsplit(origin).hostname not in ("localhost","127.0.0.1"):
        raise ValueError("请在本地工作台运行")
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=chrome)
        for width in (1366,390):
            for motion in ("no-preference","reduce"):
                mobile=width<500
                page=browser.new_page(viewport={"width":width,"height":850},is_mobile=mobile,
                                      has_touch=mobile,reduced_motion=motion)
                page.goto(origin)
                feed=page.locator(".feed")
                expect(feed).to_have_attribute("data-sync","已同步")
                nav=page.locator(".sidebar")
                trigger=page.get_by_role("button",name="展开侧边栏",exact=True)
                transition(page,trigger,nav,"right",motion)
                recent=nav.locator(".sidebar-recent .recent-open")
                expect(recent.first).to_be_visible()
                selected=nav.locator('.sidebar-recent [aria-current="page"]')
                expect(selected).to_have_count(1)
                if recent.count()>1:
                    a,b=recent.nth(0).bounding_box(),recent.nth(1).bounding_box()
                    assert b["y"]-a["y"]-a["height"]>=5
                transition(page,nav.get_by_role("button",name="收起侧边栏"),nav,"right",motion)
                expect(nav).to_be_hidden()
                draft=page.locator(".composer textarea")
                draft.fill("留在输入框的草稿")
                position=feed.evaluate("e=>{e.scrollTop=Math.min(100,Math.max(0,e.scrollHeight-e.clientHeight));return e.scrollTop}")
                chat=page.locator(".chat-column")
                collapse=page.get_by_role("button",name="预览" if mobile else "关闭聊天框",exact=True)
                expand=page.get_by_role("button",name="返回对话" if mobile else "打开聊天框",exact=True)
                transition(page,collapse,chat,"right",motion)
                expect(chat).to_be_hidden()
                transition(page,expand,chat,"right",motion)
                expect(draft).to_have_value("留在输入框的草稿")
                assert abs(feed.evaluate("e=>e.scrollTop")-position)<2
                if not mobile:
                    history=page.locator(".history-drawer")
                    page.locator(".chat-bar").get_by_role("button",name="历史记录").click()
                    expect(history).to_be_visible()
                    transition(page,history.get_by_role("button",name="关闭历史记录"),history,"right",motion)
                    expect(history).to_be_hidden()
                    page.get_by_role("toolbar").get_by_role("button",name="代码").click()
                    tree=page.locator(".file-tree")
                    transition(page,tree.get_by_role("button",name="收起文件树"),tree,"right",motion)
                    transition(page,page.get_by_role("button",name="展开文件树"),tree,"right",motion)
                else:
                    trigger.click()
                    page.locator(".nav-backdrop").click(position={"x":width-10,"y":80})
                    expect(nav).to_be_hidden()
                if motion=="no-preference":
                    # 在展开尚未完成时收起，再立即重开；完成后只应留下一个可操作的导航栏。
                    trigger.click()
                    page.wait_for_timeout(65)
                    nav.get_by_role("button",name="收起侧边栏").evaluate("b=>b.click()")
                    page.wait_for_timeout(50)
                    trigger.evaluate("b=>b.click()")
                    expect(nav).to_be_visible()
                    page.wait_for_timeout(250)
                    assert abs(nav.bounding_box()["x"])<1
                    assert not nav.evaluate("el=>el.inert")
                assert page.evaluate("document.documentElement.scrollWidth===innerWidth")
                print(f"PASS {width}px {motion} · 侧栏、聊天、连续切换与阅读位置")
                page.close()
        browser.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--chrome")
    args=parser.parse_args()
    run(args.origin.rstrip("/"),args.chrome)
