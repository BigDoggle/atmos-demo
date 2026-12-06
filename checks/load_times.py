"""用桌面 Chrome 成对测量冷、热访问。预览以作品可交互或空状态可见为准。"""

import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from playwright.async_api import async_playwright


# 观察器在页面脚本前安装。跨域 iframe 用自己的时钟记下 DOM 更新，再换算到主导航。
OBSERVE = """
(() => {
  const marks = window.atomsVisit = {};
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
      if (marks.chat === undefined && [...document.querySelectorAll('.feed .bubble, .chat-empty')].some(visible))
        marks.chat = performance.now();
      if (marks.preview === undefined && [...document.querySelectorAll('.preview-empty, .preview-stage iframe[tabindex="0"]')].some(visible))
        marks.preview = performance.now();
      if ([marks.frame, marks.chat, marks.preview].some(x => x === undefined)) requestAnimationFrame(paint);
    }
    requestAnimationFrame(paint);
  }
})();
"""


async def measure(page, origin):
    await page.goto(origin, wait_until="commit")
    composer = page.get_by_role("textbox", name="共享留言")

    async def type_character():
        # 真正的键盘事件，避免在尚未出现的输入框上直接改 DOM。
        await composer.press("a")

    await type_character()
    await page.wait_for_function("() => window.atomsVisit.preview !== undefined && window.atomsVisit.chat !== undefined")
    assert await composer.input_value() == "a", "工作台接管后草稿丢失"
    await page.wait_for_function("""() => window.atomsVisit.chat !== undefined &&
        performance.getEntriesByName('first-contentful-paint').length > 0""")
    result = await page.evaluate("""() => {
      const {frame, input, chat, preview} = window.atomsVisit;
      const fcp = performance.getEntriesByName('first-contentful-paint')[0].startTime;
      return {ttfb:performance.getEntriesByType('navigation')[0].responseStart, fcp,
              frame:Math.max(frame, fcp), input:Math.max(input, fcp), chat:Math.max(chat, fcp), preview:Math.max(preview, fcp)};
    }""")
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
