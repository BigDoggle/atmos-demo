"""共享项目的执行队列、角色会话登记和不可变作品版本。"""

import json
import re
import secrets
import time
import task_cards as cards
import versions
import lifecycle
import attachments
from uuid import uuid4

from fastapi import HTTPException

ROLES = ("Mike", "Emma", "Bob", "Alex", "David", "Iris", "Sarah", "Adrian")
PUBLIC = "id,text,created_at,author,kind,run_id,version,sources,task_id,reply_to,attachments"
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
        "task_id": "INTEGER",
        "reply_to": "INTEGER",
        "attachments": "TEXT",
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
        CREATE TABLE IF NOT EXISTS trial_links (
          prefix TEXT PRIMARY KEY, version INTEGER NOT NULL REFERENCES versions(id),
          enabled INTEGER NOT NULL DEFAULT 1, revision INTEGER NOT NULL DEFAULT 1);
    """)
    with db:
        attachments.initialize(db)
        cards.initialize(db)
        versions.initialize(db)
        lifecycle.initialize(db)


def public_message(row):
    message = dict(row)
    files = message.pop("attachments", None)
    if files:
        message["attachments"] = json.loads(files)
    sources = message.pop("sources", None)
    if sources is not None:
        message["sources"] = json.loads(sources)
    return message


def log(db, run, author, kind, text, version=None, operation=None, sources=None, task=None):
    files = attachments.refs(db, operation) if operation else []
    cur = db.execute(
        """INSERT INTO messages(operation_id,text,author,kind,run_id,version,sources,task_id,attachments)
                        VALUES(?,?,?,?,?,?,?,?,?)""",
        (operation or str(uuid4()), text, author, kind, run, version,
         json.dumps(sources, ensure_ascii=False) if sources is not None else None, task,
         json.dumps(files, ensure_ascii=False) if files else None),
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
    if lifecycle.paused(db) or db.execute(
        "SELECT 1 FROM runs WHERE status IN ('ready','running','interrupted','failed')"
    ).fetchone():
        return
    row = db.execute(
        "SELECT * FROM runs WHERE status='queued' ORDER BY coalesce(queue_pos,id),id LIMIT 1"
    ).fetchone()
    if row:
        start_run(db,row)


def start_run(db,row):
    msg = log(db,row["id"],"user","message",row["text"],operation=row["operation"])
    db.execute("UPDATE runs SET status='ready',message_id=? WHERE id=?",(msg,row["id"]))


def enqueue(db, operation, text, team, anchor, files=None):
    db.execute("BEGIN IMMEDIATE")
    old = db.execute("SELECT * FROM runs WHERE operation=?", (operation,)).fetchone()
    legacy = db.execute(
        f"SELECT {PUBLIC} FROM messages WHERE operation_id=?", (operation,)
    ).fetchone()
    if (
        old
        and ((old["original_text"] or old["text"]) != text or old["team"] != team)
        or (not old and legacy and legacy["text"] != text)
    ):
        raise HTTPException(409, "操作标识已用于其他内容")
    attachments.save(db, operation, files or {}, bool(old or legacy))
    if legacy:
        return public_message(legacy)
    if not old:
        db.execute(
            """INSERT INTO runs(operation,text,team,recipient,anchor,status)
                      VALUES(?,?,?,?,?,'queued')""",
            (operation, text, team, route(text, team), anchor),
        )
        if lifecycle.paused(db) and not db.execute(
            "SELECT 1 FROM runs WHERE status IN ('ready','running','interrupted','failed')"
        ).fetchone():
            # 暂停只挡住自动出队，用户仍可主动开始独立的一轮。
            start_run(db,db.execute("SELECT * FROM runs WHERE operation=?",(operation,)).fetchone())
        else:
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
    queue = lifecycle.queue(db)
    active_tools = db.execute(
        "SELECT role,call_id,label FROM active_tools WHERE run_id=? ORDER BY rowid",
        (run["id"] if run else 0,),
    )
    return {
        "active": dict(run) if run else None,
        "queue": queue,
        "paused": lifecycle.paused(db),
        "questions": [q for q in lifecycle.questions(db,run["id"]) if q["answer"] is None] if run else [],
        "activeTools": [dict(r) for r in active_tools],
        "tasks": cards.summaries(db),
        **versions.state(db),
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
        "SELECT id,sender,recipient,goal FROM agent_tasks WHERE run_id=? AND status IN ('assigned','working','blocked','pending') ORDER BY id",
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
        "attachments": attachments.refs(db, row["operation"]),
        "lease": token,
        "resuming": row["touched"] is not None,
        "pending": [dict(t) for t in pending],
        "reference": dict(reference) if reference else None,
        "savedVersion": saved,
        "checkpoint": lifecycle.checkpoint(db,row["id"]) if row["touched"] is not None else None,
    }


def interrupt(db, run):
    db.execute("UPDATE queue_settings SET paused=1 WHERE id=1")
    db.execute("DELETE FROM active_tools WHERE run_id=?", (run,))
    db.execute("UPDATE runs SET status='interrupted',lease=NULL WHERE id=?", (run,))
    cards.pause_working(db, run, "执行中断，等待继续这轮")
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
    operation = data.pop("operation_id", None)
    if operation and op in ("delegate","delivery","rework","ask_user","assess"):
        return lifecycle.once(db, f"tool:{run}:{role}:{op}:{operation}", data,
                              lambda: perform(db, row, run, role, op, data))
    return perform(db, row, run, role, op, data)


def perform(db, row, run, role, op, data):
    if op == "read_attachment":
        return attachments.read(db, data["id"], max(0, int(data.get("offset", 0))))
    if op == "guidance":
        return lifecycle.guide(db,run,role)
    if op == "guidance_seen":
        db.executemany("UPDATE run_guidance SET seen=1 WHERE run=? AND role=? AND message=?",
                       [(run,role,i) for i in data["ids"]])
        return {}
    if op == "ask_user":
        q = db.execute("SELECT id FROM user_questions WHERE run=? AND role=? AND task IS ? AND answer IS NULL",
                       (run,role,data.get("task"))).fetchone()
        if q:
            return q["id"]
        question = log(db,run,role,"question",data["text"],task=data.get("task"))
        db.execute("INSERT INTO user_questions(id,run,role,task) VALUES(?,?,?,?)",(question,run,role,data.get("task")))
        return question
    if op == "question_status":
        q = db.execute("""SELECT m.text AS answer FROM user_questions q LEFT JOIN messages m ON m.id=q.answer
                          WHERE q.id=? AND q.run=? AND q.role=?""",(data["id"],run,role)).fetchone()
        if not q:
            raise HTTPException(404,"原问题不存在")
        return dict(q)
    if op == "recovery_source":
        owned = db.execute("SELECT id FROM versions WHERE id=? AND run_id=?", (data["version"],run)).fetchone()
        return versions.source(db,owned[0]) if owned else None
    if op == "checkpoint":
        return lifecycle.checkpoint(db,run)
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
        return log(db, run, role, data["kind"], data["text"], data.get("version"), sources=data.get("sources"), task=data.get("task"))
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
        if data["to"] not in ROLES or data["to"] == role:
            raise HTTPException(422, "接收角色无效")
        task = db.execute(
            "INSERT INTO agent_tasks(run_id,sender,recipient,goal,status) VALUES(?,?,?,?,'assigned')",
            (run, role, data["to"], data["goal"]),
        ).lastrowid
        cards.link_sources(db, task, data.get("upstream", []), role)
        cards.record(db, task, "assigned", role, data["goal"])
        log(db, run, role, "handoff", f"已派给 {data['to']} · {data['goal']}", task=task)
        return task
    if op == "task_inbox":
        return [dict(e) for e in db.execute("""SELECT e.id,e.task,e.kind,e.actor,e.body FROM task_inbox n
                JOIN task_events e ON e.id=n.event JOIN agent_tasks t ON t.id=e.task
                WHERE n.role=? AND n.seen=0 AND (e.kind!='delivery' OR t.run_id=?) ORDER BY e.id""", (role,run))]
    if op == "task_seen":
        db.executemany("UPDATE task_inbox SET seen=1 WHERE role=? AND event=?", [(role, i) for i in data["events"]])
        return {}
    if op == "task_detail":
        return cards.detail(db, data["task"])
    if op in ("task_start", "blocked", "pending", "correction", "rework", "notification"):
        task = cards.get(db, data["task"])
        tid = task["id"]
        body = data.get("text", "")
        targets = []
        if op == "notification":
            if role not in (task["sender"],task["recipient"]) or data["to"] not in ROLES or not body.strip():
                raise HTTPException(409, "任务参与者才能发出任务通知")
            targets = [data["to"]]
        elif op == "correction":
            if task["recipient"] != role or not task["result"] or not body.strip():
                raise HTTPException(409, "只能更正本人已交付的任务，并说明依据")
            downstream = db.execute("""SELECT t.id,t.recipient FROM task_links l JOIN agent_tasks t
                                       ON t.id=l.task WHERE l.upstream=?""", (tid,)).fetchall()
            targets = {t["recipient"] for t in downstream} | {task["sender"], "Mike"}
            targets.discard(role)
            for t in downstream:
                cards.record(db, t["id"], "upstream_correction", role, f"上游任务 #{tid} · {body}", targets=[t["recipient"]])
        elif op == "rework":
            review = db.execute("SELECT * FROM reviews WHERE id=? AND run_id=? AND approved=0", (data["review"], run)).fetchone()
            previous = db.execute("SELECT id FROM task_events WHERE task=? AND kind='rework' AND review=?",(tid,data["review"])).fetchone()
            if previous and review and review["role"] == role:
                return {"task":tid,"event":previous[0],"recipient":task["recipient"],"targets":[]}
            if (not review or review["role"] != role or tid not in cards.for_version(db, review["version"], run)
                    or task["status"] not in ("returned", "delivered")):
                raise HTTPException(409, "返工需要关联本任务被退回的验收")
            count = db.execute("SELECT count(*) FROM task_events WHERE task=? AND kind='rework'", (tid,)).fetchone()[0]
            if count >= 2:
                raise HTTPException(409, "本任务已达到两次自动返工上限")
            body = review["reason"]
            db.execute("UPDATE agent_tasks SET status='assigned' WHERE id=?", (tid,))
        else:
            if (task["run_id"] != run or task["recipient"] != role
                    or task["status"] not in ("assigned", "working", "pending", "blocked")):
                raise HTTPException(409, "当前成员无法处理此任务")
            if op != "task_start" and not body.strip():
                raise HTTPException(422, "需要说明待处理事项")
            db.execute("UPDATE agent_tasks SET status=? WHERE id=?", ("working" if op == "task_start" else op, tid))
            if op == "blocked":
                targets = [data.get("waiting_for") or task["sender"]]
                if targets[0] not in (*ROLES, "用户"):
                    raise HTTPException(422, "等待对象无效")
        event = cards.record(db, tid, op, role, body, review["version"] if op == "rework" else None,
                             review["id"] if op == "rework" else None, targets)
        if op in ("correction", "notification"):
            db.executemany("INSERT INTO task_inbox(event,role) VALUES(?,?)", [(event,t) for t in targets if t in ROLES])
        if op != "task_start":
            log(db, run, role, op, body, task=tid)
        return {"task": tid, "event": event, "recipient": task["recipient"], "targets": sorted(targets)}
    if op == "delivery_reminder":
        task = cards.get(db,data["task"])
        if task["run_id"] != run or task["recipient"] != role or task["status"] not in ("working","assigned"):
            return False
        if db.execute("SELECT 1 FROM active_tools WHERE run_id=? AND role=?",(run,role)).fetchone():
            return False
        if db.execute("""SELECT 1 FROM task_events WHERE task=? AND kind='delivery_reminder' AND id>
                (SELECT coalesce(max(id),0) FROM task_events WHERE task=? AND kind='rework')""",(task["id"],task["id"])).fetchone():
            return False
        cards.record(db,task["id"],"delivery_reminder","工作台","提醒成员登记交付或说明受阻")
        return True
    if op == "delivery":
        task = cards.get(db,data["task"])
        if task["run_id"] != run or task["recipient"] != role:
            raise HTTPException(409, "交付与当前任务不匹配")
        prior = db.execute("""SELECT id,body,version FROM task_events WHERE task=? AND kind='delivery' AND id>
                (SELECT coalesce(max(id),0) FROM task_events WHERE task=? AND kind='rework') ORDER BY id DESC LIMIT 1""",
                           (task["id"],task["id"])).fetchone()
        if prior:
            if prior["body"] != data["text"] or prior["version"] != data.get("version"):
                raise HTTPException(409,"本次尝试已经交付，请使用更正工具")
            return {"delivered":True,"event":prior["id"]}
        cards.link_sources(db, data["task"], data.get("upstream", []), role)
        version = data.get("version")
        if version and not db.execute("SELECT 1 FROM versions WHERE id=? AND run_id=?", (version, run)).fetchone():
            raise HTTPException(409, "交付版本不属于本轮任务")
        found = db.execute(
            """UPDATE agent_tasks SET status='delivered',result=?
                              WHERE id=? AND run_id=? AND recipient=? AND status IN ('assigned','working','blocked','pending')""",
            (data["text"], data["task"], run, role),
        )
        if not found.rowcount:
            raise HTTPException(409, "交付与当前任务不匹配")
        delivery = cards.record(db, data["task"], "delivery", role, data["text"], version)
        receiver = cards.get(db,data["task"])["sender"]
        if receiver in ROLES:
            db.execute("INSERT INTO task_inbox(event,role) VALUES(?,?)",(delivery,receiver))
        if version:
            last = db.execute("SELECT approved FROM reviews WHERE version=? AND run_id=? ORDER BY id DESC LIMIT 1", (version,run)).fetchone()
            if last:
                db.execute("UPDATE agent_tasks SET status=? WHERE id=?", ("accepted" if last[0] else "returned",data["task"]))
        log(db, run, role, "delivery", data["text"], version, task=data["task"])
        return {"delivered": True,"event":delivery}
    if op == "source":
        head = versions.head(db)
        return {**versions.source(db, head["version"]), "epoch": head["epoch"]}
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
            """SELECT c.id,c.viewport,c.ok FROM checks c WHERE version=? AND id IN
                            (SELECT max(id) FROM checks WHERE version=? GROUP BY viewport)""",
            (version, version),
        ).fetchall()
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
        review = db.execute(
            "INSERT INTO reviews(run_id,version,role,approved,reason) VALUES(?,?,?,?,?)",
            (run, version, role, approved, data["reason"]),
        ).lastrowid
        db.executemany("INSERT INTO review_checks VALUES(?,?)", [(review,c["id"]) for c in checks])
        tasks = cards.for_version(db, version, run)
        for tid in tasks:
            cards.record(db, tid, "accepted" if approved else "returned", role, data["reason"], version, review)
            db.execute("""UPDATE agent_tasks SET status=? WHERE id=? AND status IN ('delivered','returned','accepted')""",
                       ("accepted" if approved else "returned", tid))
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
            task=tasks[0] if tasks else None,
        )
        return {"approved": approved, "review": review, "tasks": tasks}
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
        tasks = cards.for_version(db, data["version"], run)
        for tid in tasks:
            cards.record(db, tid, "check", role, f"{data['viewport']} · {status}", data["version"])
        log(
            db,
            run,
            role,
            "check",
            f"V{data['version']} · {data['viewport']} 浏览器检查{status} · 证据 #{evidence}",
            data["version"],
            task=tasks[0] if tasks else None,
        )
        return evidence
    if op == "save" and role == "Alex":
        tid = data.get("task")
        key = f"agent:{run}:{data['operation']}" if data.get("operation") else None
        if key:
            digest, previous = versions.replay(db,key,data)
            if previous:
                snapshot = versions.source(db,previous["id"])
                return {**previous,"files":snapshot["files"],"status":snapshot["status"],"error":snapshot["error"]}
        if tid:
            owner = cards.get(db, tid)
            if owner["run_id"] != run or owner["recipient"] != role or owner["status"] not in ("working","assigned"):
                raise HTTPException(409, "源码写入与当前任务不匹配")
        saved = versions.save(db,data["base"],data.get("epoch",0),data["files"],run)
        version = saved["id"]
        if saved["created"] and not tid:
            # 直接点名工程师时只在实际产生修改后登记任务，普通咨询不会生成空卡。
            existing = db.execute("SELECT id FROM agent_tasks WHERE run_id=? AND sender='用户' AND recipient=?", (run,role)).fetchone()
            tid = existing[0] if existing else db.execute("""INSERT INTO agent_tasks(run_id,sender,recipient,goal,status)
                    VALUES(?,'用户',?,?,'working')""", (run,role,row["text"])).lastrowid
        if saved["created"]:
            if isinstance(data.get("title"),str) and data["title"].strip():
                db.execute("UPDATE versions SET caption=? WHERE id=?",(" ".join(data["title"].split())[:80],version))
            cards.record(db, tid, "version", role, "已保存源码", version)
            log(db, run, role, "version", f"已保存源码 V{version}", version, task=tid)
        if saved["conflicts"]:
            log(db,run,role,"tool","冲突处保留当前源码："+"、".join(saved["conflicts"]),version,task=tid)
        saved["task"] = tid
        if key:
            versions.remember(db,key,digest,saved)
        snapshot = versions.source(db,version)
        return {**saved,"files":snapshot["files"],"error":snapshot["error"]}
    if op == "build" and role == "Alex":
        version = data["version"]
        error = data.get("error")
        updated = db.execute(
            """UPDATE versions SET status=?,js=?,css=?,error=? WHERE id=? AND run_id=? AND status='saved'""",
            (
                "error" if error else "built",
                data.get("js"),
                data.get("css"),
                error,
                version,
                run,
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
            # 入站消息和最终出队共用写锁；收尾瞬间发来的引导也必须先交给本轮。
            pending = db.execute("SELECT coalesce(role,?) FROM run_guidance WHERE run=? AND seen=0 ORDER BY message LIMIT 1",(row["recipient"],run)).fetchone()
            if pending:
                saved = db.execute("SELECT max(id) FROM versions WHERE run_id=?",(run,)).fetchone()[0]
                return {"continueRole":pending[0],"savedVersion":saved,"checkpoint":lifecycle.checkpoint(db,run)}
            if db.execute("SELECT 1 FROM user_questions WHERE run=? AND answer IS NULL",(run,)).fetchone():
                raise HTTPException(409,"本轮仍有澄清问题等待答复")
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
            unfinished = db.execute("""SELECT t.id,t.recipient,t.status,
                          (SELECT e.body FROM task_events e WHERE e.task=t.id ORDER BY e.id DESC LIMIT 1) AS detail
                          FROM agent_tasks t WHERE t.run_id=? AND t.status IN ('assigned','working','blocked','pending')
                          ORDER BY t.id""", (run,)).fetchall()
            if unfinished:
                error = "本轮仍有派工待处理：" + "；".join(
                    f"任务 #{t['id']} {t['recipient']} · " + (t['detail'] or "尚未正式交付")
                    for t in unfinished)
        db.execute("DELETE FROM active_tools WHERE run_id=?", (run,))
        db.execute(
            "UPDATE runs SET status=?,lease=NULL WHERE id=?",
            ("failed" if error else "done", run),
        )
        if error:
            cards.pause_working(db, run, error)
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
