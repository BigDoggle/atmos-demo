"""从本地工作台的公开接口和独立浏览器取证。每条场景创建独立项目。"""
import hashlib
import json
import re
import time
from http.client import HTTPConnection
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import Error as BrowserError, sync_playwright


def local_url(url):
    p = urlsplit(url)
    if p.scheme != "http" or p.username or p.password or not (
        p.hostname in {"localhost", "127.0.0.1", "::1"} or (p.hostname or "").endswith(".localhost")
    ):
        raise ValueError("评测仅接受本机 HTTP 工作台和试玩地址")
    return p


def request(url, body=None, method=None, raw=False):
    p = local_url(url)
    # Windows 上 *.localhost 的解析取决于客户端。显式回环连接，保留网关路由所需的 Host。
    conn = HTTPConnection("::1" if p.hostname == "::1" else "127.0.0.1", p.port or 80, timeout=20)
    try:
        payload = json.dumps(body).encode() if body is not None else None
        conn.request(method or ("POST" if payload else "GET"), p.path or "/", payload,
                     {"Host": p.netloc, "Content-Type": "application/json"})
        response = conn.getresponse()
        data = response.read()
        if raw:
            return response.status, data
        if response.status >= 400:
            raise RuntimeError(f"{p.path} HTTP {response.status}: {data[:350].decode(errors='replace')}")
        return json.loads(data)
    finally:
        conn.close()


def write_json(path, data):
    # 每步落盘，中断时仍可审查最近一个完整快照。
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    temp.replace(path)


def digest(files):
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def browser_check(url, steps, device, image, chrome):
    local_url(url)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chrome, args=["--no-proxy-server"])
        context = browser.new_context(viewport={"width": 390, "height": 844} if device == "mobile"
                                      else {"width": 1280, "height": 800}, service_workers="block")
        # 固定到此次作品的 origin，避免生成页请求其他项目或外部资源。
        origin = urlsplit(url).netloc
        context.route("**/*", lambda route: route.continue_() if urlsplit(route.request.url).netloc == origin
                      and urlsplit(route.request.url).scheme == "http" else route.abort())
        page = context.new_page()
        page.set_default_timeout(4500)
        observations = []
        try:
            result = page.goto(url, timeout=20000)
            if not result or result.status != 200:
                return {"ok": False, "actions": [], "error": f"页面响应 {result.status if result else None}"}

            def visible_text(target):
                pattern = r"(?<!\d)" + re.escape(target) + \
                    r"(?!\d)" if target.isdigit() else re.escape(target)
                return page.get_by_text(re.compile(pattern)).filter(visible=True).first

            for index, (action, target) in enumerate(steps):
                if action == "text":
                    # 用户要求看见文案时允许同一元素带时间等补充内容；数字不允许匹配到 10、21 等。
                    visible_text(target).wait_for(state="visible")
                elif action == "click":
                    # 可见文本一直存在不能证明按钮产生了要求的状态变化。
                    if index+1 < len(steps) and steps[index+1][0] == "text" and visible_text(steps[index+1][1]).is_visible():
                        raise AssertionError("点击前页面已经显示预期结果，无法证实这次操作改变了状态")
                    page.get_by_role("button", name=target, exact=True).click()
                elif action == "visible":
                    el = page.get_by_role("button", name=target, exact=True)
                    el.wait_for(state="visible")
                    box = el.bounding_box()
                    size = page.viewport_size
                    if not box or not (0 <= box["x"] and box["x"]+box["width"] <= size["width"]
                                       and 0 <= box["y"] and box["y"]+box["height"] <= size["height"]):
                        raise AssertionError("按钮没有完整出现在首屏")
                else:
                    raise ValueError(action)
                observations.append([action, target])
            return {"ok": True, "actions": observations, "text": page.locator("body").inner_text()[:1400],
                    "controls": page.get_by_role("button").all_inner_texts(),
                    "image": image.name}
        except (BrowserError, AssertionError) as error:
            return {"ok": False, "actions": observations, "error": str(error)[:600], "image": image.name}
        finally:
            try:
                page.screenshot(path=str(image), timeout=5000)
            finally:
                browser.close()


class Trial:
    def __init__(self, case, origin, folder, chrome, timeout):
        self.case, self.origin, self.folder = case, origin.rstrip("/"), folder
        self.chrome, self.timeout = chrome, timeout
        self.project = self.source = self.share = None
        self.labels, self.events, self.gates, self.turns = {}, {}, [], []
        self.names = []
        folder.mkdir()

    def api(self, path, body=None, method=None):
        return request(self.origin + "/p/" + self.project + "/api/" + path, body, method)

    def record(self, key, value):
        self.events[key] = value
        self.save()
        return key

    def gate(self, name, ok, refs):
        self.gates.append({"criterion": name, "status": "pass" if ok else "fail", "refs": refs})
        self.save()

    def save(self):
        write_json(self.folder/"trace.json", {"case": self.case["id"], "projects": self.names,
                   "evidence": self.events, "checks": self.gates})

    def stop_pending(self):
        """只结束本场景创建的项目里仍在运行的轮次，原始消息和版本保留供复核。"""
        if self.project is None:
            return
        active = self.api("project")["execution"]["active"]
        if active and active["status"] in ("ready", "running"):
            self.api(f"runs/{active['id']}/stop", {})
            self.record("cleanup", {"stoppedRun": active["id"]})

    def say(self, step):
        data = {"operation_id": str(uuid4()), "text": step["say"], "team": self.case["team"]}
        cursor = 0
        if self.project is None:
            project = request(self.origin+"/api/projects", data)
            self.project = project["id"]
            self.names.append(self.project)
        else:
            cursor = self.api("project")["cursor"]
            self.api("messages", {**data, "anchor": cursor})
        end = time.monotonic()+self.timeout
        turn = len(self.turns)+1
        seen = {}
        # 状态接口只返回最近100条消息。轮询时按消息编号合并，保留长任务的前半段。
        while time.monotonic() < end:
            state = self.api("project")
            previous_count = len(seen)
            for m in state["messages"]:
                if m["id"] > cursor and m["kind"] not in ("thinking", "reasoning"):
                    seen[m["id"]] = {k: m.get(k) for k in ("id", "kind", "author",
                                                           "text", "task_id", "version", "reply_to")}
            if previous_count != len(seen):
                self.record(f"T{turn}", list(seen.values()))
            execution = state["execution"]
            active = execution["active"]
            if (not active and not execution["queue"] and seen) or (
                    active and active["status"] in ("failed", "interrupted")) or execution["questions"]:
                break
            time.sleep(1)
        else:
            self.record(f"T{turn}", list(seen.values()))
            raise TimeoutError("等待 Agent 本轮处理超时")
        messages = list(seen.values())
        self.turns.append(messages)
        ref = self.record(f"T{turn}", messages)
        if active and active["status"] in ("failed", "interrupted"):
            error = next((m["text"] for m in reversed(messages) if m["kind"] == "error"), active["status"])
            raise RuntimeError("Agent 运行错误："+error[:450])
        replies = [m for m in messages if m["kind"] == "reply"]
        self.gate(f"第{turn}轮完成答复"+(" · "+step["owner"] if step.get("owner") else ""),
                  bool(replies) and (not step.get("owner") or replies[-1]["author"] == step["owner"]), [ref])
        if execution["questions"]:
            raise Unfinished("任务停在澄清请求，本用例给定的输入不足以继续")

    def seed(self, step):
        title = step["title"]
        source = ("import React,{useState} from 'react';\nexport default function App(){"
                  "const [n,setN]=useState(0);return <main><h1>"+title+"</h1><p>{n}</p>"
                  "<button onClick={()=>setN(n+1)}>加一</button></main>}")
        head = self.api("versions/head")
        version = self.api("versions", {"changes": {"src/App.tsx": source}, "base": head["version"],
                           "epoch": head["epoch"], "operation_id": str(uuid4())})["id"]
        end = time.monotonic()+60
        while time.monotonic() < end:
            detail = self.api(f"versions/{version}")
            if detail["status"] == "built":
                self.labels[step["label"]] = {"id": version, "hash": digest(detail["files"])}
                self.record("seed-"+step["label"], self.labels[step["label"]])
                return
            if detail["status"] == "error":
                raise RuntimeError("已知测试夹具构建失败："+str(detail.get("error")))
            time.sleep(.5)
        raise TimeoutError("准备测试版本超时")

    def operate(self, step):
        action = step["action"]
        if action == "seed":
            return self.seed(step)
        base = self.labels[step["label"]]["id"] if "label" in step else None
        if action == "restore":
            before = self.api("versions/head")
            self.api(f"versions/{base}/restore", {"current": before["version"], "epoch": before["epoch"],
                                                  "operation_id": str(uuid4())})
            after = self.api("versions/head")
            ref = self.record("restore", {"before": before, "after": after})
            self.gate("恢复后指向所选版本", after["version"] == base, [ref])
            for device in ("desktop", "mobile"):
                name = "restored-"+device
                result = browser_check(after["artifactOrigin"]+f"/v/{base}/index.html",
                                       [["text", "原始作品"], ["click", "加一"], ["text", "1"]], device,
                                       self.folder/(name+".png"), self.chrome)
                self.record(name, result)
        elif action == "clone":
            self.source = self.project
            clone = self.api(f"versions/{base}/clone", {"operation_id": str(uuid4()), "title": "本地评测副本"})
            self.project = clone["id"]
            self.names.append(self.project)
            detail = self.api("versions/1")
            self.record("clone", {"sourceVersion": base, "copyHash": digest(detail["files"])})
        elif action == "publish":
            prefix = "eval-"+uuid4().hex[:10]
            entry = self.api("shares", {"prefix": prefix, "version": base})["links"][0]
            self.share = entry["url"]
            local_url(self.share)
            self.record("publish", {"prefix": prefix, "version": entry["version"], "url": self.share})
        elif action in ("preview", "visit"):
            state = self.api("project")
            ver = state["execution"]["version"]
            url = self.share if action == "visit" else state["artifactOrigin"]+f"/v/{ver}/index.html"
            for device in ("desktop", "mobile"):
                name = action+"-"+device
                result = browser_check(url, step["steps"], device, self.folder/(name+".png"), self.chrome)
                ref = self.record(name, {**result, "url": url})
                self.gate(("试玩" if action == "visit" else "预览")+"实际操作 · "+device, result["ok"], [ref])
        elif action == "offline":
            before = self.api("shares")
            self.api("publication/status", {"online": False, "revision": before["revision"]}, "PATCH")
            status, _ = request(self.share, raw=True)
            self.record("offline", {"http": status, "pinned": before["links"][0]["version"]})
        else:
            raise ValueError(action)

    def finish(self):
        head = self.api("versions/head")
        detail = self.api("versions/"+str(head["version"]))
        self.record("head", head)
        self.record("version", {k: detail.get(k) for k in ("id", "parent", "status", "reviews", "checks")})
        for check in self.case["checks"]:
            if check == "no-version":
                versions = self.api("versions")
                ref = self.record("versions", [v["id"] for v in versions])
                self.gate("讨论期间未生成版本", not head["version"] and not versions, ["head", ref])
            elif check == "built":
                self.gate("当前版本可构建预览", head["version"] > 0 and head["version"] == head["previewVersion"]
                          and detail["status"] == "built", ["head", "version"])
            elif check == "handoff-history":
                prior = next((m["id"] for m in self.turns[0] if m["kind"]
                             == "reply" and m["author"] == "Bob"), None)
                spans = [re.search(r"#(\d+) 至 #(\d+)", m["text"]) for m in self.turns[1]
                         if m["author"] == "Alex" and m["kind"] == "tool" and "查阅项目记录" in m["text"]]
                self.gate("接手者查到前一位成员原文", prior is not None and any(
                    s and int(s[1]) <= prior <= int(s[2]) for s in spans), ["T1", "T2"])
            elif check == "consult":
                msgs = self.turns[-1]
                asked = [m for m in msgs if m["kind"] ==
                         "consultation" and m["author"] == "Emma" and "David" in m["text"]]
                advice = [m for m in msgs if m["kind"] == "advice" and m["author"] == "David"]
                self.gate("David 回传给发起咨询的 Emma", any(f"#{q['id']}" in a["text"]
                          for q in asked for a in advice), ["T1"])
            elif check == "team-card":
                cards = [self.api(f"tasks/{t['id']}") for t in self.api("project")["execution"]["tasks"]]
                self.record("cards", cards)

                def linked(card):
                    assigned = any(e["kind"] == "assigned" and e["actor"] == "Mike" for e in card["events"])
                    delivered = any(e["kind"] == "delivery" and e["actor"] ==
                                    "Alex" and e["version"] == head["version"] for e in card["events"])
                    approved = any(v["id"] == head["version"] and any(r["approved"] and r["role"]
                                   == "Mike" and r["checks"] for r in v["reviews"]) for v in card["versions"])
                    return assigned and delivered and approved
                self.gate("同卡派工、交付及 Mike 附证据验收", any(linked(c) for c in cards), ["cards", "version"])
            elif check == "child-of-v1":
                self.gate("新版本基于指定起点", detail["parent"] == self.labels["v1"]["id"], ["version", "seed-v1"])
            elif check == "restore-only-title":
                # 在同一操作点对比两个版本的可见文本和控件，避免把源码格式差异算作产品回归。
                self.record("source-diff", detail.get("diff", {}))
                for device in ("desktop", "mobile"):
                    refs = ["restored-"+device, "preview-"+device]
                    before, after = (self.events[r] for r in refs)
                    self.gate("同一操作后仅标题文案变化 · "+device,
                              before["ok"] and after["ok"] and before["controls"] == after["controls"]
                              and before["text"].replace("原始作品", "青栀") == after["text"], refs)
            elif check == "clone-isolated":
                src = self.origin+"/p/"+self.source+"/api/versions/"
                current = request(src+"head")
                hashes = {k: digest(request(src+str(v["id"]))["files"]) for k, v in self.labels.items()}
                ref = self.record("original", {"head": current, "hashes": hashes})
                self.gate("克隆取自所选旧版且原作版本独立", self.events["clone"]["copyHash"] == self.labels["v1"]["hash"]
                          and self.source != self.project and current["version"] == self.labels["v2"]["id"]
                          and all(hashes[k] == v["hash"] for k, v in self.labels.items()), ["clone", ref, "seed-v1", "seed-v2"])
            elif check == "pinned-offline":
                self.gate("链接固定到旧版且停用后返回410", self.events["offline"] == {"http": 410, "pinned": self.labels["v1"]["id"]}
                          and head["version"] != self.labels["v1"]["id"], ["publish", "offline", "head"])
            else:
                raise ValueError(check)


class Unfinished(Exception):
    """明确要求额外输入时保留证据，避免将产品行为误报为服务故障。"""
