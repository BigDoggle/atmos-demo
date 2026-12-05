"""共享项目的执行队列、角色会话登记和不可变作品版本。"""

import json
import re
import secrets
import time
from uuid import uuid4

from fastapi import HTTPException

ROLES = ("Mike", "Emma", "Bob", "Alex", "David", "Iris", "Sarah", "Adrian")
PUBLIC = "id,text,created_at,author,kind,run_id,version,sources"
PAGE = (
    '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width,initial-scale=1">'
    '<link rel="stylesheet" href="./app.css"><title>作品预览</title></head>'
    '<body><div id="root"></div><script src="./app.js" defer></script></body></html>'
)


def initialize(db):
    # 已上线的留言继续使用原来的 ID 与 SSE 游标。
    columns = {r[1] for r in db.execute("PRAGMA table_info(messages)")}
    for name, spec in {
        "author": "TEXT DEFAULT 'user'",
        "kind": "TEXT DEFAULT 'message'",
        "run_id": "INTEGER",
        "version": "INTEGER",
        "sources": "TEXT",
    }.items():
        if name not in columns:
            db.execute(f"ALTER TABLE messages ADD COLUMN {name} {spec}")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS runs (
          id INTEGER PRIMARY KEY, operation TEXT UNIQUE NOT NULL, text TEXT NOT NULL,
          team INTEGER NOT NULL, recipient TEXT NOT NULL, anchor INTEGER NOT NULL,
          status TEXT NOT NULL, message_id INTEGER, lease TEXT, touched REAL);
        CREATE TABLE IF NOT EXISTS role_sessions (
          role TEXT PRIMARY KEY, session_id TEXT NOT NULL, path TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS versions (
          id INTEGER PRIMARY KEY, parent INTEGER NOT NULL, run_id INTEGER NOT NULL,
          files TEXT NOT NULL, status TEXT NOT NULL, js TEXT, css TEXT, error TEXT);
        CREATE TABLE IF NOT EXISTS agent_tasks (
          id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL, sender TEXT NOT NULL,
          recipient TEXT NOT NULL, goal TEXT NOT NULL, status TEXT NOT NULL, result TEXT);
        CREATE TABLE IF NOT EXISTS checks (
          id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL, version INTEGER NOT NULL,
          role TEXT NOT NULL, viewport TEXT NOT NULL, ok INTEGER NOT NULL, report TEXT NOT NULL, image BLOB NOT NULL);
        CREATE TABLE IF NOT EXISTS reviews (
          id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL, version INTEGER NOT NULL,
          role TEXT NOT NULL, approved INTEGER NOT NULL, reason TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS active_tools (
          run_id INTEGER NOT NULL, role TEXT NOT NULL, call_id TEXT NOT NULL, label TEXT NOT NULL,
          PRIMARY KEY(run_id,role,call_id));
    """)


def public_message(row):
    message = dict(row)
    sources = message.pop("sources", None)
    if sources is not None:
        message["sources"] = json.loads(sources)
    return message


def log(db, run, author, kind, text, version=None, operation=None, sources=None):
    cur = db.execute(
        """INSERT INTO messages(operation_id,text,author,kind,run_id,version,sources)
                        VALUES(?,?,?,?,?,?,?)""",
        (operation or str(uuid4()), text, author, kind, run, version,
         json.dumps(sources, ensure_ascii=False) if sources is not None else None),
    )
    return cur.lastrowid


def route(text, team):
    match = re.search(
        r"(?<![A-Za-z0-9_@])@(" + "|".join(ROLES) + r")(?![A-Za-z0-9_])", text, re.I
    )
    if not team:
        return "Alex"
    return next(
        (role for role in ROLES if match and role.lower() == match[1].lower()), "Mike"
    )


def promote(db):
    if db.execute(
        "SELECT 1 FROM runs WHERE status IN ('ready','running','interrupted','failed')"
    ).fetchone():
        return
    row = db.execute(
        "SELECT * FROM runs WHERE status='queued' ORDER BY id LIMIT 1"
    ).fetchone()
    if row:
        msg = log(
            db, row["id"], "user", "message", row["text"], operation=row["operation"]
        )
        db.execute(
            "UPDATE runs SET status='ready',message_id=? WHERE id=?", (msg, row["id"])
        )


def enqueue(db, operation, text, team, anchor):
    db.execute("BEGIN IMMEDIATE")
    old = db.execute("SELECT * FROM runs WHERE operation=?", (operation,)).fetchone()
    legacy = db.execute(
        f"SELECT {PUBLIC} FROM messages WHERE operation_id=?", (operation,)
    ).fetchone()
    if (
        old
        and (old["text"] != text or old["team"] != team)
        or legacy
        and legacy["text"] != text
    ):
        raise HTTPException(409, "操作标识已用于其他内容")
    if legacy:
        return public_message(legacy)
    if not old:
        db.execute(
            """INSERT INTO runs(operation,text,team,recipient,anchor,status)
                      VALUES(?,?,?,?,?,'queued')""",
            (operation, text, team, route(text, team), anchor),
        )
        promote(db)
    row = db.execute(
        "SELECT id,message_id FROM runs WHERE operation=?", (operation,)
    ).fetchone()
    if row["message_id"]:
        return public_message(
            db.execute(
                f"SELECT {PUBLIC} FROM messages WHERE id=?", (row["message_id"],)
            ).fetchone()
        )
    return {"queued": True, "run_id": row["id"]}


def state(db):
    run = db.execute("""SELECT id,recipient,status FROM runs
                        WHERE status IN ('ready','running','interrupted','failed') ORDER BY id LIMIT 1""").fetchone()
    queue = db.execute(
        "SELECT id,text,recipient FROM runs WHERE status='queued' ORDER BY id"
    )
    versions = db.execute("""SELECT coalesce(max(id),0), coalesce(max(CASE WHEN status='built' THEN id END),0)
                             FROM versions""").fetchone()
    active_tools = db.execute(
        "SELECT role,call_id,label FROM active_tools WHERE run_id=? ORDER BY rowid",
        (run["id"] if run else 0,),
    )
    return {
        "active": dict(run) if run else None,
        "queue": [dict(r) for r in queue],
        "activeTools": [dict(r) for r in active_tools],
        "version": versions[0],
        "previewVersion": versions[1],
    }


def claim(db):
    db.execute("BEGIN IMMEDIATE")
    expired = db.execute(
        "SELECT id FROM runs WHERE status='running' AND touched<?", (time.time() - 60,)
    ).fetchone()
    if expired:
        interrupt(db, expired[0])
    row = db.execute(
        "SELECT * FROM runs WHERE status='ready' ORDER BY id LIMIT 1"
    ).fetchone()
    if not row:
        return None
    token = secrets.token_hex(24)
    db.execute(
        "UPDATE runs SET status='running',lease=?,touched=? WHERE id=?",
        (token, time.time(), row["id"]),
    )
    pending = db.execute(
        "SELECT id,sender,recipient,goal FROM agent_tasks WHERE run_id=? AND status='assigned' ORDER BY id",
        (row["id"],),
    ).fetchall()
    saved = db.execute(
        "SELECT max(id) FROM versions WHERE run_id=?", (row["id"],)
    ).fetchone()[0]
    # 队列消息使用发送时的阅读位置。仅传来源，不把固定条数的聊天塞给接手者。
    before = row["message_id"] - 1
    reference = db.execute(
        """SELECT m.id, CASE WHEN m.author='user' THEN r.recipient ELSE m.author END AS role
           FROM messages m JOIN runs r ON r.id=m.run_id
           WHERE m.id<=? AND m.run_id<>? AND
             (m.author='user' OR m.kind IN ('reply','delivery','advice','progress'))
           ORDER BY m.id DESC LIMIT 1""",
        (min(row["anchor"] or before, before), row["id"]),
    ).fetchone()
    return {
        **dict(row),
        "lease": token,
        "resuming": row["touched"] is not None,
        "pending": [dict(t) for t in pending],
        "reference": dict(reference) if reference else None,
        "savedVersion": saved,
    }


def interrupt(db, run):
    db.execute("DELETE FROM active_tools WHERE run_id=?", (run,))
    db.execute("UPDATE runs SET status='interrupted',lease=NULL WHERE id=?", (run,))
    log(db, run, "system", "status", "执行已中断，可继续这轮。")


def action(db, run, lease, op, data):
    db.execute("BEGIN IMMEDIATE")
    row = db.execute(
        "SELECT * FROM runs WHERE id=? AND status='running' AND lease=?", (run, lease)
    ).fetchone()
    if not row:
        raise HTTPException(409, "这一轮执行已结束或中断")
    db.execute("UPDATE runs SET touched=? WHERE id=?", (time.time(), run))
    role = data.get("role", row["recipient"])
    if role not in ROLES:
        raise HTTPException(422, "未知角色")
    if op == "heartbeat":
        return {}
    if op == "session":
        if "path" in data:
            db.execute(
                "INSERT OR IGNORE INTO role_sessions VALUES(?,?,?)",
                (role, data["session_id"], data["path"]),
            )
        saved = db.execute(
            "SELECT * FROM role_sessions WHERE role=?", (role,)
        ).fetchone()
        return dict(saved) if saved else None
    if op == "history":
        where, args = ["id<=?"], [int(data.get("before") or 2**60)]
        for field in ("author", "id"):
            if data.get(field):
                where.append(f"{field}=?")
                args.append(data[field])
        if data.get("query"):
            where.append("instr(lower(text),lower(?))>0")
            args.append(data["query"])
        rows = db.execute(
            f"SELECT {PUBLIC} FROM messages WHERE "
            + " AND ".join(where)
            + " ORDER BY id DESC LIMIT 20",
            args,
        ).fetchall()
        return [public_message(r) for r in reversed(rows)]
    if op == "say":
        return log(db, run, role, data["kind"], data["text"], data.get("version"), sources=data.get("sources"))
    if op == "activity_start":
        db.execute("INSERT OR REPLACE INTO active_tools VALUES(?,?,?,?)",
                   (run, role, data["call_id"], data["label"]))
        note = (data.get("note") or "").strip()[:140]
        if note:
            log(db, run, role, "narration", note)
        return {}
    if op == "activity_end":
        db.execute("DELETE FROM active_tools WHERE run_id=? AND role=? AND call_id=?",
                   (run, role, data["call_id"]))
        if data.get("failed"):
            log(db, run, role, "tool_error", data.get("detail") or data["label"] + "未完成")
        return {}
    if op == "delegate":
        task = db.execute(
            "INSERT INTO agent_tasks(run_id,sender,recipient,goal,status) VALUES(?,?,?,?,'assigned')",
            (run, role, data["to"], data["goal"]),
        ).lastrowid
        log(db, run, role, "handoff", f"已派给 {data['to']} · {data['goal']}")
        return task
    if op == "delivery":
        found = db.execute(
            """UPDATE agent_tasks SET status='delivered',result=?
                              WHERE id=? AND run_id=? AND recipient=? AND status='assigned'""",
            (data["text"], data["task"], run, role),
        )
        if not found.rowcount:
            raise HTTPException(409, "交付与当前任务不匹配")
        log(db, run, role, "delivery", data["text"], data.get("version"))
        return {"delivered": True}
    if op == "source":
        latest = db.execute(
            "SELECT id,files,status FROM versions ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return (
            {
                "id": latest["id"],
                "files": json.loads(latest["files"]),
                "status": latest["status"],
            }
            if latest
            else {"id": 0, "files": {}, "status": "empty"}
        )
    if op == "assets":
        artifact = db.execute(
            "SELECT js,css FROM versions WHERE id=? AND status='built'",
            (data["version"],),
        ).fetchone()
        if not artifact:
            raise HTTPException(404, "该版本还没有可运行产物")
        return {"html": PAGE, **dict(artifact)}
    if op == "evidence":
        entries = db.execute(
            "SELECT id,role,viewport,report FROM checks WHERE version=? ORDER BY id DESC LIMIT 15",
            (data["version"],),
        ).fetchall()
        return [{**dict(e), "report": json.loads(e["report"])} for e in entries]
    if op == "assess":
        version = data["version"]
        if role != ("Mike" if row["team"] else "Alex"):
            raise HTTPException(409, "此角色不负责本轮验收")
        item = db.execute(
            "SELECT parent,status FROM versions WHERE id=?", (version,)
        ).fetchone()
        if not item:
            raise HTTPException(404, "版本不存在")
        checks = db.execute(
            """SELECT c.viewport,c.ok FROM checks c WHERE version=? AND id IN
                            (SELECT max(id) FROM checks WHERE version=? GROUP BY viewport)""",
            (version, version),
        )
        by_view = {c["viewport"]: c["ok"] for c in checks}
        approved = data["approved"]
        if approved and (
            item["status"] != "built"
            or not by_view
            or not all(by_view.values())
            or not item["parent"]
            and set(by_view) != {"mobile", "desktop"}
        ):
            raise HTTPException(
                409, "本版缺少通过的浏览器检查，首版需要桌面和手机两种视口"
            )
        db.execute(
            "INSERT INTO reviews(run_id,version,role,approved,reason) VALUES(?,?,?,?,?)",
            (run, version, role, approved, data["reason"]),
        )
        log(
            db,
            run,
            role,
            "review",
            f"V{version} "
            + ("验收通过" if approved else "暂未通过")
            + " · "
            + data["reason"],
            version,
        )
        return {"approved": approved}
    if op == "check":
        import base64

        details = data["report"]
        evidence = db.execute(
            "INSERT INTO checks(run_id,version,role,viewport,ok,report,image) VALUES(?,?,?,?,?,?,?)",
            (
                run,
                data["version"],
                role,
                data["viewport"],
                details["ok"],
                json.dumps(details, ensure_ascii=False),
                base64.b64decode(data["image"], validate=True),
            ),
        ).lastrowid
        status = "通过" if details["ok"] else "未通过"
        log(
            db,
            run,
            role,
            "check",
            f"V{data['version']} · {data['viewport']} 浏览器检查{status} · 证据 #{evidence}",
            data["version"],
        )
        return evidence
    if op == "save" and role == "Alex":
        latest = db.execute(
            "SELECT id,files,status FROM versions ORDER BY id DESC LIMIT 1"
        ).fetchone()
        files = json.dumps(data["files"], sort_keys=True, ensure_ascii=False)
        if latest and latest["files"] == files:
            return {"id": latest["id"], "status": latest["status"]}
        base = latest["id"] if latest else 0
        if data["base"] != base:
            raise HTTPException(409, "源码基线已变化，请重读")
        version = db.execute(
            "INSERT INTO versions(parent,run_id,files,status) VALUES(?,?,?,'saved')",
            (base, run, files),
        ).lastrowid
        log(db, run, role, "version", f"已保存源码 V{version}", version)
        return {"id": version, "status": "saved"}
    if op == "build" and role == "Alex":
        version = data["version"]
        error = data.get("error")
        updated = db.execute(
            """UPDATE versions SET status=?,js=?,css=?,error=? WHERE id=? AND status!='built'
                                AND id=(SELECT max(id) FROM versions)""",
            (
                "error" if error else "built",
                data.get("js"),
                data.get("css"),
                error,
                version,
            ),
        )
        if updated.rowcount:
            log(
                db,
                run,
                role,
                "build",
                f"V{version} 构建失败 · {error}"
                if error
                else f"V{version} 构建成功，可打开预览。",
                version,
            )
        return {"version": version, "ok": not error}
    if op == "finish":
        error = data.get("error")
        if not error:
            current = db.execute(
                "SELECT id FROM versions WHERE run_id=? ORDER BY id DESC LIMIT 1",
                (run,),
            ).fetchone()
            if current:
                decision = db.execute(
                    "SELECT approved FROM reviews WHERE run_id=? AND version=? ORDER BY id DESC LIMIT 1",
                    (run, current[0]),
                ).fetchone()
                if not decision or not decision[0]:
                    error = "当前源码尚未通过本轮验收，可继续这轮。"
            if db.execute(
                "SELECT 1 FROM agent_tasks WHERE run_id=? AND status='assigned'", (run,)
            ).fetchone():
                error = "本轮仍有派工缺少正式交付，可继续这轮。"
        db.execute("DELETE FROM active_tools WHERE run_id=?", (run,))
        db.execute(
            "UPDATE runs SET status=?,lease=NULL WHERE id=?",
            ("failed" if error else "done", run),
        )
        if error:
            log(db, run, role, "error", error)
        else:
            # 验收、交付及最终答复在同一事务内确认，出队后才会出现下一条用户消息。
            text = data.get("text", "").strip()
            if not text:
                raise HTTPException(422, "缺少本轮最终答复")
            log(db, run, role, "reply", text, data.get("version"))
            promote(db)
        return {}
    raise HTTPException(400, "操作不适用于当前角色或阶段")
