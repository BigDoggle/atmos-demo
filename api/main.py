import asyncio
import json
import os
import re
import sqlite3
import time
from contextlib import asynccontextmanager, closing
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen
from urllib.parse import quote, urlsplit
from uuid import UUID, uuid4
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response, StreamingResponse
import work
import lifecycle
import versions
import projects
import attachments
from attachments import Upload
from pydantic import BaseModel, Field, field_validator


DATABASE = Path(os.getenv("DATABASE_PATH", "/data/workbench.sqlite3"))
APP_ORIGIN = os.getenv("WORKBENCH_ORIGIN", "http://localhost:18080")
PREVIEW_ORIGIN = os.getenv("PREVIEW_ORIGIN", "http://localhost:18081")
AGENT_URL = os.getenv("AGENT_URL", "http://agent:3001")


def project_path(project):
    if project == "default":
        return DATABASE
    if not projects.ID.fullmatch(project):
        raise ValueError("项目编号无效")
    return DATABASE.parent / "projects" / (project + ".sqlite3")


def connect(project=None):
    connection = sqlite3.connect(project_path(project or projects.current.get()), timeout=5)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_project(project):
    with closing(connect(project)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("""CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            operation_id TEXT NOT NULL UNIQUE,
            text TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        )""")
        work.initialize(db)
        if project == "default":
            projects.initialize_catalog(db)
        for row in db.execute("SELECT id FROM runs WHERE status='running'").fetchall():
            work.interrupt(db, row[0])
        db.commit()


def project_ids():
    with closing(connect("default")) as db:
        return [r[0] for r in db.execute("SELECT id FROM projects WHERE deleted=0 ORDER BY rowid")]


def project_exists(project):
    with closing(connect("default")) as db:
        return db.execute("SELECT 1 FROM projects WHERE id=? AND deleted=0", (project,)).fetchone() is not None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    (DATABASE.parent / "projects").mkdir(exist_ok=True)
    initialize_project("default")
    for project in project_ids():
        if project != "default":
            initialize_project(project)
    yield


app = FastAPI(title="AtomsDemo Workbench", lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(projects.ProjectScope, exists=project_exists)


class NewMessage(BaseModel):
    attachments: list[Upload] = Field(default_factory=list, max_length=100)
    operation_id: UUID
    text: str = Field(min_length=1, max_length=2000)
    team: bool = True
    anchor: int = Field(default=0, ge=0)

    @field_validator("text")
    @classmethod
    def reject_blank(cls, value: str):
        if not value.strip():
            raise ValueError("请输入内容")
        return value.strip()


class Favorite(BaseModel):
    favorite: bool


@app.get("/api/projects")
def project_catalog():
    with closing(connect("default")) as hub:
        published = {r[0] for r in hub.execute("""SELECT DISTINCT l.project FROM project_links l
            LEFT JOIN publication_settings s USING(project) WHERE l.enabled AND coalesce(s.online,1)""")}
        result = []
        for entry in hub.execute("SELECT id,title,favorite,created FROM projects WHERE deleted=0"):
            with closing(connect(entry["id"])) as db:
                activity = db.execute("SELECT created_at FROM messages ORDER BY id DESC LIMIT 1").fetchone()
                result.append({**dict(entry), "favorite":bool(entry["favorite"]), "published":entry["id"] in published,
                               "updated": activity[0] if activity else entry["created"],
                               "previewVersion":versions.state(db)["previewVersion"]})
    return sorted(result, key=lambda row:row["updated"], reverse=True)


@app.post("/api/projects")
def create_project(message: NewMessage, request: Request):
    workspace_request(request)
    project = message.operation_id.hex
    files = attachments.prepare(message.attachments)
    with closing(connect("default")) as hub, hub:
        hub.execute("BEGIN IMMEDIATE")
        registered = hub.execute("SELECT deleted FROM projects WHERE id=?", (project,)).fetchone()
        if registered and registered["deleted"]:
            raise HTTPException(410, "对话已删除")
        if not registered:
            if hub.execute("SELECT 1 FROM project_links WHERE prefix=?", ("p-"+project,)).fetchone():
                raise HTTPException(409, "项目预览地址已占用")
            initialize_project(project)
            subject = re.sub(r"^@(?:%s)\b[\s，,:：]*" % "|".join(work.ROLES), "", message.text, flags=re.I)
            title = re.split(r"[。！？!?\n]", subject, maxsplit=1)[0].strip() or subject or message.text
            title = " ".join(title.split())[:32]
            hub.execute("INSERT INTO projects(id,title) VALUES(?,?)", (project,title))
        # 首条消息与重试复用同一编号。目录只在首条消息已保存后才对其他设备可见。
        with closing(connect(project)) as db, db:
            if db.execute("SELECT 1 FROM clone_origin").fetchone():
                raise HTTPException(409, "该操作编号已用于克隆项目")
            work.enqueue(db, str(message.operation_id), message.text, message.team, 0, files)
    return {"id": project}


class CloneProject(BaseModel):
    operation_id: UUID
    title: str = Field(min_length=1, max_length=80)


@app.post("/api/versions/{version}/clone")
def clone_project(version: int, body: CloneProject, request: Request):
    workspace_request(request)
    title = body.title.strip()
    if not title:
        raise HTTPException(422, "请输入项目名称")
    target, origin = body.operation_id.hex, projects.current.get()
    with closing(connect("default")) as hub, hub:
        hub.execute("BEGIN IMMEDIATE")
        registered = hub.execute("SELECT deleted FROM projects WHERE id=?", (target,)).fetchone()
        if registered and registered["deleted"]:
            raise HTTPException(410, "对话已删除")
        with closing(connect(origin)) as source:
            snapshot = source.execute("SELECT id,files,status,js,css,error FROM versions WHERE id=?", (version,)).fetchone()
        if not snapshot:
            raise HTTPException(404, "来源版本不存在")
        if not registered:
            if hub.execute("SELECT 1 FROM project_links WHERE prefix=?", ("p-"+target,)).fetchone():
                raise HTTPException(409, "项目预览地址已占用")
            initialize_project(target)
        with closing(connect(target)) as db, db:
            previous = db.execute("SELECT project,version,title FROM clone_origin").fetchone()
            if previous and tuple(previous) != (origin,version,title):
                raise HTTPException(409, "该操作编号已用于另一次克隆")
            if not previous:
                if registered or db.execute("SELECT 1 FROM messages LIMIT 1").fetchone():
                    raise HTTPException(409, "该操作编号已用于已有项目")
                caption = versions.seed_clone(db,snapshot,origin,title)
                work.log(db,None,"system","version",caption,1)
        # 快照与来源标记先在同一事务落库。重试可补登记目录，不会覆盖新项目后来的编辑。
        if not registered:
            hub.execute("INSERT INTO projects(id,title) VALUES(?,?)", (target,title))
    return {"id":target}


@app.put("/api/projects/{project}/favorite")
def set_favorite(project: str, body: Favorite, request: Request):
    workspace_request(request)
    with closing(connect("default")) as db, db:
        if not db.execute("UPDATE projects SET favorite=? WHERE id=? AND deleted=0", (body.favorite, project)).rowcount:
            raise HTTPException(404, "项目不存在")
    return {"favorite":body.favorite}


class RenameProject(BaseModel):
    title: str = Field(min_length=1, max_length=80)


@app.patch("/api/projects/{project}")
def rename_project(project: str, body: RenameProject, request: Request):
    workspace_request(request)
    title = body.title.strip()
    if not title:
        raise HTTPException(422, "请输入对话名称")
    with closing(connect("default")) as db, db:
        if not db.execute("UPDATE projects SET title=? WHERE id=? AND deleted=0", (title,project)).rowcount:
            raise HTTPException(404, "对话不存在")
    return {"title":title}


@app.delete("/api/projects/{project}", status_code=204)
def delete_project(project: str, request: Request):
    workspace_request(request)
    with closing(connect("default")) as db, db:
        if not db.execute("UPDATE projects SET deleted=1 WHERE id=?", (project,)).rowcount:
            raise HTTPException(404, "对话不存在")
    return Response(status_code=204)


@app.get("/api/attachments")
def project_attachments():
    with closing(connect()) as db:
        return attachments.visible(db)


@app.get("/api/attachments/{asset}")
def download_attachment(asset: str):
    with closing(connect()) as db:
        row = attachments.visible(db, asset)
    name = quote(row["path"].split("/")[-1], safe="")
    return Response(row["data"], media_type="application/octet-stream",
                    headers={"Content-Disposition":f"attachment; filename*=UTF-8''{name}",
                             "Cache-Control":"no-store", "X-Content-Type-Options":"nosniff"})


@app.get("/api/health")
def health():
    with closing(connect()) as db:
        db.execute("SELECT 1 FROM messages LIMIT 1").fetchall()
    return {"status": "ok", "storage": "sqlite", "revision": os.getenv("DEPLOY_REVISION", "local")}


@app.get("/api/runtime")
def runtime():
    try:
        with urlopen(f"{AGENT_URL}/health", timeout=3) as response:
            return json.load(response)
    except (OSError, URLError, ValueError) as error:
        raise HTTPException(503, "Agent 运行时尚未就绪") from error


@app.get("/api/project")
def project():
    with closing(connect()) as db:
        db.execute("BEGIN")
        rows = db.execute(f"SELECT {work.PUBLIC} FROM messages ORDER BY id DESC LIMIT 100").fetchall()
        return {"messages": [work.public_message(row) for row in reversed(rows)], "cursor": rows[0]["id"] if rows else 0,
                "preview": PREVIEW_ORIGIN, "artifactOrigin": artifact_origin(), "execution": execution_state(db)}


@app.post("/api/messages")
def add_message(message: NewMessage, request: Request):
    origin = request.headers.get("origin")
    if origin and origin != APP_ORIGIN:
        raise HTTPException(403, "来源与工作台不匹配")
    # 同一次发送可在网络中断后重试，提交和事件共用同一条 SQLite 记录。
    with closing(connect()) as db, db:
        return work.enqueue(db, str(message.operation_id), message.text, message.team, message.anchor,
                            attachments.prepare(message.attachments))


@app.post("/api/runs/{run}/{decision}")
def recover(run: int, decision: str, request: Request):
    if request.headers.get("origin") not in (None, APP_ORIGIN):
        raise HTTPException(403, "来源与工作台不匹配")
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if decision=="stop":
            tools = db.execute("SELECT role,label FROM active_tools WHERE run_id=? ORDER BY rowid",(run,)).fetchall()
            if not db.execute("UPDATE runs SET status='stopped',lease=NULL WHERE id=? AND status IN ('ready','running')",(run,)).rowcount:
                raise HTTPException(409,"任务状态已变化")
            db.execute("UPDATE queue_settings SET paused=1 WHERE id=1")
            db.execute("DELETE FROM active_tools WHERE run_id=?",(run,))
            note = "用户停止执行" + (" · " + "、".join(t["role"]+" "+t["label"] for t in tools) if tools else "")
            work.cards.pause_working(db,run,note)
            work.log(db,run,"system","status",note+"，队列已暂停。")
            return execution_state(db)
        if decision not in ("resume", "skip") or not db.execute(
            "UPDATE runs SET status=? WHERE id=? AND status IN ('failed','interrupted')",
            ("ready" if decision == "resume" else "stopped", run)).rowcount:
            raise HTTPException(409, "任务状态已变化")
        work.log(db, run, "system", "status", "继续这轮" if decision == "resume" else "已结束这轮")
        work.promote(db)
        return execution_state(db)


class QueueCommand(BaseModel):
    attachments: list[Upload] = Field(default_factory=list, max_length=100)
    operation_id: UUID
    action: Literal["pause","play","edit","remove","move","send_item","guide","answer"]
    run: int | None = Field(default=None,gt=0)
    item: int | None = Field(default=None,gt=0)
    before: int | None = Field(default=None,gt=0)
    question: int | None = Field(default=None,gt=0)
    text: str = Field(default="",max_length=2000)
    expected: str | None = Field(default=None,max_length=2000)


@app.post("/api/queue")
def update_queue(body: QueueCommand, request: Request):
    workspace_request(request)
    data = body.model_dump(exclude={"operation_id","attachments"})
    files = attachments.prepare(body.attachments)
    if files:
        if body.action != "guide":
            raise HTTPException(422, "此队列操作不接收附件")
        data["upload_operation"] = str(body.operation_id)
        data["digests"] = {p:v[0] for p,v in files.items()}
    data["text"] = data["text"].strip()
    if body.action in ("guide","answer","edit") and not data["text"]:
        raise HTTPException(422,"请输入内容")
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        def apply():
            if files:
                attachments.save(db, str(body.operation_id), files)
            return lifecycle.control(db,body.action,data,work.log,work.promote,work.route,work.start_run)
        lifecycle.once(db,"user:"+str(body.operation_id),data,apply)
        return execution_state(db)


class SourceEdit(BaseModel):
    operation_id: UUID
    base: int = Field(ge=0)
    epoch: int = Field(ge=0)
    changes: dict[str, str | None] = Field(min_length=1, max_length=80)
    choice: Literal["current","mine"] | None = None
    expected: tuple[int,int] | None = None
    continued_from: UUID | None = None


class Restore(BaseModel):
    operation_id: UUID
    current: int
    epoch: int


def workspace_request(request):
    if request.headers.get("origin") not in (None, APP_ORIGIN):
        raise HTTPException(403, "来源与工作台不匹配")


class TrialCreate(BaseModel):
    prefix: str = Field(min_length=1, max_length=63)
    version: int = Field(gt=0)


class TrialChange(BaseModel):
    enabled: bool | None = None
    prefix: str | None = Field(default=None, min_length=1, max_length=63)
    version: int | None = Field(default=None, gt=0)
    redirect: bool = False
    revision: int = Field(gt=0)


class PublicationStatus(BaseModel):
    online: bool
    revision: int = Field(ge=0)


TRIAL_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
WORKBENCH_HOST = urlsplit(APP_ORIGIN).hostname
TRIAL_ORIGIN = urlsplit(APP_ORIGIN if APP_ORIGIN.startswith("https://") else PREVIEW_ORIGIN)
TRIAL_SUFFIX = WORKBENCH_HOST + (f":{TRIAL_ORIGIN.port}" if TRIAL_ORIGIN.port else "")


def artifact_origin():
    project = projects.current.get()
    return PREVIEW_ORIGIN if project == "default" else f"{TRIAL_ORIGIN.scheme}://p-{project}.{TRIAL_SUFFIX}"


def publication_state(db):
    project = projects.current.get()
    return db.execute("""SELECT coalesce((SELECT online FROM publication_settings WHERE project=?),1) AS online,
        coalesce((SELECT revision FROM publication_settings WHERE project=?),0) +
        coalesce((SELECT sum(revision) FROM project_links WHERE project=?),0) AS revision""",
        (project, project, project)).fetchone()


def execution_state(db):
    with closing(connect("default")) as hub:
        entry = hub.execute("SELECT title FROM projects WHERE id=? AND deleted=0", (projects.current.get(),)).fetchone()
        return {**work.state(db), "projectTitle":entry["title"] if entry else None,
                "shareRevision":publication_state(hub)["revision"]}


def trial_list(db):
    rows = db.execute("SELECT prefix,version,enabled,revision FROM project_links WHERE project=? ORDER BY rowid DESC",(projects.current.get(),))
    state = publication_state(db)
    aliases = {}
    for alias in db.execute("""SELECT f.target,f.prefix FROM former_domains f JOIN project_links l
            ON l.prefix=f.target WHERE l.project=? AND f.redirect ORDER BY f.rowid DESC""", (projects.current.get(),)):
        aliases.setdefault(alias["target"], []).append(alias["prefix"])
    return {"suffix": TRIAL_SUFFIX, "online": bool(state["online"]), "revision": state["revision"], "links": [
        {**dict(row), "enabled": bool(row["enabled"]),
         "redirects": aliases.get(row["prefix"], []),
         "url": f"{TRIAL_ORIGIN.scheme}://{row['prefix']}.{TRIAL_SUFFIX}"} for row in rows]}


@app.get("/api/shares")
def list_trials():
    with closing(connect("default")) as db, db:
        db.execute("BEGIN")
        return trial_list(db)


def domain_label(value):
    prefix = value.strip().lower()
    # 留出 ACE 编码前缀，避免浏览器将无效的国际化域名拒绝或显示为另一名称。
    if not TRIAL_LABEL.fullmatch(prefix) or (prefix.startswith("xn--") or projects.PREVIEW_LABEL.fullmatch(prefix)):
        raise HTTPException(422, "此前缀无效或为系统保留，请换一个名称")
    return prefix


def require_built(version):
    with closing(connect()) as source:
        if not source.execute("SELECT 1 FROM versions WHERE id=? AND status='built'", (version,)).fetchone():
            raise HTTPException(409, "只能发布构建成功的版本")


@app.post("/api/shares")
def create_trial(data: TrialCreate, request: Request):
    workspace_request(request)
    prefix = domain_label(data.prefix)
    with closing(connect("default")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT version,project FROM project_links WHERE prefix=?", (prefix,)).fetchone()
        if existing and existing["project"] != projects.current.get():
            raise HTTPException(409, "此前缀已由其他项目使用")
        if existing and existing[0] != data.version:
            raise HTTPException(409, f"此前缀已固定到 V{existing[0]}，请换一个前缀")
        if not existing:
            if db.execute("SELECT 1 FROM former_domains WHERE prefix=?", (prefix,)).fetchone():
                raise HTTPException(409, "此前缀已被保留，请更换地址")
            require_built(data.version)
            db.execute("INSERT INTO project_links(prefix,version,project) VALUES(?,?,?)", (prefix, data.version, projects.current.get()))
        return trial_list(db)


@app.patch("/api/publication/status")
def set_publication_status(data: PublicationStatus, request: Request):
    workspace_request(request)
    with closing(connect("default")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        state = publication_state(db)
        if data.revision != state["revision"]:
            raise HTTPException(409, "发布设置已变更，请核对后重试")
        project = projects.current.get()
        if not db.execute("SELECT 1 FROM project_links WHERE project=?", (project,)).fetchone():
            raise HTTPException(409, "请先发布一个版本")
        db.execute("""INSERT INTO publication_settings VALUES(?,?,1) ON CONFLICT(project)
            DO UPDATE SET online=excluded.online,revision=revision+1""", (project, data.online))
        return trial_list(db)


@app.patch("/api/shares/{prefix}")
def change_trial(prefix: str, data: TrialChange, request: Request):
    workspace_request(request)
    with closing(connect("default")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM project_links WHERE prefix=? AND project=?", (prefix, projects.current.get())).fetchone()
        if not row:
            raise HTTPException(404, "试玩链接不存在")
        if row["revision"] != data.revision:
            raise HTTPException(409, "域名已被更新，请核对最新设置后重试")
        target = domain_label(data.prefix) if data.prefix is not None else prefix
        version = data.version if data.version is not None else row["version"]
        enabled = data.enabled if data.enabled is not None else bool(row["enabled"])
        if version != row["version"]:
            require_built(version)
        if target != prefix:
            taken = db.execute("SELECT 1 FROM project_links WHERE prefix=?", (target,)).fetchone()
            former = db.execute("SELECT target FROM former_domains WHERE prefix=?", (target,)).fetchone()
            if taken or (former and former["target"] != prefix):
                raise HTTPException(409, "此前缀已被使用，请更换地址")
            # 旧地址始终属于原作品，启用的重定向直接指向新地址，避免多次改名形成跳转链。
            db.execute("DELETE FROM former_domains WHERE prefix=?", (target,))
            db.execute("UPDATE former_domains SET target=? WHERE target=?", (target, prefix))
            db.execute("INSERT INTO former_domains VALUES(?,?,?)", (prefix, target, data.redirect))
            db.execute("""UPDATE former_domains SET redirect=0 WHERE rowid IN
                (SELECT rowid FROM former_domains WHERE target=? AND redirect ORDER BY rowid DESC LIMIT -1 OFFSET 2)""", (target,))
        if (target,version,enabled) != (prefix,row["version"],bool(row["enabled"])):
            db.execute("UPDATE project_links SET prefix=?,version=?,enabled=?,revision=revision+1 WHERE prefix=?",
                       (target, version, enabled, prefix))
        return trial_list(db)


def trial_prefix(host):
    # Caddy 的证书许可请求和作品请求使用同一套域名边界。
    prefix, _, suffix = host.lower().partition(".")
    if suffix != WORKBENCH_HOST or not TRIAL_LABEL.fullmatch(prefix):
        raise HTTPException(404)
    return prefix


@app.get("/internal/trial-certificate")
def trial_certificate(domain: str):
    prefix = trial_prefix(domain)
    preview = projects.PREVIEW_LABEL.fullmatch(prefix)
    with closing(connect("default")) as hub:
        if not ((preview and project_exists(preview[1])) or
                hub.execute("SELECT 1 FROM project_links WHERE prefix=? UNION ALL SELECT 1 FROM former_domains WHERE prefix=?",
                            (prefix,prefix)).fetchone()):
            raise HTTPException(404)
    return Response(status_code=204)


@app.get("/api/versions")
def version_list():
    with closing(connect()) as db:
        return versions.summaries(db)


@app.get("/api/versions/head")
def version_head():
    with closing(connect()) as db:
        db.execute("BEGIN")
        return {**versions.state(db), "artifactOrigin": artifact_origin()}


@app.post("/api/versions")
def edit_source(edit: SourceEdit, request: Request):
    workspace_request(request)
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        key = "edit:"+str(edit.operation_id)
        digest, previous = versions.replay(db,key,edit.model_dump(mode="json"))
        if previous:
            return {**previous,"head":versions.state(db),"snapshot":versions.source(db,previous["id"],True)}
        original = dict(versions.source(db,edit.base,True)["files"])
        if edit.continued_from:
            # 保存请求在途时仍允许继续输入。下一批只应用相对上次实际输入的新增改动。
            prev = db.execute("""SELECT i.changes,o.result FROM editor_inputs i
                JOIN source_operations o ON i.key=o.key WHERE i.key=?""",("edit:"+str(edit.continued_from),)).fetchone()
            if not prev or json.loads(prev["result"])["id"] != edit.base:
                raise HTTPException(409,"续写基线不存在，请重新读取")
            for p,v in json.loads(prev["changes"]).items():
                if p in edit.changes and v is not None:
                    original[p] = v
        files = dict(original)
        for path, value in edit.changes.items():
            if value is None:
                files.pop(path,None)
            else:
                files[path] = value
        saved = versions.save(db,edit.base,edit.epoch,files,0,edit.choice,list(edit.expected or []),original)
        if saved["created"]:
            work.log(db,None,"system","version",f"手动修改已保存为 V{saved['id']}",saved["id"])
        versions.remember(db,key,digest,saved)
        db.execute("INSERT INTO editor_inputs VALUES(?,?)",(key,json.dumps(edit.changes,ensure_ascii=False)))
        return {**saved,"head":versions.state(db),"snapshot":versions.source(db,saved["id"],True)}


@app.post("/api/versions/{version}/restore")
def restore_version(version: int, action: Restore, request: Request):
    workspace_request(request)
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        key = "restore:"+str(action.operation_id)
        digest, previous = versions.replay(db,key,action.model_dump(mode="json")|{"version":version})
        if previous:
            return previous
        if not db.execute("SELECT 1 FROM versions WHERE id=?",(version,)).fetchone():
            raise HTTPException(404,"找不到历史版本")
        current = versions.head(db)
        if (current["version"],current["epoch"]) != (action.current,action.epoch):
            raise HTTPException(409,"当前版本已变化，请核对后再恢复")
        if version != current["version"]:
            db.execute("UPDATE project_head SET version=?,epoch=epoch+1,revision=revision+1",(version,))
            work.log(db,None,"system","restore",f"已从 V{current['version']} 恢复到 V{version}",version)
        return versions.remember(db,key,digest,versions.state(db))


@app.get("/api/versions/{version}")
def version_source(version: int, details: bool = True):
    with closing(connect()) as db:
        db.execute("BEGIN")
        return versions.detail(db,version) if details else versions.source(db,version,True)


@app.post("/internal/builds/claim")
def claim_build():
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT version FROM manual_builds WHERE until<? ORDER BY version LIMIT 1",(time.time(),)).fetchone()
        if row:
            token = str(uuid4())
            db.execute("UPDATE manual_builds SET token=?,until=? WHERE version=?",(token,time.time()+120,row[0]))
            return {"version":row[0],"token":token,"files":versions.source(db,row[0])["files"]}


@app.post("/internal/builds/{version}")
def finish_build(version: int, result: dict):
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("DELETE FROM manual_builds WHERE version=? AND token=?",(version,result["token"])).rowcount:
            error = result.get("error")
            db.execute("UPDATE versions SET status=?,js=?,css=?,error=? WHERE id=?",
                       ("error" if error else "built",result.get("js"),result.get("css"),error,version))
        return {"version":version}


@app.get("/api/tasks/{task}")
def task_card(task: int):
    with closing(connect()) as db:
        db.execute("BEGIN")
        return work.cards.detail(db, task)


# 内网工作进程使用单轮租约。公网代理只开放 /api 与预览的三种静态产物。
@app.post("/internal/claim")
def claim():
    with closing(connect()) as db, db:
        return work.claim(db)


last_claimed = {}


@app.post("/internal/jobs/{kind}")
def claim_project_job(kind:str):
    if kind not in ("run","build"):
        raise HTTPException(404)
    ids = project_ids()
    last = last_claimed.get(kind)
    start = ids.index(last)+1 if last in ids else 0
    for project in ids[start:] + ids[:start]:
        with closing(connect(project)) as db:
            if kind == "run":
                pending = db.execute("SELECT 1 FROM runs WHERE status='ready' OR (status='running' AND touched<?) LIMIT 1",
                                     (time.time()-60,)).fetchone()
            else:
                pending = db.execute("SELECT 1 FROM manual_builds WHERE until<? LIMIT 1",(time.time(),)).fetchone()
        if pending:
            token = projects.current.set(project)
            try:
                job = claim() if kind == "run" else claim_build()
                if job:
                    last_claimed[kind] = project
                    return {**job, "project":project}
            finally:
                projects.current.reset(token)


@app.post("/internal/runs/{run}/{op}")
def act(run: int, op: str, data: dict):
    with closing(connect()) as db, db:
        return work.action(db, run, data.pop("lease", ""), op, data)


def artifact_response(db, version, asset, cache):
    fields = {"index.html": ("id", "text/html"), "app.js": ("js", "text/javascript"), "app.css": ("css", "text/css")}
    if asset not in fields:
        raise HTTPException(404)
    field, mime = fields[asset]
    row = db.execute(f"SELECT {field} FROM versions WHERE id=? AND status='built'", (version,)).fetchone()
    if not row:
        raise HTTPException(404)
    body = row[0] if asset != "index.html" else work.PAGE
    return Response(body, media_type=mime, headers={"Cache-Control": cache})


@app.get("/v/{version}/{asset}")
def artifact(version: int, asset: str):
    with closing(connect()) as db:
        return artifact_response(db, version, asset, "public, max-age=31536000, immutable")


@app.get("/internal/trial/{asset:path}")
def trial_artifact(asset: str, request: Request):
    prefix = trial_prefix(request.url.hostname or "")
    with closing(connect("default")) as db:
        row = db.execute("""SELECT l.*,coalesce(s.online,1) AS online FROM project_links l
            LEFT JOIN publication_settings s USING(project) WHERE l.prefix=? OR l.prefix=(
            SELECT target FROM former_domains WHERE prefix=? AND redirect)""", (prefix,prefix)).fetchone()
        if not row:
            raise HTTPException(404)
        if not row["enabled"] or not row["online"] or not project_exists(row["project"]):
            return Response('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
                            '<meta name="viewport" content="width=device-width,initial-scale=1">'
                            '<title>试玩已停用</title><main><h1>试玩已停用</h1>'
                            '<p>作品发布者已关闭这个链接。</p></main></html>',
                            status_code=410, media_type="text/html", headers={"Cache-Control":"no-store"})
        if row["prefix"] != prefix:
            if asset not in ("", "index.html", "app.js", "app.css"):
                raise HTTPException(404)
            return RedirectResponse(f"{TRIAL_ORIGIN.scheme}://{row['prefix']}.{TRIAL_SUFFIX}/{asset}",
                                    status_code=307, headers={"Cache-Control":"no-store"})
        with closing(connect(row["project"])) as source:
            return artifact_response(source, row["version"], asset or "index.html", "no-store")


@app.get("/internal/project-preview/v/{version}/{asset}")
def project_preview(version:int, asset:str, request:Request):
    match = projects.PREVIEW_LABEL.fullmatch(trial_prefix(request.url.hostname or ""))
    if not match or not project_exists(match[1]):
        raise HTTPException(404)
    with closing(connect(match[1])) as db:
        return artifact_response(db, version, asset, "public, max-age=31536000, immutable")


@app.get("/api/checks/{check}/image")
def check_image(check: int):
    with closing(connect()) as db:
        row = db.execute("SELECT image FROM checks WHERE id=?", (check,)).fetchone()
    if not row:
        raise HTTPException(404)
    return Response(row[0], media_type="image/jpeg")


# 缩略图按需拍摄，旧版本也走同一路径。一次只生成一张，以便新的构建和验收穿插执行。
thumbnail_slot = asyncio.Semaphore(1)


def cached_thumbnail(version):
    with closing(connect()) as db:
        row = db.execute("""SELECT t.image FROM versions v LEFT JOIN version_thumbnails t
                            ON t.version=v.id WHERE v.id=? AND v.status='built'""",(version,)).fetchone()
        if not row:
            raise HTTPException(404)
        return row[0]


def capture_thumbnail(version):
    try:
        with urlopen(f"{AGENT_URL}/thumbnail/{version}?project={projects.current.get()}",timeout=40) as response:
            image = response.read()
    except (OSError, URLError) as error:
        raise HTTPException(503,"预览图暂不可用") from error
    with closing(connect()) as db, db:
        db.execute("INSERT OR IGNORE INTO version_thumbnails VALUES(?,?)",(version,image))
    return image


@app.get("/api/versions/{version}/thumbnail")
async def thumbnail(version: int):
    image = await asyncio.to_thread(cached_thumbnail,version)
    if image is None:
        async with thumbnail_slot:
            image = await asyncio.to_thread(cached_thumbnail,version)
            if image is None:
                image = await asyncio.to_thread(capture_thumbnail,version)
    return Response(image,media_type="image/jpeg",headers={"Cache-Control":"public, max-age=31536000, immutable"})


@app.get("/api/versions/{version}/conversation")
def version_conversation(version: int):
    with closing(connect()) as db:
        anchor = db.execute("SELECT min(id) FROM messages WHERE version=? AND kind='version'",(version,)).fetchone()[0]
        if anchor is None:
            return []
        older = db.execute(f"SELECT {work.PUBLIC} FROM messages WHERE id<=? ORDER BY id DESC LIMIT 25",(anchor,)).fetchall()
        newer = db.execute(f"SELECT {work.PUBLIC} FROM messages WHERE id>? ORDER BY id LIMIT 45",(anchor,)).fetchall()
        return [work.public_message(r) for r in [*reversed(older),*newer]]


def messages_since(cursor: int):
    with closing(connect()) as db:
        db.execute("BEGIN")
        rows = db.execute(f"SELECT {work.PUBLIC} FROM messages WHERE id>? ORDER BY id LIMIT 100", (cursor,))
        return [work.public_message(row) for row in rows], execution_state(db)


@app.get("/api/events")
async def events(request: Request, after: int = Query(default=0, ge=0)):
    try:
        cursor = max(after, int(request.headers.get("last-event-id", "0")))
    except ValueError as error:
        raise HTTPException(400, "事件游标无效") from error

    async def stream():
        nonlocal cursor
        idle = 0
        previous = None
        yield ": connected\n\n"
        while not await request.is_disconnected():
            rows, execution = await asyncio.to_thread(messages_since, cursor)
            if execution["projectTitle"] is None:
                yield "event: deleted\ndata: {}\n\n"
                return
            for row in rows:
                cursor = row["id"]
                yield f"id: {cursor}\nevent: message\ndata: {json.dumps(row, ensure_ascii=False)}\n\n"
            if execution != previous:
                previous = execution
                yield f"event: execution\ndata: {json.dumps(execution, ensure_ascii=False)}\n\n"
            if len(rows) == 100:
                continue
            idle = 0 if rows else idle + 1
            if idle >= 15:
                yield ": keepalive\n\n"
                idle = 0
            await asyncio.sleep(1)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
