"""在临时 SQLite 核对人工/角色并发、迟到构建、恢复、重放及已有版本的升级。"""
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from fastapi import HTTPException
import main
import work
import versions

path="src/App.tsx"
with TemporaryDirectory() as d:
    main.DATABASE=Path(d)/"project.sqlite"
    with closing(main.connect()) as db, db:
        db.execute("""CREATE TABLE messages(id INTEGER PRIMARY KEY,operation_id TEXT UNIQUE NOT NULL,
            text TEXT NOT NULL,created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        work.initialize(db)
        msg=work.enqueue(db,str(uuid4()),"@Alex 调整两个字段",False,0)
        job=work.claim(db) if not db.in_transaction else None
    if not job:
        with closing(main.connect()) as db, db:
            job=work.claim(db)
    class Request:
        headers={}
    def act(op,**payload):
        with closing(main.connect()) as db, db:
            return work.action(db,job["id"],job["lease"],op,dict(role="Alex",**payload))
    def edit(base,content,**kw):
        return main.SourceEdit(operation_id=uuid4(),base=base,epoch=kw.pop("epoch",0),changes={path:content},**kw)
    def post(e): return main.edit_source(e,Request())
    def conflict(fn):
        try: fn()
        except HTTPException as e:
            assert e.status_code==409
            return e.detail
        raise AssertionError("应当返回冲突")
    original="第一行\n第二行\n第三行\n"
    one=post(edit(0,original))["id"]
    first_job=main.claim_build()
    src=act("source")
    user=edit(one,"用户标题\n第二行\n第三行\n")
    two=post(user)["id"]
    assert post(user)["id"]==two
    # Alex 按 V1 编辑两处。冲突处保留用户内容，独立改动进入新快照。
    files={**src["files"],path:"工程标题\n第二行\n工程结尾\n"}
    payload=dict(base=one,epoch=src["epoch"],operation="tool-1",files=files)
    saved=act("save",**payload)
    three=saved["id"]
    assert saved["conflicts"]==[path] and saved["files"][path]=="用户标题\n第二行\n工程结尾\n"
    assert act("save",**payload)["id"]==three
    restore=main.Restore(operation_id=uuid4(),current=three,epoch=0)
    assert main.restore_version(one,restore,Request())["version"]==one
    assert main.restore_version(one,restore,Request())["epoch"]==1
    assert not main.version_head()["previewVersion"]
    act("build",version=three,js="historical",css="")
    assert main.version_source(three)["status"]=="built" and main.version_head()["previewVersion"]==0
    main.finish_build(one,{"token":first_job["token"],"js":"first","css":""})
    assert main.version_head()["previewVersion"]==one
    assert conflict(lambda:act("save",base=one,epoch=0,files=files))["restored"]
    four=post(edit(one,original+"分支\n",epoch=1))["id"]
    assert four==three+1 and main.version_source(four)["parent"]==one
    assert conflict(lambda:post(edit(three,"过期编辑")))["restored"]
    # 同行不同位置、同一行冲突及“采用当前版本”不能丢掉独立位置的更正。
    errs=[]
    assert versions.merge_text("a=0;b=0","a=1;b=0","a=0;b=2",False,errs)=="a=1;b=2" and not errs
    a=post(edit(four,"甲\n第二行\n第三行\n分支\n",epoch=1))["id"]
    local="乙\n第二行\n第三行\n尾行\n"
    issue=conflict(lambda:post(edit(four,local,epoch=1)))
    resolved=post(edit(four,local,epoch=1,choice="current",expected=(issue["current"],1)))
    assert resolved["snapshot"]["files"][path]=="甲\n第二行\n第三行\n尾行\n"
    # 请求在途时继续键入，提交仅新增的字符，保留上次自动合并进来的远端内容。
    base=resolved["id"]
    post(edit(base,"甲\n第二行\n远端\n尾行\n",epoch=1))
    mid=edit(base,"甲\n中间\n第三行\n尾行\n",epoch=1)
    merged=post(mid)
    following=post(edit(merged["id"],"甲\n中间再写\n第三行\n尾行\n",epoch=1,continued_from=mid.operation_id))
    assert following["snapshot"]["files"][path]=="甲\n中间再写\n远端\n尾行\n"
    with closing(main.connect()) as db, db:
        work.initialize(db)
        assert versions.head(db)["version"]==following["id"]
        db.execute("DELETE FROM project_head")
        versions.initialize(db)
        assert versions.head(db)["version"]==following["id"]
    print("PASS 基线合并、冲突选择、人工与 Alex 并发、ABA 恢复、迟到构建、请求重放、跨请求续写和已有库迁移")
