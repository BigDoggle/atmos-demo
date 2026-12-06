"""项目目录与请求作用域。原项目沿用原 SQLite 文件及其所有历史编号。"""
import re
from starlette.exceptions import HTTPException
from contextvars import ContextVar
from starlette.responses import JSONResponse

current = ContextVar("project", default="default")
ID = re.compile("[0-9a-f]{32}")
PREVIEW_LABEL = re.compile("p-([0-9a-f]{32})")


def initialize_catalog(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, favorite INTEGER NOT NULL DEFAULT 0,
            created TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')));
        INSERT OR IGNORE INTO projects(id,title) VALUES('default','共享工作台');
        CREATE TABLE IF NOT EXISTS project_links (
            prefix TEXT PRIMARY KEY, project TEXT NOT NULL, version INTEGER NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1, revision INTEGER NOT NULL DEFAULT 1);
        CREATE INDEX IF NOT EXISTS links_by_project ON project_links(project);
        CREATE TABLE IF NOT EXISTS publication_settings (
            project TEXT PRIMARY KEY, online INTEGER NOT NULL, revision INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS former_domains (
            prefix TEXT PRIMARY KEY, target TEXT NOT NULL, redirect INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS former_domains_by_target ON former_domains(target);
        INSERT OR IGNORE INTO project_links(prefix,project,version,enabled,revision)
            SELECT prefix,'default',version,enabled,revision FROM trial_links
            WHERE prefix NOT IN (SELECT prefix FROM former_domains);
    """)
    if "deleted" not in {r[1] for r in db.execute("PRAGMA table_info(projects)")}:
        db.execute("ALTER TABLE projects ADD COLUMN deleted INTEGER NOT NULL DEFAULT 0")


class ProjectScope:
    """保留现有 API 和租约语义。请求、SSE 及其工作线程继承同一个项目。"""

    def __init__(self, app, exists):
        self.app = app
        self.exists = exists

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        project = "default"
        if path.startswith("/p/"):
            project, _, tail = path[3:].partition("/")
            # 末尾斜线直接匹配同一资源，避免框架重定向时丢失项目路径。
            resource = "/" + tail.rstrip("/")
            if not ID.fullmatch(project) or not self.exists(project) or not resource.startswith(("/api/", "/internal/", "/v/")):
                return await JSONResponse({"detail":"项目不存在"}, status_code=404)(scope, receive, send)
            scope = {**scope, "path":resource, "raw_path":resource.encode()}
        elif (path.startswith(("/api/", "/v/", "/internal/")) and
              not (path in ("/api/health", "/api/runtime", "/api/projects", "/internal/trial-certificate")
                   or path.startswith(("/api/projects/", "/internal/jobs/", "/internal/trial/", "/internal/project-preview/")))
              and not self.exists(project)):
            return await JSONResponse({"detail":"对话已删除"}, status_code=410)(scope, receive, send)
        if scope.get("method") == "POST" and scope["path"] in ("/api/messages", "/api/projects", "/api/queue"):
            # 在 JSON 解码前限制整个请求，流式传输与带 Content-Length 的请求使用相同上限。
            limit = 24 * 1024 * 1024
            original_receive = receive
            received = 0
            async def receive():
                nonlocal received
                event = await original_receive()
                received += len(event.get("body", b""))
                if received > limit:
                    raise HTTPException(413, "上传内容过大")
                return event
        # HTTP 连接可在上一请求退出前分派下一请求；根路径也要设置自己的项目。
        token = current.set(project)
        try:
            await self.app(scope, receive, send)
        finally:
            current.reset(token)
