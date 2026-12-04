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
from fastapi.responses import StreamingResponse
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
        db.commit()
    yield


app = FastAPI(title="Atmos Workbench", lifespan=lifespan, docs_url=None, redoc_url=None)


class NewMessage(BaseModel):
    operation_id: UUID
    text: str = Field(min_length=1, max_length=2000)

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
        rows = db.execute("SELECT id,text,created_at FROM messages ORDER BY id DESC LIMIT 100").fetchall()
    return {"messages": [dict(row) for row in reversed(rows)], "cursor": rows[0]["id"] if rows else 0,
            "preview": PREVIEW_ORIGIN}


@app.post("/api/messages")
def add_message(message: NewMessage, request: Request):
    origin = request.headers.get("origin")
    if origin and origin != APP_ORIGIN:
        raise HTTPException(403, "来源与工作台不匹配")
    # 同一次发送可在网络中断后重试，提交和事件共用同一条 SQLite 记录。
    with closing(connect()) as db, db:
        operation = str(message.operation_id)
        db.execute("INSERT INTO messages(operation_id,text) VALUES(?,?) ON CONFLICT(operation_id) DO NOTHING",
                   (operation, message.text))
        row = db.execute("SELECT id,text,created_at FROM messages WHERE operation_id=?", (operation,)).fetchone()
        if row["text"] != message.text:
            raise HTTPException(409, "操作标识已用于其他内容")
        return dict(row)


def messages_since(cursor: int):
    with closing(connect()) as db:
        rows = db.execute("SELECT id,text,created_at FROM messages WHERE id>? ORDER BY id LIMIT 100", (cursor,))
        return [dict(row) for row in rows]


@app.get("/api/events")
async def events(request: Request, after: int = Query(default=0, ge=0)):
    try:
        cursor = max(after, int(request.headers.get("last-event-id", "0")))
    except ValueError as error:
        raise HTTPException(400, "事件游标无效") from error

    async def stream():
        nonlocal cursor
        idle = 0
        yield ": connected\n\n"
        while not await request.is_disconnected():
            rows = await asyncio.to_thread(messages_since, cursor)
            for row in rows:
                cursor = row["id"]
                yield f"id: {cursor}\nevent: message\ndata: {json.dumps(row, ensure_ascii=False)}\n\n"
            if len(rows) == 100:
                continue
            idle = 0 if rows else idle + 1
            if idle >= 15:
                yield ": keepalive\n\n"
                idle = 0
            await asyncio.sleep(1)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
