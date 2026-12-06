"""验证旧域名迁移、地址冲突和改名后的跨项目隔离。"""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import HTTPException
from starlette.requests import Request
import main
import projects


def request(host="localhost"):
    return Request({"type":"http", "scheme":"http", "headers":[(b"host",host.encode())], "path":"/"})


def rename(old, new, revision, redirect=True, version=None):
    change = main.TrialChange(prefix=new, revision=revision, redirect=redirect, version=version)
    return main.change_trial(old, change, request())["links"][0]


def reject(call, status):
    try:
        call()
    except HTTPException as error:
        assert error.status_code == status
    else:
        raise AssertionError("应拒绝此次操作")


with TemporaryDirectory() as tmp:
    main.DATABASE = Path(tmp) / "workbench.sqlite3"
    main.initialize_project("default")
    with closing(main.connect()) as db, db:
        db.execute("INSERT INTO versions(id,parent,run_id,files,status) VALUES(1,0,0,'{}','built'),(2,1,0,'{}','error')")
        db.execute("INSERT INTO trial_links(prefix,version) VALUES('diary',1)")
        projects.initialize_catalog(db)
    reject(lambda: rename("diary","new",1,version=2),409)
    assert main.list_trials()["links"][0]["prefix"] == "diary"
    rename("diary","new",1,redirect=False)
    with closing(main.connect()) as db, db:
        projects.initialize_catalog(db)
    assert [r["prefix"] for r in main.list_trials()["links"]] == ["new"]
    reject(lambda: main.trial_artifact("",request("diary."+main.WORKBENCH_HOST)),404)
    reject(lambda: rename("new","other",1),409)
    reject(lambda: rename("new","xn--bad",2),422)
    token = projects.current.set("a"*32)
    try:
        for prefix in ("diary","new"):
            reject(lambda: main.create_trial(main.TrialCreate(prefix=prefix,version=1),request()),409)
        reject(lambda: rename("new","other",2),404)
    finally:
        projects.current.reset(token)
    rename("new","second",2)
    rename("second","third",3)
    link = rename("third","fourth",4)
    assert link["redirects"] == ["third","second"]
    assert main.trial_artifact("app.js",request("second."+main.WORKBENCH_HOST)).headers["location"] == link["url"]+"/app.js"
    reject(lambda: main.trial_artifact("",request("new."+main.WORKBENCH_HOST)),404)
    main.create_trial(main.TrialCreate(prefix="extra",version=1),request())
    main.change_trial("extra",main.TrialChange(enabled=False,revision=1),request())
    before = main.list_trials()
    for online in (False,True):
        data = main.set_publication_status(main.PublicationStatus(online=online,revision=main.list_trials()["revision"]),request())
        assert data["online"] == online and data["links"] == before["links"]
        assert main.trial_artifact("",request("extra."+main.WORKBENCH_HOST)).status_code == 410
        assert main.trial_artifact("",request("second."+main.WORKBENCH_HOST)).status_code == (307 if online else 410)
    reject(lambda: main.set_publication_status(main.PublicationStatus(online=False,revision=before["revision"]),request()),409)
print("PASS 历史域名升级、重命名原子性、两条跳转上限、跨项目占用保护、全局与单域名启停")
