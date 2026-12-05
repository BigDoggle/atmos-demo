import asyncio
import json
import os
import sqlite3
from contextlib import asynccontextmanager, closing
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen
from uuid import UUID

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
import work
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
        if decision not in ("resume", "skip") or not db.execute(
            "UPDATE runs SET status=? WHERE id=? AND status IN ('failed','interrupted')",
            ("ready" if decision == "resume" else "stopped", run)).rowcount:
            raise HTTPException(409, "任务状态已变化")
        work.log(db, run, "system", "status", "继续这轮" if decision == "resume" else "已结束这轮")
        work.promote(db)
        return work.state(db)


@app.get("/api/versions/{version}")
def version_source(version: int):
    with closing(connect()) as db:
        row = db.execute("SELECT id,parent,status,files,error FROM versions WHERE id=?", (version,)).fetchone()
        if not row:
            raise HTTPException(404)
        return {**dict(row), "files": json.loads(row["files"])}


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


@app.get("/v/{version}/{asset}")
def artifact(version: int, asset: str):
    if asset not in ("index.html", "app.js", "app.css"):
        raise HTTPException(404)
    field = {"index.html": "id", "app.js": "js", "app.css": "css"}[asset]
    with closing(connect()) as db:
        row = db.execute(f"SELECT {field} FROM versions WHERE id=? AND status='built'", (version,)).fetchone()
    if not row:
        raise HTTPException(404)
    body = row[0] if asset != "index.html" else work.PAGE
    return Response(body, media_type={"index.html":"text/html","app.js":"text/javascript","app.css":"text/css"}[asset],
                    headers={"Cache-Control":"public, max-age=31536000, immutable"})


@app.get("/api/checks/{check}/image")
def check_image(check: int):
    with closing(connect()) as db:
        row = db.execute("SELECT image FROM checks WHERE id=?", (check,)).fetchone()
    if not row:
        raise HTTPException(404)
    return Response(row[0], media_type="image/jpeg")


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
