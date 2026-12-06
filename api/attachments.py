"""聊天附件保存在所属项目的数据库里。目录路径只是元数据，不写入宿主文件系统。"""
import base64
import binascii
import hashlib
import re
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field

FILE_LIMIT = 8 * 1024 * 1024
BATCH_LIMIT = 16 * 1024 * 1024


class Upload(BaseModel):
    path: str = Field(min_length=1, max_length=512)
    content: str = Field(max_length=4 * ((FILE_LIMIT + 2) // 3))


def prepare(files):
    prepared = {}
    size = 0
    for file in files:
        path = file.path
        if (any(part in ("", ".", "..") for part in path.split("/"))
                or re.search(r"[\\\x00-\x1f\x7f]|^[A-Za-z]:", path) or path in prepared):
            raise HTTPException(422, "附件路径重复或无效")
        try:
            data = base64.b64decode(file.content, validate=True)
        except (ValueError, binascii.Error) as error:
            raise HTTPException(422, "附件数据无效") from error
        size += len(data)
        if len(data) > FILE_LIMIT or size > BATCH_LIMIT:
            raise HTTPException(413, "每个文件最多 8 MiB，每条消息合计最多 16 MiB")
        prepared[path] = (hashlib.sha256(data).hexdigest(), data)
    return prepared


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS attachments(
        id TEXT PRIMARY KEY, operation TEXT NOT NULL, path TEXT NOT NULL, size INTEGER NOT NULL,
        digest TEXT NOT NULL, data BLOB NOT NULL, UNIQUE(operation,path))""")


def save(db, operation, files, replay=False):
    if replay:
        stored = dict(db.execute("SELECT path,digest FROM attachments WHERE operation=?", (operation,)))
        if stored != {path: value[0] for path, value in files.items()}:
            raise HTTPException(409, "操作标识已用于其他附件")
        return
    db.executemany("INSERT INTO attachments VALUES(?,?,?,?,?,?)",
                   [(uuid4().hex, operation, path, len(data), digest, data)
                    for path, (digest, data) in files.items()])


def refs(db, operation):
    return [dict(row) for row in db.execute(
        "SELECT id,path,size FROM attachments WHERE operation=? ORDER BY path", (operation,))]


def visible(db, asset=None):
    # 排队中的文件在消息实际进入对话后，才会出现在项目素材与 Agent 的读取范围内。
    join = " FROM attachments a JOIN messages m ON m.operation_id=a.operation "
    if asset is None:
        return [dict(r) for r in db.execute("SELECT a.id,a.path,a.size" + join + "ORDER BY m.id DESC,a.path")]
    row = db.execute("SELECT a.id,a.path,a.size,a.data" + join + "WHERE a.id=?", (asset,)).fetchone()
    if row is None:
        raise HTTPException(404, "附件不存在")
    return row


def read(db, asset, offset):
    row = visible(db, asset)
    data = row["data"]
    # 按内容签名识别图片，避免把文件扩展名误当成模型可接收的格式。
    mime = None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif data.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        mime = "image/webp"
    if mime:
        return {"path":row["path"], "mimeType":mime, "image":base64.b64encode(data).decode("ascii")}
    try:
        text = data.decode("utf-8-sig")
        if "\0" in text:
            raise ValueError()
    except ValueError:
        return {"path":row["path"], "size":row["size"], "format":"binary"}
    end = offset + 8000
    return {"path":row["path"], "text":text[offset:end], "next":end if end < len(text) else None}
