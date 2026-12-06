"""用临时数据库验证附件跟随消息传递、跨项目隔离和删除后的可见性。"""
import base64
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from fastapi import HTTPException
from starlette.requests import Request
import main
import projects


def rejected(fn, status):
    try:
        fn()
    except HTTPException as error:
        assert error.status_code == status, error
    else:
        raise AssertionError(f"应返回 {status}")


def upload(path, data):
    return {"path":path, "content":base64.b64encode(data).decode()}


def message(text, *files):
    return main.NewMessage(operation_id=uuid4(), text=text, attachments=files)


request = Request({"type":"http","scheme":"http","path":"/","headers":[]})
with TemporaryDirectory() as tmp:
    main.DATABASE = Path(tmp) / "hub.db"
    (Path(tmp) / "projects").mkdir()
    main.initialize_project("default")
    source = upload("设计/原稿/说明.md", "第一版".encode())
    start = message("看一下这些文件", source, upload("设计/空.txt", b""))
    target = main.create_project(start, request)["id"]
    assert main.create_project(start, request)["id"] == target
    changed = start.model_copy(update={"attachments":[]})
    rejected(lambda:main.create_project(changed,request),409)
    token = projects.current.set(target)
    try:
        job = main.claim()
        files = job["attachments"]
        assert {f["path"] for f in files} == {"设计/原稿/说明.md", "设计/空.txt"}
        asset = files[0]["id"]
        def act(op, **data):
            return main.act(job["id"],op,{"lease":job["lease"], **data})
        assert act("read_attachment",id=asset)["text"] == "第一版"
        assert main.download_attachment(asset).body == "第一版".encode()
        rejected(lambda:main.add_message(message("错误路径",upload("../a",b"x")),request),422)
        queued = main.add_message(message("再看",upload("另一个目录/说明.md",b"two")),request)
        assert queued["queued"] and len(main.project_attachments()) == 2
        deliver = main.QueueCommand(operation_id=uuid4(),action="send_item",item=queued["run_id"],run=job["id"])
        main.update_queue(deliver,request)
        main.update_queue(deliver,request)
        image = {"path":"参考.png","content":"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/9XkAAAAASUVORK5CYII="}
        direct = main.QueueCommand(operation_id=uuid4(),action="guide",run=job["id"],text="追加",attachments=[image])
        main.update_queue(direct,request)
        main.update_queue(direct,request)
        notes = act("guidance",role="Mike")
        assert [m["attachments"][0]["path"] for m in notes] == ["另一个目录/说明.md","参考.png"]
        picture = act("read_attachment",id=notes[-1]["attachments"][0]["id"])
        assert picture["mimeType"] == "image/png" and picture["image"] == image["content"]
        assert len(main.project_attachments()) == 4
        main.rename_project(target, main.RenameProject(title="  新标题  "),request)
        assert main.project()["execution"]["projectTitle"] == "新标题"
    finally:
        projects.current.reset(token)
    rejected(lambda:main.download_attachment(asset),404)
    with closing(main.connect(target)) as db, db:
        db.execute("INSERT INTO versions(id,parent,run_id,files,status,js,css) VALUES(1,0,0,'{}','built','js','css')")
    with closing(main.connect("default")) as hub, hub:
        hub.execute("INSERT INTO project_links(prefix,project,version) VALUES('files-demo',?,1)",(target,))
    trial = Request({"type":"http","scheme":"http","path":"/","headers":[(b"host",("files-demo."+main.WORKBENCH_HOST).encode())]})
    assert main.trial_artifact("index.html",trial).status_code == 200
    main.delete_project(target, request)
    assert main.trial_artifact("index.html",trial).status_code == 410
    assert target not in main.project_ids() and target not in [r["id"] for r in main.project_catalog()]
    rejected(lambda:main.create_project(start,request),410)
    main.delete_project("default",request)
    main.initialize_project("default")
    assert main.project_ids() == []
    assert main.create_project(message("下一段对话"),request)["id"] in main.project_ids()
print("PASS 附件、排队与引导、跨项目隔离、重命名与删除")
