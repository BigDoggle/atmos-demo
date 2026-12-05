"""在浏览器重放服务端的公开事件，覆盖实时、重连、历史和失败时的聊天布局。"""

import argparse
from datetime import datetime, timezone
from playwright.sync_api import expect, sync_playwright


def check(browser, origin, width, reduced=False):
    context = browser.new_context(viewport={"width": width, "height": 830},
                                  reduced_motion="reduce" if reduced else "no-preference")
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    timestamp = datetime.now(timezone.utc).isoformat()

    def message(i, author, kind, text):
        return dict(id=i, author=author, kind=kind, text=text, created_at=timestamp, run_id=2)

    rows = []
    state = dict(active=None, queue=[], version=0, previewVersion=0, activeTools=[])
    # 用同一批数据走首次快照、实时消息与刷新路径，避免依赖真实模型的响应速度。
    page.add_init_script("""window.EventSource = class extends EventTarget {
      constructor(){super(); window.testStream=this} close(){}
      emit(type,data){const event=new MessageEvent(type,{data:JSON.stringify(data)});
        if(type==='message') this.onmessage(event); else this.dispatchEvent(event)}
    }""")
    page.route("**/api/project", lambda route: route.fulfill(json=dict(
        messages=rows, execution=state, preview="", cursor=rows[-1]["id"] if rows else 0)))
    ask = message(1, "user", "message", "检查页面")
    page.route("**/api/messages", lambda route: route.fulfill(json=ask))

    def push(kind, payload):
        page.evaluate("([kind,data])=>window.testStream.emit(kind,data)", [kind, payload])

    page.goto(origin)
    expect(page.locator(".chat-empty")).to_be_visible()
    composer = page.get_by_label("共享留言")
    composer.fill(ask["text"])
    composer.press("Enter")
    expect(page.locator(".bubble")).to_have_text(ask["text"])
    rows.append(ask)
    state["active"] = dict(id=2, recipient="Alex", status="running")
    push("execution", state)
    working = page.locator(".agent-working")
    expect(working).to_have_text("Alex 正在思考")
    assert working.evaluate("el => getComputedStyle(el).animationName") == ("none" if reduced else "chat-arrive")
    page.evaluate("window.initialTurn = document.querySelector('.agent-turn')")
    for item in (message(2, "Alex", "status", "Alex 正在处理"),
                 message(3, "Alex", "narration", "我先看页面在**手机**上的渲染效果。"),
                 message(4, "Alex", "tool", "读取 V1 · src/App.tsx")):
        rows.append(item)
        push("message", item)
    assert page.evaluate("window.initialTurn === document.querySelector('.agent-turn')")
    expect(page.locator(".workflow-steps strong")).to_have_text("手机")
    state["activeTools"] = [dict(role="Alex", call_id="c1", label="检查版本预览")]
    push("execution", state)
    toggle = page.locator(".workflow-toggle").last
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(page.get_by_text("我先看页面在手机上的渲染效果。")).to_be_visible()
    expect(page.locator(".agent-working")).to_contain_text("检查版本预览")
    expect(page.locator(".agent-result")).to_have_count(0)
    user, avatar = page.locator(".bubble").bounding_box(), page.locator(".agent-identity .avatar").bounding_box()
    feed = page.locator(".feed").bounding_box()
    assert avatar["x"] < user["x"] and user["x"] + user["width"] > feed["x"] + feed["width"] - 26
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    toggle.press("Enter")
    expect(toggle).to_have_attribute("aria-expanded", "true")
    page.reload()
    expect(page.locator(".agent-working")).to_contain_text("检查版本预览")

    evidence = message(5, "Alex", "check", "V1 · mobile 浏览器检查通过 · 证据 #17")
    source_url = "https://example.org/ref_(demo)?q=1"
    search = {**message(6, "Alex", "web_search", "查询官方说明"),
              "sources": [{"title": "官方说明", "url": source_url}]}
    reply = message(7, "Alex", "reply", f"""## 检查结果

参考[说明]({source_url})，页面已通过**手机检查**。

1. 阅读 `layout.ts`
   - 调整间距
2. 打开预览

> 建议保留 ~~旧版~~ 新版布局。

```html
<b>**示例**</b>
```

| 页面 | DesktopPreviewViewport | MobilePreviewViewport | InteractionVerification |
| --- | --- | --- | --- |
| 首页 | 通过 | 通过 | 通过 |

来源 {source_url}，供核对。""")
    reply["version"] = 1
    rows.extend([evidence, search, reply])
    for item in (evidence, search, reply):
        push("message", item)
    expect(page.locator(".agent-result")).to_have_count(0)
    page.evaluate("""() => {
      window.motion = [];
      const fold = document.querySelector('.workflow .chat-fold');
      fold.addEventListener('transitionrun', e => {
        if (e.target === fold && e.propertyName === 'grid-template-rows') window.motion.push('closing');
      });
      document.addEventListener('animationstart', e => {
        if (e.animationName === 'answer-arrive') window.motion.push(fold.getBoundingClientRect().height);
      });
    }""")
    state.update(active=None, activeTools=[])
    push("execution", state)
    push("message", reply)  # SSE 重连可能重新收到最后一个消息 ID。
    result = page.locator(".agent-result")
    expect(result.get_by_role("heading", name="检查结果", level=2)).to_be_visible()
    expect(result.get_by_role("link", name="说明", exact=True)).to_have_attribute("href", source_url)
    expect(result.get_by_role("link", name="官方说明")).to_have_attribute("href", source_url)
    expect(result.locator("p").last).to_have_text("来源 官方说明，供核对。")
    expect(result.locator("strong")).to_have_text("手机检查")
    expect(result.locator("ol li ul li")).to_have_text("调整间距")
    expect(result.locator("li code")).to_have_text("layout.ts")
    expect(result.locator("blockquote del")).to_have_text("旧版")
    expect(result.locator("pre code")).to_have_text("<b>**示例**</b>")
    expect(result.get_by_role("table")).to_be_visible()
    expect(working).to_be_hidden()
    if reduced:
        assert page.evaluate("window.motion") == []
        assert result.evaluate("el => getComputedStyle(el).animationName") == "none"
    else:
        page.wait_for_function("window.motion.length >= 2")
        assert page.evaluate("window.motion[0] === 'closing' && window.motion[1] <= 1"), page.evaluate("window.motion")
    assert page.locator(".feed").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    if width == 390:
        assert result.locator(".markdown-table").evaluate("el => el.scrollWidth > el.clientWidth")
    expect(toggle).to_have_attribute("aria-expanded", "false")
    toggle.click()
    expect(page.locator(".search-sources").get_by_role("link", name="官方说明")).to_have_attribute("href", source_url)
    expect(page.get_by_role("link", name="查看检查截图")).to_have_attribute("href", "/api/checks/17/image")
    # Agent 交付和手动保存都使用回复正文的左右边界。
    push("message", {**message(70, "system", "version", "手动修改已保存为 V2"), "version": 2, "run_id": None})
    cards = page.locator(".chat-version")
    expect(cards).to_have_count(2)
    offsets = cards.evaluate_all("""cards => {
        const body = document.querySelector('.answer-content').getBoundingClientRect();
        return cards.map(card => {
            const rect = card.getBoundingClientRect();
            return [rect.left - body.left, rect.right - body.right];
        });
    }""")
    assert all(abs(offset) <= 1 for pair in offsets for offset in pair), offsets
    page.reload()
    expect(page.locator(".agent-result")).to_have_count(1)
    assert result.evaluate("el => getComputedStyle(el).animationName") == "none"
    # 新消息撑高时间线时贴底跟随；读者主动向上翻后留在原位置。
    feed = page.locator(".feed")
    push("message", message(80, "user", "message", "滚动检查\n" * 40))
    page.wait_for_function("""() => {
      const f = document.querySelector('.feed');
      return f.scrollTop > 100 && f.scrollHeight - f.clientHeight - f.scrollTop < 2;
    }""")
    # 同一帧上翻并收到新消息，故意不等待浏览器派发 scroll 事件。
    feed.evaluate("""(el, message) => {
        el.scrollTop = 0;
        testStream.emit('message', message);
    }""", message(81, "user", "message", "在另一台设备发送的新消息"))
    expect(page.locator(".bubble").last).to_have_text("在另一台设备发送的新消息")
    feed.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
    assert feed.evaluate("el => el.scrollTop") == 0
    if width > 500:
        feed.hover()
        assert not feed.evaluate("el => el.classList.contains('scrolling')")
        page.mouse.wheel(0, 180)
        expect(page.locator(".feed.scrolling")).to_have_count(1)
        assert feed.evaluate("el => getComputedStyle(el,'::-webkit-scrollbar-button').display") == "none"
        expect(page.locator(".feed.scrolling")).to_have_count(0)
    feed.evaluate("el => el.scrollTop = el.scrollHeight")
    push("message", message(82, "user", "message", "回到底部后继续跟随\n" * 8))
    expect(page.locator(".bubble").last).to_contain_text("回到底部后继续跟随")
    page.wait_for_function("""() => {
        const f = document.querySelector('.feed');
        return f.scrollHeight - f.clientHeight - f.scrollTop < 2;
    }""")
    # 上一版会在验收失败之前写入回复。加载老历史时也不能把它显示成最终交付。
    rows.append(message(8, "Alex", "error", "手机检查未通过"))
    state["active"] = dict(id=2, recipient="Alex", status="failed")
    page.reload()
    expect(page.locator(".agent-result")).to_have_count(0)
    expect(page.locator(".agent-failure")).to_have_text("手机检查未通过")
    expect(page.get_by_role("button", name="继续这轮")).to_be_visible()
    if width == 1280:
        # 成员结束工作、负责人交付可能落在同一帧；跨角色也要等本轮流程收起。
        rows[:] = rows[:4]
        state["active"]["status"] = "running"
        page.reload()
        expect(page.locator(".workflow-steps strong")).to_be_visible()
        state["active"] = None
        final = message(9, "Mike", "reply", "**已验收**，见[项目文档](https://example.org/guide)。")
        rows.append(final)
        page.evaluate("""([state, reply]) => {
          document.addEventListener('animationstart', e => {
            if (e.animationName === 'answer-arrive')
              window.previousHeight = document.querySelector('[data-author=Alex] .workflow .chat-fold').getBoundingClientRect().height;
          });
          testStream.emit('execution', state);
          testStream.emit('message', reply);
        }""", [state, final])
        expect(page.locator('[data-author="Mike"] strong')).to_have_text("已验收")
        page.wait_for_function("window.previousHeight !== undefined")
        assert page.evaluate("window.previousHeight") <= 1
        expect(result.get_by_role("link", name="项目文档")).to_have_attribute("href", "https://example.org/guide")
        page.route("**/assets/MessageMarkdown-*.js", lambda route: route.abort())
        page.reload()
        expect(result).to_have_text(final["text"])
        expect(composer).to_be_editable()
    assert not errors, errors
    context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbench")
    parser.add_argument("--chrome")
    args = parser.parse_args()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chrome)
        for width in (1280, 390):
            check(browser, args.workbench, width)
        check(browser, args.workbench, 390, reduced=True)
        browser.close()
    print("PASS 桌面与手机发送、思考、流程收起、Markdown 排版、引用、移动横滚、减少动态效果和历史恢复")
