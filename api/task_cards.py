"""正式任务的来源、依赖与不可变事件。事件与业务操作使用同一个 SQLite 事务。"""

import json
from fastapi import HTTPException


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS task_events (
          id INTEGER PRIMARY KEY, task INTEGER NOT NULL, kind TEXT NOT NULL, actor TEXT NOT NULL,
          body TEXT NOT NULL, version INTEGER, review INTEGER, targets TEXT NOT NULL DEFAULT '[]');
        CREATE INDEX IF NOT EXISTS task_event_task ON task_events(task,id);
        CREATE INDEX IF NOT EXISTS task_event_version ON task_events(version,task);
        CREATE TABLE IF NOT EXISTS task_links (
          task INTEGER NOT NULL, upstream INTEGER NOT NULL, PRIMARY KEY(task,upstream));
        CREATE TABLE IF NOT EXISTS review_checks (
          review INTEGER NOT NULL, evidence INTEGER NOT NULL, PRIMARY KEY(review,evidence));
        CREATE TABLE IF NOT EXISTS task_inbox (
          event INTEGER NOT NULL, role TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0,
          PRIMARY KEY(event,role));
    """)
    # 仅回填能由原始派工或原交付唯一识别的旧记录，不猜测属于哪项任务。
    for kind, constraint in [
        ("handoff", "t.sender=m.author AND m.text='已派给 '||t.recipient||' · '||t.goal"),
        ("delivery", "t.recipient=m.author AND t.result=m.text"),
    ]:
        match = f"FROM agent_tasks t WHERE t.run_id=m.run_id AND {constraint}"
        db.execute(f"""UPDATE messages AS m SET task_id=(SELECT t.id {match})
                       WHERE kind=? AND task_id IS NULL AND (SELECT count(*) {match})=1""", (kind,))
    db.execute("""INSERT INTO task_events(task,kind,actor,body,version)
                  SELECT m.task_id,'delivery',m.author,m.text,m.version FROM messages m
                  WHERE m.kind='delivery' AND m.task_id IS NOT NULL AND NOT EXISTS
                    (SELECT 1 FROM task_events e WHERE e.task=m.task_id AND e.kind='delivery')""")
    # 旧验收没有保存证据列表。只有能唯一定位验收消息时才按当时的检查顺序恢复依据。
    for review in db.execute("""SELECT * FROM reviews r WHERE NOT EXISTS
                                (SELECT 1 FROM review_checks x WHERE x.review=r.id)""").fetchall():
        verdict = "验收通过" if review["approved"] else "暂未通过"
        match = db.execute("""SELECT id FROM messages WHERE kind='review' AND run_id=? AND version=? AND author=? AND text=?""",
                           (review["run_id"],review["version"],review["role"],
                            f"V{review['version']} {verdict} · {review['reason']}")).fetchall()
        if len(match) == 1:
            db.execute("""INSERT OR IGNORE INTO review_checks(review,evidence)
                  SELECT ?,max(c.id) FROM checks c JOIN messages m ON m.version=c.version
                  AND m.kind='check' AND m.run_id=c.run_id AND m.author=c.role
                  AND m.text LIKE '% · 证据 #'||c.id
                  WHERE c.version=? AND m.id<? GROUP BY c.viewport""", (review["id"],review["version"],match[0][0]))


def get(db, task):
    row = db.execute("SELECT * FROM agent_tasks WHERE id=?", (task,)).fetchone()
    if not row:
        raise HTTPException(404, "任务不存在")
    return row


def link_sources(db, task, sources, role):
    for source in set(sources):
        if not get(db, source)["result"]:
            raise HTTPException(409, "上游任务还没有正式交付")
        # 一项早先派出的任务也可以引用后来完成的成果，只需阻止形成依赖环。
        if db.execute("""WITH RECURSIVE ancestors(id) AS (SELECT ? UNION
                SELECT upstream FROM task_links JOIN ancestors ON task_links.task=ancestors.id)
                SELECT 1 FROM ancestors WHERE id=?""", (source,task)).fetchone():
            raise HTTPException(409, "任务之间不能循环引用")
        if db.execute("INSERT OR IGNORE INTO task_links VALUES(?,?)", (task, source)).rowcount:
            record(db, source, "referenced", role, f"下游任务 #{task} 已引用这份交付")


def record(db, task, kind, actor, body, version=None, review=None, targets=()):
    targets = sorted(set(targets))
    event = db.execute("""INSERT INTO task_events(task,kind,actor,body,version,review,targets)
                          VALUES(?,?,?,?,?,?,?)""",
                       (task, kind, actor, body, version, review, json.dumps(targets))).lastrowid
    return event


def for_version(db, version, run):
    return [r[0] for r in db.execute("""SELECT DISTINCT e.task FROM task_events e
            JOIN agent_tasks t ON t.id=e.task WHERE e.version=? AND t.run_id=?
            AND e.kind IN ('version','delivery') ORDER BY t.recipient!='Alex',e.task""", (version, run))]


def summaries(db):
    return [dict(t) for t in db.execute("""SELECT t.id,t.run_id,t.sender,t.recipient,t.goal,t.status,
            coalesce((SELECT max(e.id) FROM task_events e WHERE e.task=t.id),0) AS revision
            FROM agent_tasks t ORDER BY t.id DESC LIMIT 100""")]


def pause_working(db, run, reason):
    # 仅标记仍在执行的成员；已登记的具体等待对象和已交付的成果保留。
    ids = [t[0] for t in db.execute("SELECT id FROM agent_tasks WHERE run_id=? AND status='working'", (run,))]
    for tid in ids:
        db.execute("UPDATE agent_tasks SET status='pending' WHERE id=?", (tid,))
        record(db, tid, "pending", "工作台", reason)


def detail(db, task):
    card = dict(get(db, task))
    card["request"] = db.execute("SELECT text FROM runs WHERE id=?", (card["run_id"],)).fetchone()[0]
    events = [dict(e) for e in db.execute("SELECT * FROM task_events WHERE task=? ORDER BY id", (task,))]
    for event in events:
        event["targets"] = json.loads(event["targets"])
    card["events"] = events
    card["upstream"] = [r[0] for r in db.execute("SELECT upstream FROM task_links WHERE task=?", (task,))]
    card["downstream"] = [r[0] for r in db.execute("SELECT task FROM task_links WHERE upstream=?", (task,))]
    versions = {e["version"] for e in events if e["version"] and e["kind"] in ("delivery", "version")}
    card["versions"] = []
    for version in sorted(versions):
        item = db.execute("SELECT id,status,error FROM versions WHERE id=?", (version,)).fetchone()
        if not item:
            continue
        checks = [dict(c) for c in db.execute("SELECT id,role,viewport,ok,report FROM checks WHERE version=? ORDER BY id", (version,))]
        for c in checks:
            c["report"] = json.loads(c["report"])
        reviews = [dict(r) for r in db.execute("SELECT id,role,approved,reason FROM reviews WHERE version=? AND run_id=? ORDER BY id",
                                              (version, card["run_id"]))]
        for r in reviews:
            r["checks"] = [v[0] for v in db.execute("SELECT evidence FROM review_checks WHERE review=?", (r["id"],))]
        card["versions"].append({**dict(item), "checks": checks, "reviews": reviews})
    return card
