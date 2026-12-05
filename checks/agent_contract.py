"""在 API 容器的内存数据库验证旧留言迁移、队列幂等与失效租约。"""

import sqlite3
from uuid import uuid4
from fastapi import HTTPException
import work

db = sqlite3.connect(":memory:")
db.row_factory = sqlite3.Row
db.execute("""CREATE TABLE messages(id INTEGER PRIMARY KEY,operation_id TEXT UNIQUE NOT NULL,
           text TEXT NOT NULL,created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
db.execute("INSERT INTO messages(operation_id,text) VALUES('legacy','原有留言')")
work.initialize(db)
assert db.execute("SELECT author FROM messages").fetchone()[0] == "user"
assert work.route("请@Emma解释一下", True) == "Emma"
assert work.route("请@Emma解释一下", False) == "Alex"
assert work.route("没有点名", True) == "Mike"
original = str(uuid4())
with db:
    first = work.enqueue(db, original, "@Alex 写一个页面", True, 1)
with db:
    assert work.enqueue(db, original, "@Alex 写一个页面", True, 1) == first
with db:
    active = work.claim(db)
assert active["reference"] is None
second = str(uuid4())
with db:
    waiting = work.enqueue(db, second, "接着改", False, first["id"])
with db:
    assert (
        waiting["queued"]
        and work.enqueue(db, second, "接着改", False, first["id"]) == waiting
    )
assert len(work.state(db)["queue"]) == 1
sources = [{"title": "MDN", "url": "https://developer.mozilla.org/"}]
with db:
    search_id = work.action(db, active["id"], active["lease"], "say",
                            {"role": "Alex", "kind": "web_search", "text": "MDN", "sources": sources})
with db:
    history = work.action(db, active["id"], active["lease"], "history", {"id": search_id})
assert history[0]["sources"] == sources and "sources" not in first
activity = {"role": "Alex", "call_id": "call1", "label": "查阅项目记录"}
with db:
    work.action(db, active["id"], active["lease"], "activity_start", activity)
assert work.state(db)["activeTools"] == [activity]
with db:
    work.interrupt(db, active["id"])
assert not work.state(db)["activeTools"]
try:
    with db:
        work.action(
            db,
            active["id"],
            active["lease"],
            "save",
            {"base": 0, "files": {}, "role": "Alex"},
        )
except HTTPException as e:
    assert e.status_code == 409
else:
    raise AssertionError("过期执行发布了版本")
with db:
    db.execute("UPDATE runs SET status='ready' WHERE id=?", (active["id"],))
with db:
    recovered = work.claim(db)
assert recovered["resuming"] and recovered["lease"] != active["lease"]
with db:
    work.action(db, recovered["id"], recovered["lease"], "finish", {"role": "Alex", "text": "最终答复"})
final = db.execute("SELECT id,author FROM messages WHERE kind='reply'").fetchone()
assert final and final["author"] == "Alex"
with db:
    next_run = work.claim(db)
assert next_run["recipient"] == "Alex" and next_run["anchor"] == first["id"]
assert next_run["reference"] == {"id": first["id"], "role": "Alex"}
assert next_run["message_id"] > final["id"]
# 有未交付子任务时，即使模型已经给出一段答案，界面也只能收到失败原因。
with db:
    work.action(db, next_run["id"], next_run["lease"], "delegate",
                {"role": "Alex", "to": "Bob", "goal": "检查设计"})
with db:
    work.action(db, next_run["id"], next_run["lease"], "finish", {"role": "Alex", "text": "尚未确认的答案"})
assert db.execute("SELECT COUNT(*) FROM messages WHERE kind='reply'").fetchone()[0] == 1
assert work.state(db)["active"]["status"] == "failed"
assert (
    db.execute(
        "SELECT count(*) FROM messages WHERE operation_id=?", (second,)
    ).fetchone()[0]
    == 1
)
print("PASS 旧留言、路由、请求重放、队列接续及中断租约")
