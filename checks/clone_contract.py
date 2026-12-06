"""在临时工作区核对历史快照克隆、跨项目重试和不同构建状态。"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from fastapi import HTTPException
import main
import projects
import versions


class LocalRequest:
    headers = {}


def clone(version, body):
    return main.clone_project(version, body, LocalRequest())["id"]


def rejected(call, status):
    try:
        call()
    except HTTPException as error:
        assert error.status_code == status, error
    else:
        raise AssertionError(f"应返回 {status}")


def operation(title):
    return main.CloneProject(operation_id=uuid4(), title=title)


with TemporaryDirectory() as folder:
    main.DATABASE = Path(folder) / "hub.sqlite3"
    (Path(folder) / "projects").mkdir()
    main.initialize_project("default")
    with closing(main.connect()) as db, db:
        for status, script, css, error in (("built","artifact","css",None), ("saved",None,None,None),
                                           ("error",None,None,"原版本构建失败")):
            db.execute("""INSERT INTO versions(parent,run_id,files,status,js,css,error)
                       VALUES (0,0,'{"src/App.tsx":"original"}',?,?,?,?)""", (status,script,css,error))
        db.execute("UPDATE project_head SET version=3")
        db.execute("INSERT INTO role_sessions VALUES('Alex','源项目记忆','original')")
        db.execute("INSERT INTO trial_links(prefix,version) VALUES('original',1)")

    first = operation("从历史重做")
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: clone(1, first), range(3)))
    assert set(results) == {first.operation_id.hex}
    with closing(main.connect(results[0])) as db, db:
        assert versions.state(db)["previewVersion"] == 1
        assert tuple(db.execute("SELECT parent,run_id,js,css FROM versions").fetchone()) == (0,0,"artifact","css")
        assert versions.summaries(db)[0]["author"] == "版本克隆"
        assert [m[0] for m in db.execute("SELECT text FROM messages")] == ["从 V1 克隆"]
        for table in ("agent_tasks","checks","reviews","runs","role_sessions","trial_links","manual_builds"):
            assert not db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone(), table
        db.execute("""INSERT INTO versions(parent,run_id,files,status) VALUES(1,0,'{}','saved')""")
        db.execute("UPDATE project_head SET version=2")
    assert clone(1, first) == results[0]
    with closing(main.connect(results[0])) as db:
        assert versions.head(db)["version"] == 2
    assert main.version_head()["version"] == 3
    rejected(lambda: clone(2, first), 409)
    rejected(lambda: clone(1, first.model_copy(update={"title":"另外一个项目"})), 409)
    rejected(lambda: clone(999, operation("无此版本")), 404)
    rejected(lambda: clone(1, operation("  ")), 422)
    # HTTP/1.1 连续分派请求时，上层任务可能仍处于刚访问过的副本上下文。
    observed = []
    async def record(scope, receive, send):
        observed.append((projects.current.get(),scope["path"],main.version_head()["version"]))
    router = projects.ProjectScope(record,main.project_exists)
    async def switch_project():
        previous = projects.current.set(results[0])
        try:
            for path in ("/api/versions/head","/p/"+results[0]+"/api/versions/head","/api/versions/head"):
                await router({"type":"http","path":path},None,None)
        finally:
            projects.current.reset(previous)
    asyncio.run(switch_project())
    assert observed == [(pid,"/api/versions/head",head) for pid,head in
                        (("default",3),(results[0],2),("default",3))]
    token = projects.current.set(results[0])
    try:
        rejected(lambda: clone(1, first), 409)
        nested = clone(2, operation("再克隆"))
    finally:
        projects.current.reset(token)
    with closing(main.connect(nested)) as db:
        assert tuple(db.execute("SELECT project,version FROM clone_origin").fetchone()) == (results[0],2)
        assert db.execute("SELECT version FROM manual_builds").fetchone()[0] == 1
    with closing(main.connect(clone(3, operation("修正旧版本")))) as db:
        assert tuple(db.execute("SELECT status,error FROM versions").fetchone()) == ("error","原版本构建失败")
        assert versions.state(db)["previewVersion"] == 0

print("PASS 快照与产物、独立对话与记忆、并发重试、跨项目克隆及构建状态")
