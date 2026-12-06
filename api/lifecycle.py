"""项目队列与用户对在途任务的输入。调用方在同一 SQLite 写事务内完成操作。"""

import json
from fastapi import HTTPException


def initialize(db):
    columns = {r[1] for r in db.execute("PRAGMA table_info(runs)")}
    for name, spec in (("queue_pos","INTEGER"), ("original_text","TEXT")):
        if name not in columns:
            db.execute(f"ALTER TABLE runs ADD COLUMN {name} {spec}")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS queue_settings(id INTEGER PRIMARY KEY, paused INTEGER NOT NULL);
        INSERT OR IGNORE INTO queue_settings VALUES(1,0);
        CREATE TABLE IF NOT EXISTS user_questions(
          id INTEGER PRIMARY KEY, run INTEGER NOT NULL, role TEXT NOT NULL, task INTEGER,
          answer INTEGER REFERENCES messages(id));
        CREATE TABLE IF NOT EXISTS run_guidance(
          message INTEGER PRIMARY KEY, run INTEGER NOT NULL, role TEXT, seen INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS workflow_receipts(
          key TEXT PRIMARY KEY, payload TEXT NOT NULL, result TEXT NOT NULL);
    """)


def once(db, key, payload, fn):
    value = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    previous = db.execute("SELECT payload,result FROM workflow_receipts WHERE key=?", (key,)).fetchone()
    if previous:
        if previous["payload"] != value:
            raise HTTPException(409, "同一操作编号已用于其他内容")
        return json.loads(previous["result"])
    result = fn()
    db.execute("INSERT INTO workflow_receipts VALUES(?,?,?)", (key, value, json.dumps(result,ensure_ascii=False)))
    return result


def paused(db):
    return bool(db.execute("SELECT paused FROM queue_settings WHERE id=1").fetchone()[0])


def queue(db):
    return [dict(r) for r in db.execute("""SELECT id,text,recipient,
                                           (SELECT count(*) FROM attachments a WHERE a.operation=runs.operation) AS fileCount
                                           FROM runs WHERE status='queued'
                                           ORDER BY coalesce(queue_pos,id),id""")]


def questions(db, run):
    return [dict(r) for r in db.execute("""SELECT q.id,q.role,q.task,m.text,a.text AS answer
        FROM user_questions q JOIN messages m ON m.id=q.id LEFT JOIN messages a ON a.id=q.answer
        WHERE q.run=? ORDER BY q.id""",(run,))]


def guide(db, run, role):
    rows = [dict(r) for r in db.execute("""SELECT g.message AS id,m.text,m.attachments FROM run_guidance g
        JOIN messages m ON m.id=g.message WHERE g.run=? AND g.seen=0 AND (g.role IS NULL OR g.role=?)
        ORDER BY g.message""", (run,role))]
    db.executemany("UPDATE run_guidance SET role=? WHERE message=?", [(role,r["id"]) for r in rows])
    for row in rows:
        files = row.pop("attachments")
        if files:
            row["attachments"] = json.loads(files)
    return rows


def control(db, command, data, log, promote, route, start_run):
    if command in ("pause", "play"):
        db.execute("UPDATE queue_settings SET paused=? WHERE id=1", (command=="pause",))
        if command=="play":
            promote(db)
        return
    item = None
    if command in ("edit","remove","move","send_item"):
        item = db.execute("SELECT * FROM runs WHERE id=? AND status='queued'", (data["item"],)).fetchone()
        if not item or (data.get("expected") is not None and data["expected"] != item["text"]):
            raise HTTPException(409, "这条队列消息已发生变化")
        if command=="edit":
            db.execute("UPDATE runs SET original_text=coalesce(original_text,text),text=?,recipient=? WHERE id=?",
                       (data["text"],route(data["text"],item["team"]),item["id"]))
            return
        if command=="remove":
            db.execute("UPDATE runs SET status='removed' WHERE id=?", (item["id"],))
            return
        if command=="move":
            order = [r["id"] for r in queue(db) if r["id"] != item["id"]]
            before = data.get("before")
            if before is not None and before not in order:
                raise HTTPException(409, "目标队列位置已变化")
            order.insert(order.index(before) if before is not None else len(order),item["id"])
            db.executemany("UPDATE runs SET queue_pos=? WHERE id=?", enumerate(order,1))
            return
    run = data.get("run")
    if command=="send_item" and run is None and not db.execute("SELECT 1 FROM runs WHERE status IN ('ready','running','interrupted','failed')").fetchone():
        start_run(db,item)
        return
    if not db.execute("SELECT 1 FROM runs WHERE id=? AND status IN ('ready','running')", (run,)).fetchone():
        raise HTTPException(409, "原来的一轮已经结束")
    if command=="answer":
        q = db.execute("SELECT * FROM user_questions WHERE id=? AND run=?", (data["question"],run)).fetchone()
        if not q or q["answer"] is not None:
            raise HTTPException(409, "该问题已处理")
        answer = log(db,run,"user","answer",data["text"],task=q["task"])
        db.execute("UPDATE messages SET reply_to=? WHERE id=?",(q["id"],answer))
        db.execute("UPDATE user_questions SET answer=? WHERE id=?",(answer,q["id"]))
        return
    text = item["text"] if item else data["text"]
    msg = log(db,run,"user","guidance",text,operation=item["operation"] if item else data.get("upload_operation"))
    db.execute("INSERT INTO run_guidance(message,run) VALUES(?,?)",(msg,run))
    if item:
        db.execute("UPDATE runs SET status='sent',message_id=? WHERE id=?", (msg,item["id"]))


def checkpoint(db, run):
    tasks = [dict(r) for r in db.execute("""SELECT t.id,t.sender,t.recipient,t.goal,t.status,t.result,
        (SELECT e.version FROM task_events e WHERE e.task=t.id AND e.kind='delivery' ORDER BY e.id DESC LIMIT 1) AS version
        FROM agent_tasks t WHERE t.run_id=? ORDER BY t.id""", (run,))]
    review = db.execute("SELECT id AS review,version,approved,reason FROM reviews WHERE run_id=? ORDER BY id DESC LIMIT 1",(run,)).fetchone()
    return {"tasks":tasks,"questions":questions(db,run),"review":dict(review) if review else None}
