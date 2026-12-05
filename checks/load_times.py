"""用桌面 Chrome 成对测量冷、热访问。输入保留为本地草稿，点击只改变预览内的计数。"""

import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from playwright.async_api import async_playwright


# 观察器在页面脚本前安装。跨域 iframe 用自己的时钟记下 DOM 更新，再换算到主导航。
OBSERVE = """
(() => {
  const marks = window.atmosVisit = {};
  if (window === top) {
    addEventListener('input', e => {
      if (e.isTrusted && e.target.matches('.composer textarea') && e.target.value === 'a')
        marks.input = performance.now();
    }, true);
    const visible = el => {
      if (!el) return false;
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < innerHeight;
    };
    function paint() {
      if (marks.frame === undefined && visible(document.querySelector('.chat-bar')) &&
          visible(document.querySelector('.workspace-bar'))) marks.frame = performance.now();
      if (marks.chat === undefined && [...document.querySelectorAll('.feed .bubble')].some(visible))
        marks.chat = performance.now();
      if (marks.frame === undefined || marks.chat === undefined) requestAnimationFrame(paint);
    }
    requestAnimationFrame(paint);
  } else {
    const updates = new MutationObserver(() => {
      if (document.querySelector('output')?.textContent === '01') {
        marks.preview = performance.timeOrigin + performance.now();
        updates.disconnect();
      }
    });
    updates.observe(document, {childList:true, characterData:true, subtree:true});
  }
})();
"""


async def measure(page, origin):
    await page.goto(origin, wait_until="commit")
    composer = page.get_by_role("textbox", name="共享留言")
    counter = page.frame_locator("iframe")

    async def type_character():
        # 真正的键盘事件，避免在尚未出现的输入框上直接改 DOM。
        await composer.press("a")

    async def increment():
        await counter.get_by_role("button", name="增加一次").click()
        await counter.get_by_text("01", exact=True).wait_for()

    await asyncio.gather(type_character(), increment(), page.locator(".feed .bubble").last.wait_for())
    assert await composer.input_value() == "a", "工作台接管后草稿丢失"
    await page.wait_for_function("""() => window.atmosVisit.chat !== undefined &&
        performance.getEntriesByName('first-contentful-paint').length > 0""")
    result = await page.evaluate("""() => {
      const {frame, input, chat} = window.atmosVisit;
      const fcp = performance.getEntriesByName('first-contentful-paint')[0].startTime;
      return {ttfb:performance.getEntriesByType('navigation')[0].responseStart, fcp,
              frame:Math.max(frame, fcp), input:Math.max(input, fcp), chat:Math.max(chat, fcp)};
    }""")
    child = await (await page.locator("iframe").element_handle()).content_frame()
    click_time = await child.evaluate("window.atmosVisit.preview")
    result["preview"] = click_time - await page.evaluate("performance.timeOrigin")
    return {name: round(value) for name, value in result.items()}


async def run(args):
    report = {"url": args.url, "utc": datetime.now(timezone.utc).isoformat(), "unit": "ms",
              "viewport": "1440x900", "samples": []}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as playwright:
        for pair in range(1, args.pairs + 1):
            browser = await playwright.chromium.launch(executable_path=args.chrome)
            try:
                report["browser"] = browser.version
                context = await browser.new_context(viewport={"width": 1440, "height": 900})
                await context.add_init_script(OBSERVE)
                page = await context.new_page()
                page.set_default_timeout(90000)
                for kind in ("cold", "warm"):
                    if kind == "warm":
                        await page.goto("about:blank")
                    sample = {"pair": pair, "kind": kind}
                    try:
                        sample.update(await measure(page, args.url))
                    except Exception as error:
                        sample["error"] = str(error)
                    report["samples"].append(sample)
                    print(sample, flush=True)
                    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
                    if "error" in sample:
                        raise RuntimeError("本次测量未完成，详见原始记录")
            finally:
                await browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--chrome")
    parser.add_argument("--pairs", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    asyncio.run(run(parser.parse_args()))
