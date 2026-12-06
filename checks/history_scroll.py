"""在已有长对话与版本的本地工作台测量实际滚动轨迹，全程只读。"""
import argparse
from urllib.parse import urlsplit
from playwright.sync_api import expect, sync_playwright


def run(origin, chrome):
    if urlsplit(origin).hostname not in ("localhost", "127.0.0.1"):
        raise ValueError("请提供长对话联调环境的本地地址")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chrome)
        for motion in ("no-preference", "reduce"):
            page = browser.new_page(viewport={"width":1366, "height":850}, reduced_motion=motion)
            page.goto(origin)
            feed = page.locator(".feed")
            expect(feed).to_have_attribute("data-sync","已同步")
            version = min(r["id"] for r in page.request.get(origin+"/api/versions").json() if r["status"]=="built")
            feed.evaluate("e=>e.scrollTop=e.scrollHeight")
            page.locator(".chat-bar").get_by_role("button",name="历史记录").click()
            row = page.locator(f'.history-card[data-version="{version}"] .history-select')
            row.scroll_into_view_if_needed()
            # 用浏览器逐帧采样，区分平滑滚动、直接跳转与仅更改选中状态。
            feed.evaluate("""feed => {
                window.trace=[];
                const sample=()=>{
                    window.trace.push(feed.scrollTop);
                    window.frame=requestAnimationFrame(sample);
                };
                sample();
            }""")
            row.click()
            expect(page.get_by_role("dialog",name="历史记录")).to_have_count(0,timeout=30000)
            expect(page.locator(f'[data-chat-version="{version}"]').first).to_be_in_viewport(timeout=10000)
            page.wait_for_timeout(200)
            positions = feed.evaluate("()=>{cancelAnimationFrame(window.frame);return window.trace;}")
            start,stop = max(positions),positions[-1]
            assert start-stop>300,(start,stop)
            middle = {p for p in positions if stop+2 < p < start-2}
            if motion=="no-preference":
                assert len(middle)>=3,(start,stop,middle)
            else:
                assert len(middle)<=1,(start,stop,middle)
            print(f"PASS {motion} · V{version} · {start:g} → {stop:g}px · {len(middle)} 个中间位置")
            page.close()
        browser.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--chrome")
    args=parser.parse_args()
    run(args.origin.rstrip("/"),args.chrome)
