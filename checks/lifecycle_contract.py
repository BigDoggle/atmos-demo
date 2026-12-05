"""在可重开的 SQLite 文件中精确切断派工与交付，验证恢复、收尾竞争和幂等。"""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from fastapi import HTTPException
import lifecycle
import work


def verify(path):
    def open_db():
        db = sqlite3.connect(path)
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY,operation_id TEXT UNIQUE,
                      text TEXT NOT NULL,created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        work.initialize(db)
        return db
    db = open_db()
    def submit(text):
        with db:
            return work.enqueue(db,str(uuid4()),text,True,0)
    def control(action,**data):
        with db:
            db.execute("BEGIN IMMEDIATE")
            return lifecycle.control(db,action,data,work.log,work.promote,work.route,work.start_run)
    def act(op,role,**data):
        with db:
            return work.action(db,run,job["lease"],op,dict(role=role,**data))
    def restart():
        nonlocal db,job
        old = job["lease"]
        db.close()
        db = open_db()
        with db:
            work.interrupt(db,run)
        assert work.state(db)["paused"]
        with db:
            db.execute("UPDATE runs SET status='ready' WHERE id=?",(run,))
        with db:
            job = work.claim(db)
        assert job["resuming"] and job["lease"] != old
        try:
            with db:
                work.action(db,run,old,"delegate",{"to":"Bob","goal":"过期派工"})
        except HTTPException as error:
            assert error.status_code==409
        else:
            raise AssertionError("旧租约生效")
    submit("@Mike 请派给 Alex 核对按钮")
    with db:
        job = work.claim(db)
    run = job["id"]
    task_args = dict(to="Alex",goal="验证按钮",operation_id="call-delegate")
    tid = act("delegate","Mike",**task_args)
    restart()
    assert [t["id"] for t in job["pending"]]==[tid]
    assert act("delegate","Mike",**task_args)==tid
    act("task_start","Alex",task=tid)
    source={"src/App.tsx":"export default function App(){return null}"}
    saved=act("save","Alex",task=tid,base=0,operation="first",files=source)
    version=saved["id"]
    act("build","Alex",version=version,js="",css="")
    delivery=dict(task=tid,text="交付原按钮",version=version,operation_id="call-deliver")
    act("delivery","Alex",**delivery)
    restart()
    assert not job["pending"] and job["checkpoint"]["tasks"][0]["version"]==version
    assert act("delivery","Alex",**delivery)["delivered"]
    inbox=act("task_inbox","Mike")
    assert len(inbox)==1 and inbox[0]["task"]==tid
    act("task_seen","Mike",events=[inbox[0]["id"]])
    assert not act("task_inbox","Mike")
    act("check","Alex",version=version,viewport="mobile",report={"ok":False,"actual":"无按钮"},image="")
    refused=act("assess","Mike",version=version,approved=False,reason="手机找不到按钮",operation_id="assess-1")
    rework=act("rework","Mike",task=tid,review=refused["review"])
    assert act("rework","Mike",task=tid,review=refused["review"])["event"]==rework["event"]
    act("task_start","Alex",task=tid)
    fixed=act("save","Alex",task=tid,base=version,operation="fix",files={"src/App.tsx":"export default function App(){return <button>ok</button>}"})["id"]
    act("build","Alex",version=fixed,js="button",css="")
    act("delivery","Alex",task=tid,text="补上按钮",version=fixed,operation_id="second-delivery")
    act("check","Alex",version=fixed,viewport="mobile",report={"ok":True},image="")
    act("assess","Mike",version=fixed,approved=True,reason="已复验")
    events=work.cards.detail(db,tid)["events"]
    assert [e["version"] for e in events if e["kind"]=="delivery"]==[version,fixed]
    assert [e["review"] for e in events if e["kind"]=="rework"]==[refused["review"]]
    assert len(work.cards.summaries(db))==1
    # finish 与立即发送即使只相隔一个事务，引导也要在当前轮先消费。
    queued=submit("下一轮的问题")
    control("guide",run=run,text="现在改用短句")
    assert act("finish","Mike",text="旧结论")["continueRole"]=="Mike"
    guidance=act("guidance","Mike")
    assert len(guidance)==1
    act("guidance_seen","Mike",ids=[guidance[0]["id"]])
    act("finish","Mike",text="最终短句",version=fixed)
    assert work.state(db)["queue"][0]["id"]==queued["run_id"]
    control("play")
    assert work.state(db)["active"]["id"]==queued["run_id"]
    db.close()


with TemporaryDirectory() as temp:
    verify(Path(temp)/"lifecycle.sqlite3")
print("PASS 两次重开、失效租约、派工与交付补送、逐次返工、收尾引导与暂停队列")
