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
assert work.state(db)["paused"] and work.state(db)["active"] is None
with db:
    work.lifecycle.control(db,"play",{},work.log,work.promote,work.route,work.start_run)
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

# 一版可以交付给两项任务，后到的检查不能改写早先的验收依据。
with db:
    db.execute("UPDATE runs SET status='ready' WHERE id=?", (next_run["id"],))
with db:
    job = work.claim(db)

def act(op, role, **args):
    with db:
        return work.action(db, job["id"], job["lease"], op, {"role":role, **args})

first_task = db.execute("SELECT id FROM agent_tasks WHERE run_id=?", (job["id"],)).fetchone()[0]
act("delivery", "Bob", task=first_task, text="采用两个入口")
outbox = act("task_inbox","Alex")
assert any(e["kind"]=="delivery" and e["task"]==first_task for e in outbox)
act("task_seen","Alex",events=[e["id"] for e in outbox])
t1, t2 = (act("delegate","Mike",to="Alex",goal=g,upstream=[first_task]) for g in ("入口一","入口二"))
for tid in (t1,t2):
    act("task_start","Alex",task=tid)
v = act("save","Alex",base=0,files={"src/App.tsx":"export default function App(){return null}"},task=t1)["id"]
for tid in (t1,t2):
    act("delivery","Alex",task=tid,text="已交付",version=v)
fail = act("check","Alex",version=v,viewport="mobile",report={"ok":False},image="")
decision = act("assess","Alex",version=v,approved=False,reason="入口没有响应")
assert set(decision["tasks"]) == {t1,t2}
act("check","Alex",version=v,viewport="mobile",report={"ok":True},image="")
for tid in (t1,t2):
    card = work.cards.detail(db,tid)
    assert card["versions"][0]["reviews"][0]["checks"] == [fail] and card["upstream"] == [first_task]
notice = act("correction","Bob",task=first_task,text="依据更新，第二个入口需要保留")
assert notice["targets"] == ["Alex","Mike"]
assert [e["id"] for e in act("task_inbox","Alex")] == [notice["event"]]
act("task_seen","Alex",events=[notice["event"]])
assert not act("task_inbox","Alex")
act("rework","Alex",task=t1,review=decision["review"])
act("blocked","Alex",task=t1,text="等待确定入口地址",waiting_for="用户")
assert work.cards.detail(db,t1)["status"] == "blocked"
work.initialize(db)
assert work.cards.detail(db,t1)["versions"][0]["reviews"][0]["checks"] == [fail]
print("PASS 上游更正、任务受阻、同版逐项交付与不可变验收依据")
