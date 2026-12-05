import asyncio
import json
import os
import re
import sqlite3
import time
from contextlib import asynccontextmanager, closing
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen
from urllib.parse import urlsplit
from uuid import UUID, uuid4
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
import work
import lifecycle
import versions
from pydantic import BaseModel, Field, field_validator


DATABASE = Path(os.getenv("DATABASE_PATH", "/data/workbench.sqlite3"))
APP_ORIGIN = os.getenv("WORKBENCH_ORIGIN", "http://localhost:18080")
PREVIEW_ORIGIN = os.getenv("PREVIEW_ORIGIN", "http://localhost:18081")
AGENT_URL = os.getenv("AGENT_URL", "http://agent:3001")


def connect():
    connection = sqlite3.connect(DATABASE, timeout=5)
    connection.row_factory = sqlite3.Row
    return connection


@asynccontextmanager
async def lifespan(_app: FastAPI):
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect()) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("""CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            operation_id TEXT NOT NULL UNIQUE,
            text TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        )""")
        work.initialize(db)
        for row in db.execute("SELECT id FROM runs WHERE status='running'").fetchall():
            work.interrupt(db, row[0])
        db.commit()
    yield


app = FastAPI(title="Atmos Workbench", lifespan=lifespan, docs_url=None, redoc_url=None)


class NewMessage(BaseModel):
    operation_id: UUID
    text: str = Field(min_length=1, max_length=2000)
    team: bool = True
    anchor: int = Field(default=0, ge=0)

    @field_validator("text")
    @classmethod
    def reject_blank(cls, value: str):
        if not value.strip():
            raise ValueError("请输入内容")
        return value.strip()


@app.get("/api/health")
def health():
    with closing(connect()) as db:
        db.execute("SELECT 1 FROM messages LIMIT 1").fetchall()
    return {"status": "ok", "storage": "sqlite", "revision": os.getenv("DEPLOY_REVISION", "local")}


@app.get("/api/runtime")
def runtime():
    try:
        with urlopen(f"{AGENT_URL}/health", timeout=3) as response:
            return json.load(response)
    except (OSError, URLError, ValueError) as error:
        raise HTTPException(503, "Agent 运行时尚未就绪") from error


@app.get("/api/project")
def project():
    with closing(connect()) as db:
        db.execute("BEGIN")
        rows = db.execute(f"SELECT {work.PUBLIC} FROM messages ORDER BY id DESC LIMIT 100").fetchall()
        return {"messages": [work.public_message(row) for row in reversed(rows)], "cursor": rows[0]["id"] if rows else 0,
                "preview": PREVIEW_ORIGIN, "execution": work.state(db)}


@app.post("/api/messages")
def add_message(message: NewMessage, request: Request):
    origin = request.headers.get("origin")
    if origin and origin != APP_ORIGIN:
        raise HTTPException(403, "来源与工作台不匹配")
    # 同一次发送可在网络中断后重试，提交和事件共用同一条 SQLite 记录。
    with closing(connect()) as db, db:
        return work.enqueue(db, str(message.operation_id), message.text, message.team, message.anchor)


@app.post("/api/runs/{run}/{decision}")
def recover(run: int, decision: str, request: Request):
    if request.headers.get("origin") not in (None, APP_ORIGIN):
        raise HTTPException(403, "来源与工作台不匹配")
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if decision=="stop":
            tools = db.execute("SELECT role,label FROM active_tools WHERE run_id=? ORDER BY rowid",(run,)).fetchall()
            if not db.execute("UPDATE runs SET status='stopped',lease=NULL WHERE id=? AND status IN ('ready','running')",(run,)).rowcount:
                raise HTTPException(409,"任务状态已变化")
            db.execute("UPDATE queue_settings SET paused=1 WHERE id=1")
            db.execute("DELETE FROM active_tools WHERE run_id=?",(run,))
            note = "用户停止执行" + (" · " + "、".join(t["role"]+" "+t["label"] for t in tools) if tools else "")
            work.cards.pause_working(db,run,note)
            work.log(db,run,"system","status",note+"，队列已暂停。")
            return work.state(db)
        if decision not in ("resume", "skip") or not db.execute(
            "UPDATE runs SET status=? WHERE id=? AND status IN ('failed','interrupted')",
            ("ready" if decision == "resume" else "stopped", run)).rowcount:
            raise HTTPException(409, "任务状态已变化")
        work.log(db, run, "system", "status", "继续这轮" if decision == "resume" else "已结束这轮")
        work.promote(db)
        return work.state(db)


class QueueCommand(BaseModel):
    operation_id: UUID
    action: Literal["pause","play","edit","remove","move","send_item","guide","answer"]
    run: int | None = Field(default=None,gt=0)
    item: int | None = Field(default=None,gt=0)
    before: int | None = Field(default=None,gt=0)
    question: int | None = Field(default=None,gt=0)
    text: str = Field(default="",max_length=2000)
    expected: str | None = Field(default=None,max_length=2000)


@app.post("/api/queue")
def update_queue(body: QueueCommand, request: Request):
    workspace_request(request)
    data = body.model_dump(exclude={"operation_id"})
    data["text"] = data["text"].strip()
    if body.action in ("guide","answer","edit") and not data["text"]:
        raise HTTPException(422,"请输入内容")
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        lifecycle.once(db,"user:"+str(body.operation_id),data,
                       lambda: lifecycle.control(db,body.action,data,work.log,work.promote,work.route,work.start_run))
        return work.state(db)


class SourceEdit(BaseModel):
    operation_id: UUID
    base: int = Field(ge=0)
    epoch: int = Field(ge=0)
    changes: dict[str, str | None] = Field(min_length=1, max_length=80)
    choice: Literal["current","mine"] | None = None
    expected: tuple[int,int] | None = None
    continued_from: UUID | None = None


class Restore(BaseModel):
    operation_id: UUID
    current: int
    epoch: int


def workspace_request(request):
    if request.headers.get("origin") not in (None, APP_ORIGIN):
        raise HTTPException(403, "来源与工作台不匹配")


class TrialCreate(BaseModel):
    prefix: str = Field(min_length=1, max_length=63)
    version: int = Field(gt=0)


class TrialChange(BaseModel):
    enabled: bool
    revision: int = Field(gt=0)


TRIAL_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
WORKBENCH_HOST = urlsplit(APP_ORIGIN).hostname
TRIAL_ORIGIN = urlsplit(APP_ORIGIN if APP_ORIGIN.startswith("https://") else PREVIEW_ORIGIN)
TRIAL_SUFFIX = WORKBENCH_HOST + (f":{TRIAL_ORIGIN.port}" if TRIAL_ORIGIN.port else "")


def trial_list(db):
    rows = db.execute("SELECT prefix,version,enabled,revision FROM trial_links ORDER BY rowid DESC")
    return {"suffix": TRIAL_SUFFIX, "links": [
        {**dict(row), "enabled": bool(row["enabled"]),
         "url": f"{TRIAL_ORIGIN.scheme}://{row['prefix']}.{TRIAL_SUFFIX}"} for row in rows]}


@app.get("/api/shares")
def list_trials():
    with closing(connect()) as db:
        return trial_list(db)


@app.post("/api/shares")
def create_trial(data: TrialCreate, request: Request):
    workspace_request(request)
    prefix = data.prefix.strip().lower()
    # 留出 ACE 编码前缀，避免浏览器将无效的国际化域名拒绝或显示为另一名称。
    if not TRIAL_LABEL.fullmatch(prefix) or prefix.startswith("xn--"):
        raise HTTPException(422, "请使用英文字母、数字或中间的短横线，且不要以 xn-- 开头")
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT version FROM trial_links WHERE prefix=?", (prefix,)).fetchone()
        if existing and existing[0] != data.version:
            raise HTTPException(409, f"此前缀已固定到 V{existing[0]}，请换一个前缀")
        if not existing:
            if not db.execute("SELECT 1 FROM versions WHERE id=? AND status='built'", (data.version,)).fetchone():
                raise HTTPException(409, "只能为构建成功的版本开启试玩")
            db.execute("INSERT INTO trial_links(prefix,version) VALUES(?,?)", (prefix, data.version))
        return trial_list(db)


@app.patch("/api/shares/{prefix}")
def change_trial(prefix: str, data: TrialChange, request: Request):
    workspace_request(request)
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT enabled,revision FROM trial_links WHERE prefix=?", (prefix,)).fetchone()
        if not row:
            raise HTTPException(404, "试玩链接不存在")
        if bool(row["enabled"]) != data.enabled:
            if row["revision"] != data.revision:
                raise HTTPException(409, "链接状态已更新，请检查后再试")
            db.execute("UPDATE trial_links SET enabled=?,revision=revision+1 WHERE prefix=?", (data.enabled, prefix))
        return trial_list(db)


def trial_prefix(host):
    # Caddy 的证书许可请求和作品请求使用同一套域名边界。
    prefix, _, suffix = host.lower().partition(".")
    if suffix != WORKBENCH_HOST or not TRIAL_LABEL.fullmatch(prefix):
        raise HTTPException(404)
    return prefix


@app.get("/internal/trial-certificate")
def trial_certificate(domain: str):
    with closing(connect()) as db:
        if not db.execute("SELECT 1 FROM trial_links WHERE prefix=?", (trial_prefix(domain),)).fetchone():
            raise HTTPException(404)
    return Response(status_code=204)


@app.get("/api/versions")
def version_list():
    with closing(connect()) as db:
        return versions.summaries(db)


@app.get("/api/versions/head")
def version_head():
    with closing(connect()) as db:
        db.execute("BEGIN")
        return versions.state(db)


@app.post("/api/versions")
def edit_source(edit: SourceEdit, request: Request):
    workspace_request(request)
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        key = "edit:"+str(edit.operation_id)
        digest, previous = versions.replay(db,key,edit.model_dump(mode="json"))
        if previous:
            return {**previous,"head":versions.state(db),"snapshot":versions.source(db,previous["id"],True)}
        original = dict(versions.source(db,edit.base,True)["files"])
        if edit.continued_from:
            # 保存请求在途时仍允许继续输入。下一批只应用相对上次实际输入的新增改动。
            prev = db.execute("""SELECT i.changes,o.result FROM editor_inputs i
                JOIN source_operations o ON i.key=o.key WHERE i.key=?""",("edit:"+str(edit.continued_from),)).fetchone()
            if not prev or json.loads(prev["result"])["id"] != edit.base:
                raise HTTPException(409,"续写基线不存在，请重新读取")
            for p,v in json.loads(prev["changes"]).items():
                if p in edit.changes and v is not None:
                    original[p] = v
        files = dict(original)
        for path, value in edit.changes.items():
            if value is None:
                files.pop(path,None)
            else:
                files[path] = value
        saved = versions.save(db,edit.base,edit.epoch,files,0,edit.choice,list(edit.expected or []),original)
        if saved["created"]:
            work.log(db,None,"system","version",f"手动修改已保存为 V{saved['id']}",saved["id"])
        versions.remember(db,key,digest,saved)
        db.execute("INSERT INTO editor_inputs VALUES(?,?)",(key,json.dumps(edit.changes,ensure_ascii=False)))
        return {**saved,"head":versions.state(db),"snapshot":versions.source(db,saved["id"],True)}


@app.post("/api/versions/{version}/restore")
def restore_version(version: int, action: Restore, request: Request):
    workspace_request(request)
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        key = "restore:"+str(action.operation_id)
        digest, previous = versions.replay(db,key,action.model_dump(mode="json")|{"version":version})
        if previous:
            return previous
        if not db.execute("SELECT 1 FROM versions WHERE id=?",(version,)).fetchone():
            raise HTTPException(404,"找不到历史版本")
        current = versions.head(db)
        if (current["version"],current["epoch"]) != (action.current,action.epoch):
            raise HTTPException(409,"当前版本已变化，请核对后再恢复")
        if version != current["version"]:
            db.execute("UPDATE project_head SET version=?,epoch=epoch+1,revision=revision+1",(version,))
            work.log(db,None,"system","restore",f"已从 V{current['version']} 恢复到 V{version}",version)
        return versions.remember(db,key,digest,versions.state(db))


@app.get("/api/versions/{version}")
def version_source(version: int, details: bool = True):
    with closing(connect()) as db:
        db.execute("BEGIN")
        return versions.detail(db,version) if details else versions.source(db,version,True)


@app.post("/internal/builds/claim")
def claim_build():
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT version FROM manual_builds WHERE until<? ORDER BY version LIMIT 1",(time.time(),)).fetchone()
        if row:
            token = str(uuid4())
            db.execute("UPDATE manual_builds SET token=?,until=? WHERE version=?",(token,time.time()+120,row[0]))
            return {"version":row[0],"token":token,"files":versions.source(db,row[0])["files"]}


@app.post("/internal/builds/{version}")
def finish_build(version: int, result: dict):
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("DELETE FROM manual_builds WHERE version=? AND token=?",(version,result["token"])).rowcount:
            error = result.get("error")
            db.execute("UPDATE versions SET status=?,js=?,css=?,error=? WHERE id=?",
                       ("error" if error else "built",result.get("js"),result.get("css"),error,version))
        return {"version":version}


@app.get("/api/tasks/{task}")
def task_card(task: int):
    with closing(connect()) as db:
        db.execute("BEGIN")
        return work.cards.detail(db, task)


# 内网工作进程使用单轮租约。公网代理只开放 /api 与预览的三种静态产物。
@app.post("/internal/claim")
def claim():
    with closing(connect()) as db, db:
        return work.claim(db)


@app.post("/internal/runs/{run}/{op}")
def act(run: int, op: str, data: dict):
    with closing(connect()) as db, db:
        return work.action(db, run, data.pop("lease", ""), op, data)


def artifact_response(db, version, asset, cache):
    fields = {"index.html": ("id", "text/html"), "app.js": ("js", "text/javascript"), "app.css": ("css", "text/css")}
    if asset not in fields:
        raise HTTPException(404)
    field, mime = fields[asset]
    row = db.execute(f"SELECT {field} FROM versions WHERE id=? AND status='built'", (version,)).fetchone()
    if not row:
        raise HTTPException(404)
    body = row[0] if asset != "index.html" else work.PAGE
    return Response(body, media_type=mime, headers={"Cache-Control": cache})


@app.get("/v/{version}/{asset}")
def artifact(version: int, asset: str):
    with closing(connect()) as db:
        return artifact_response(db, version, asset, "public, max-age=31536000, immutable")


@app.get("/internal/trial/{asset:path}")
def trial_artifact(asset: str, request: Request):
    prefix = trial_prefix(request.url.hostname or "")
    with closing(connect()) as db:
        # 每次请求入口或静态资源都读取同一份开关和固定版本快照。
        db.execute("BEGIN")
        row = db.execute("SELECT version,enabled FROM trial_links WHERE prefix=?", (prefix,)).fetchone()
        if not row:
            raise HTTPException(404)
        if not row["enabled"]:
            return Response('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
                            '<meta name="viewport" content="width=device-width,initial-scale=1">'
                            '<title>试玩已停用</title><main><h1>试玩已停用</h1>'
                            '<p>作品发布者已关闭这个链接。</p></main></html>',
                            status_code=410, media_type="text/html", headers={"Cache-Control":"no-store"})
        return artifact_response(db, row["version"], asset or "index.html", "no-store")


@app.get("/api/checks/{check}/image")
def check_image(check: int):
    with closing(connect()) as db:
        row = db.execute("SELECT image FROM checks WHERE id=?", (check,)).fetchone()
    if not row:
        raise HTTPException(404)
    return Response(row[0], media_type="image/jpeg")


# 缩略图按需拍摄，旧版本也走同一路径。一次只生成一张，以便新的构建和验收穿插执行。
thumbnail_slot = asyncio.Semaphore(1)


def cached_thumbnail(version):
    with closing(connect()) as db:
        row = db.execute("""SELECT t.image FROM versions v LEFT JOIN version_thumbnails t
                            ON t.version=v.id WHERE v.id=? AND v.status='built'""",(version,)).fetchone()
        if not row:
            raise HTTPException(404)
        return row[0]


def capture_thumbnail(version):
    try:
        with urlopen(f"{AGENT_URL}/thumbnail/{version}",timeout=40) as response:
            image = response.read()
    except (OSError, URLError) as error:
        raise HTTPException(503,"预览图暂不可用") from error
    with closing(connect()) as db, db:
        db.execute("INSERT OR IGNORE INTO version_thumbnails VALUES(?,?)",(version,image))
    return image


@app.get("/api/versions/{version}/thumbnail")
async def thumbnail(version: int):
    image = await asyncio.to_thread(cached_thumbnail,version)
    if image is None:
        async with thumbnail_slot:
            image = await asyncio.to_thread(cached_thumbnail,version)
            if image is None:
                image = await asyncio.to_thread(capture_thumbnail,version)
    return Response(image,media_type="image/jpeg",headers={"Cache-Control":"public, max-age=31536000, immutable"})


@app.get("/api/versions/{version}/conversation")
def version_conversation(version: int):
    with closing(connect()) as db:
        anchor = db.execute("SELECT min(id) FROM messages WHERE version=? AND kind='version'",(version,)).fetchone()[0]
        if anchor is None:
            return []
        older = db.execute(f"SELECT {work.PUBLIC} FROM messages WHERE id<=? ORDER BY id DESC LIMIT 25",(anchor,)).fetchall()
        newer = db.execute(f"SELECT {work.PUBLIC} FROM messages WHERE id>? ORDER BY id LIMIT 45",(anchor,)).fetchall()
        return [work.public_message(r) for r in [*reversed(older),*newer]]


def messages_since(cursor: int):
    with closing(connect()) as db:
        db.execute("BEGIN")
        rows = db.execute(f"SELECT {work.PUBLIC} FROM messages WHERE id>? ORDER BY id LIMIT 100", (cursor,))
        return [work.public_message(row) for row in rows], work.state(db)


@app.get("/api/events")
async def events(request: Request, after: int = Query(default=0, ge=0)):
    try:
        cursor = max(after, int(request.headers.get("last-event-id", "0")))
    except ValueError as error:
        raise HTTPException(400, "事件游标无效") from error

    async def stream():
        nonlocal cursor
        idle = 0
        previous = None
        yield ": connected\n\n"
        while not await request.is_disconnected():
            rows, execution = await asyncio.to_thread(messages_since, cursor)
            for row in rows:
                cursor = row["id"]
                yield f"id: {cursor}\nevent: message\ndata: {json.dumps(row, ensure_ascii=False)}\n\n"
            if execution != previous:
                previous = execution
                yield f"event: execution\ndata: {json.dumps(execution, ensure_ascii=False)}\n\n"
            if len(rows) == 100:
                continue
            idle = 0 if rows else idle + 1
            if idle >= 15:
                yield ": keepalive\n\n"
                idle = 0
            await asyncio.sleep(1)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
