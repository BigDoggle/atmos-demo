"""用本地已有对话检查成员头像、点名编辑和工具栏动效。测试发送仅在浏览器内回显。"""

import argparse
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


NAMES = ["Mike", "Emma", "Bob", "Alex", "David", "Iris", "Sarah", "Adrian"]


def portraits(locator):
    return dict(locator.evaluate_all("""nodes => nodes.map(e => [e.dataset.member,
      [getComputedStyle(e).backgroundImage, getComputedStyle(e).backgroundPosition]])"""))


def check_ime(page, editor, evidence, width):
    ime = page.context.new_cdp_session(page)
    badges = page.locator(".mention-mirror .member-mention")
    editor.fill("@")
    page.get_by_role("option", name="Mike 团队负责人").click()
    before = badges.screenshot()
    for pinyin in ("n", "ni'h"):
        # 走 Chromium 的原生组词路径；直接插入已确认中文不会触发 compositionstart。
        ime.send("Input.imeSetComposition", dict(text=pinyin, selectionStart=len(pinyin), selectionEnd=len(pinyin)))
        expect(editor).to_have_value("@Mike " + pinyin)
        expect(badges).to_be_visible()
        assert badges.screenshot() == before
    editor.screenshot(path=evidence / f"ime-{width}.png")
    ime.send("Input.insertText", dict(text="你好"))
    expect(editor).to_have_value("@Mike 你好")
    assert badges.screenshot() == before
    page.keyboard.insert_text("1234")
    expect(editor).to_have_value("@Mike 你好1234")

    # 在两个已有标签之间紧贴名字组词，取消后也应保留原草稿。
    editor.fill("@Mike你好 @Alex")
    editor.evaluate("e => e.setSelectionRange(5, 5)")
    ime.send("Input.imeSetComposition", dict(text="ni", selectionStart=2, selectionEnd=2))
    expect(editor).to_have_value("@Mikeni你好 @Alex")
    expect(badges).to_have_text(["@Mike", "@Alex"])
    ime.send("Input.imeSetComposition", dict(text="", selectionStart=0, selectionEnd=0))
    expect(editor).to_have_value("@Mike你好 @Alex")
    expect(badges).to_have_text(["@Mike", "@Alex"])
    ime.detach()


def verify(browser, args, mobile):
    width, height = (390, 844) if mobile else (1366, 850)
    context = browser.new_context(viewport=dict(width=width, height=height), is_mobile=mobile, has_touch=mobile)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    outgoing = []

    def echo(route):
        message = route.request.post_data_json["text"]
        outgoing.append(message)
        route.fulfill(json=dict(id=999999, author="user", kind="message", text=message,
                                created_at="2026-12-05T08:00:00Z"))

    page.route("**/api/messages", echo)
    page.goto(args.origin)
    expect(page.locator(".agent-identity .avatar").last).to_be_visible()
    page.evaluate("document.fonts.ready")
    editor = page.get_by_role("textbox", name="共享留言")
    editor.fill("请核对按钮文案。")
    editor.evaluate("(e) => e.setSelectionRange(1, 1)")
    page.keyboard.insert_text("@")
    picker = page.get_by_role("listbox", name="提及成员")
    choices = portraits(picker.locator(".avatar"))
    assert list(choices) == NAMES and len({pos for _, pos in choices.values()}) == 8
    urls = {url for url, _ in choices.values()}
    assert len(urls) == 1 and "team-portraits" in next(iter(urls))
    panel = page.locator(".mention-list").bounding_box()
    assert panel["width"] >= 205 * 1.3 and panel["x"] + panel["width"] <= width
    assert panel["y"] >= 0 and panel["y"] + panel["height"] < editor.bounding_box()["y"]
    expect(picker).to_have_css("scrollbar-width", "none")
    editor.press("ArrowUp")
    expect(picker.get_by_role("option", selected=True)).to_contain_text("Adrian")
    assert picker.evaluate("e => e.scrollTop > 0")
    editor.press("ArrowDown")
    expect(picker.get_by_role("option", selected=True)).to_contain_text("Mike")
    page.screenshot(path=args.evidence / f"picker-{width}.png")
    picker.get_by_role("option", name="Alex 工程师").click()
    expect(editor).to_have_value("请@Alex 核对按钮文案。")
    badge = page.locator(".mention-mirror .member-mention")
    expect(badge).to_have_text("@Alex")
    expect(badge).to_have_css("font-size", "13px")
    expect(badge).to_have_css("border-width", "0px")
    expect(badge).to_have_css("box-shadow", "none")
    expect(editor).to_have_css("font-size", "16px")
    page.keyboard.insert_text("帮忙")
    expect(editor).to_have_value("请@Alex 帮忙核对按钮文案。")
    page.screenshot(path=args.evidence / f"chat-{width}.png")
    editor.press("Enter")
    sent = page.locator(".bubble").last
    expect(sent).to_have_text("请@Alex 帮忙核对按钮文案。")
    expect(sent.locator(".member-mention")).to_have_text("@Alex")
    assert outgoing == ["请@Alex 帮忙核对按钮文案。"]
    editor.fill("mail@Alex.com @Alexander 和 @Iris，交给@Bob。")
    expect(page.locator(".mention-mirror .member-mention")).to_have_text(["@Iris", "@Bob"])
    editor.fill("@A")
    editor.press("ArrowDown")
    editor.press("Enter")
    expect(editor).to_have_value("@Adrian ")
    assert len(outgoing) == 1
    check_ime(page, editor, args.evidence, width)
    assert len(outgoing) == 1
    editor.fill("给@Alex 核对按钮文案。\n" * 18)
    editor.evaluate("e => e.scrollTop = e.scrollHeight")
    page.wait_for_function("""() => {
      const editor=document.querySelector('.composer textarea'), mirror=document.querySelector('.mention-mirror');
      const offset=editor.getBoundingClientRect().top-mirror.getBoundingClientRect().top;
      return editor.scrollTop > 0 && Math.abs(editor.scrollTop-offset) < 1;
    }""")
    editor.fill("")

    chat = portraits(page.locator(".agent-identity .avatar"))
    assert chat and all(choices[name] == portrait for name, portrait in chat.items())
    if mobile:
        page.get_by_role("button", name="预览", exact=True).click()
    page.get_by_role("button", name="团队成员").click()
    roster = page.locator(".popover.members")
    expect(roster).to_be_visible()
    assert portraits(roster.locator(".avatar")) == choices
    bounds = roster.bounding_box()
    assert bounds["x"] >= 0 and bounds["x"] + bounds["width"] <= width
    assert roster.evaluate("e => e.scrollHeight <= e.clientHeight + 1")
    page.screenshot(path=args.evidence / f"members-{width}.png")
    page.get_by_role("button", name="团队成员").click()

    toolbar = page.get_by_role("toolbar", name="工作区工具")
    for name in ("代码", "素材", "概览", "预览"):
        button = toolbar.get_by_role("button", name=name)
        path = button.evaluate("""target => new Promise(resolve => {
          const highlight=target.parentNode.querySelector('.tool-highlight'), samples=[];
          const start=performance.now();
          function sample() {
            samples.push(highlight.getBoundingClientRect().left);
            if (performance.now()-start<420) requestAnimationFrame(sample);
            else resolve(samples);
          }
          sample(); target.click();
        })""")
        assert any(min(path[0], path[-1])+0.5 < x < max(path[0], path[-1])-0.5 for x in path), path
        end = toolbar.locator(".tool-highlight").bounding_box()
        target = button.bounding_box()
        assert abs(end["x"] - target["x"]) <= 1 and abs(end["width"] - target["width"]) <= 1
    page.emulate_media(reduced_motion="reduce")
    expect(toolbar.locator(".tool-highlight")).to_have_css("transition-duration", "0s")
    assert not errors, errors
    context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--chrome")
    parser.add_argument("--evidence", type=Path, default=Path("artifacts/workbench-avatars"))
    args = parser.parse_args()
    args.evidence.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chrome)
        for mobile in (False, True):
            verify(browser, args, mobile)
        browser.close()
    print("PASS 桌面、手机的八位成员头像、光标点名、发送回显、四个标签滑动及减少动态效果")
