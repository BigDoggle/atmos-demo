"""共享源码指针、不可变快照和基于编辑起点的三方合并。"""
import difflib
import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

from fastapi import HTTPException


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS project_head(
          singleton INTEGER PRIMARY KEY CHECK(singleton=1), version INTEGER NOT NULL,
          epoch INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 0);
        INSERT OR IGNORE INTO project_head(singleton,version) SELECT 1,coalesce(max(id),0) FROM versions;
        CREATE TABLE IF NOT EXISTS source_operations(key TEXT PRIMARY KEY, digest TEXT NOT NULL, result TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS editor_inputs(key TEXT PRIMARY KEY, changes TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS manual_builds(version INTEGER PRIMARY KEY, token TEXT, until REAL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS version_thumbnails(version INTEGER PRIMARY KEY, image BLOB NOT NULL);
        CREATE TABLE IF NOT EXISTS clone_origin (
            singleton INTEGER PRIMARY KEY CHECK(singleton=1), project TEXT NOT NULL,
            version INTEGER NOT NULL, title TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS version_messages ON messages(version,kind);
        CREATE TRIGGER IF NOT EXISTS source_built AFTER UPDATE OF status ON versions BEGIN
          UPDATE project_head SET revision=revision+1; END;
        CREATE TRIGGER IF NOT EXISTS source_review AFTER INSERT ON reviews BEGIN
          UPDATE project_head SET revision=revision+1; END;
        CREATE TRIGGER IF NOT EXISTS source_check AFTER INSERT ON checks BEGIN
          UPDATE project_head SET revision=revision+1; END;
    """)
    if "caption" not in {r[1] for r in db.execute("PRAGMA table_info(versions)")}:
        db.execute("ALTER TABLE versions ADD COLUMN caption TEXT")
        for row in db.execute("SELECT id,parent,files FROM versions WHERE run_id=0"):
            parent = source(db,row["parent"],True)["files"]
            db.execute("UPDATE versions SET caption=? WHERE id=?", (edit_caption(parent,json.loads(row["files"])),row["id"]))


def edit_caption(before, after):
    paths = [p for p in sorted(before.keys() | after.keys()) if before.get(p) != after.get(p)]
    names = "、".join(p.rsplit("/",1)[-1] for p in paths[:2])
    if not names:
        return "编辑源码"
    return "修改 " + names + (f" 等 {len(paths)} 个文件" if len(paths)>2 else "")


@lru_cache
def starter():
    folder = Path(__file__).with_name("starter")
    if not folder.exists():
        folder = Path(__file__).resolve().parents[1] / "web" / "src"
    return {"src/App.tsx": (folder / "StarterApp.tsx").read_text(encoding="utf-8"),
            "src/preview.css": (folder / "preview.css").read_text(encoding="utf-8")}


def source(db, version, manual=False):
    if version == 0:
        return {"id": 0, "parent": 0, "status": "empty", "files": starter() if manual else {}, "error": None}
    row = db.execute("SELECT id,parent,status,files,error FROM versions WHERE id=?", (version,)).fetchone()
    if not row:
        raise HTTPException(404, "源码版本不存在")
    return {**dict(row), "files": json.loads(row["files"])}


def head(db):
    return db.execute("SELECT * FROM project_head WHERE singleton=1").fetchone()


def state(db):
    current = head(db)
    # 恢复旧版本后，回退预览和验收仅在当前分支的父链中寻找。
    lineage = db.execute("""WITH RECURSIVE lineage(id,parent,status) AS (
        SELECT id,parent,status FROM versions WHERE id=? UNION ALL
        SELECT v.id,v.parent,v.status FROM versions v JOIN lineage l ON v.id=l.parent)
        SELECT coalesce(max(CASE WHEN status='built' THEN id END),0),
               coalesce(max(CASE WHEN EXISTS(SELECT 1 FROM reviews r WHERE r.version=lineage.id) THEN id END),0)
        FROM lineage""", (current["version"],)).fetchone()
    return {"version": current["version"], "previewVersion": lineage[0], "reviewVersion": lineage[1],
            "epoch": current["epoch"], "historyRevision": current["revision"]}


def edits(base, side):
    return [(a, b, side[c:d]) for op, a, b, c, d in difflib.SequenceMatcher(None, base, side).get_opcodes()
            if op != "equal"]


def apply_slice(base, start, end, changes):
    out = []
    for a, b, replacement in changes:
        out.extend(base[start:a])
        out.extend(replacement)
        start = b
    out.extend(base[start:end])
    return "".join(out)


def merge_text(base, remote, local, prefer_local, conflicts, lines=True):
    # 先按行独立合并；仅在同一行块都有改动时进一步按字符合并。
    if lines:
        base, remote, local = (v.splitlines(keepends=True) for v in (base, remote, local))
    changes = sorted([(a,b,0,s) for a,b,s in edits(base, remote)] +
                     [(a,b,1,s) for a,b,s in edits(base, local)], key=lambda e: (e[0],e[1],e[2]))
    pos = i = 0
    out = []
    while i < len(changes):
        start = end = changes[i][0]
        sides = [[], []]
        while i < len(changes):
            a, b, side, val = changes[i]
            if (sides[0] or sides[1]) and a >= end and not (a == b == start == end):
                break
            sides[side].append((a,b,val))
            end = max(b,end)
            i += 1
        out.extend(base[pos:start])
        current, mine = (apply_slice(base,start,end,s) for s in sides)
        if not sides[0] or current == mine:
            out.append(mine)
        elif not sides[1]:
            out.append(current)
        elif lines:
            out.append(merge_text("".join(base[start:end]), current, mine, prefer_local, conflicts, False))
        else:
            conflicts.append({"current": current, "mine": mine})
            out.append(mine if prefer_local else current)
        pos = end
    out.extend(base[pos:])
    return "".join(out)


def validate(files):
    if len(files) > 80 or len(json.dumps(files, ensure_ascii=False).encode()) > 1_000_000:
        raise HTTPException(422, "作品超过 80 个文件或 1 MB")
    if any(not re.fullmatch(r"src/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.(?:tsx?|jsx?|css)", p)
           or not isinstance(v,str) for p,v in files.items()):
        raise HTTPException(422, "文件必须是 src/ 下的 TS、JS、JSX、TSX 或 CSS 源码")


def replay(db, key, payload):
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    row = db.execute("SELECT digest,result FROM source_operations WHERE key=?", (key,)).fetchone()
    if row and row["digest"] != digest:
        raise HTTPException(409, "操作编号已用于另一份修改")
    return digest, json.loads(row["result"]) if row else None


def remember(db, key, digest, result):
    db.execute("INSERT INTO source_operations VALUES(?,?,?)", (key,digest,json.dumps(result,ensure_ascii=False)))
    return result


def save(db, base, epoch, proposed, run, choice=None, expected=None, original=None):
    manual = run == 0
    current = head(db)
    version = current["version"]
    latest = source(db, version, manual)
    if original is None:
        original = source(db, base, manual)["files"]
    validate(proposed)
    changed_epoch = epoch != current["epoch"]
    confirmed = expected == [version, current["epoch"]]
    if changed_epoch and not (manual and choice and confirmed):
        raise HTTPException(409, {"message":"项目已恢复版本，请核对当前源码", "current":version,
                                  "epoch":current["epoch"], "restored":True, "conflicts":[]})
    result = dict(latest["files"])
    conflicts = []
    for path in sorted(original.keys() | proposed.keys()):
        old, mine, theirs = original.get(path), proposed.get(path), result.get(path)
        if mine == old or mine == theirs:
            continue
        if theirs == old:
            merged = mine
        else:
            issues = []
            if all(isinstance(x,str) for x in (old,mine,theirs)):
                merged = merge_text(old,theirs,mine,choice=="mine",issues)
            else:
                issues.append({"current":theirs,"mine":mine})
                merged = mine if choice == "mine" else theirs
            if issues:
                conflicts.append({"path":path,"parts":issues})
        if merged is None:
            result.pop(path,None)
        else:
            result[path] = merged
    if conflicts and manual and not (choice and confirmed):
        raise HTTPException(409, {"message":"修改位置冲突", "current":version,"epoch":current["epoch"],"conflicts":conflicts})
    validate(result)
    data = {"id":version,"status":latest["status"],"created":False,"epoch":current["epoch"],
            "conflicts":[c["path"] for c in conflicts]}
    if result != latest["files"]:
        caption = edit_caption(latest["files"],result) if manual else None
        data["id"] = db.execute("INSERT INTO versions(parent,run_id,files,status,caption) VALUES(?,?,?,'saved',?)",
                                (version,run,json.dumps(result,ensure_ascii=False,sort_keys=True),caption)).lastrowid
        db.execute("UPDATE project_head SET version=?,revision=revision+1", (data["id"],))
        if manual:
            db.execute("INSERT INTO manual_builds(version) VALUES(?)",(data["id"],))
        data.update(created=True,status="saved")
    return data


def seed_clone(db, snapshot, origin, title):
    """只复制所选快照。新项目的版本号、任务和角色会话各自重新开始。"""
    caption = f"从 V{snapshot['id']} 克隆"
    db.execute("INSERT INTO clone_origin VALUES(1,?,?,?)", (origin,snapshot["id"],title))
    db.execute("""INSERT INTO versions(id,parent,run_id,files,status,js,css,error,caption)
                  VALUES(1,0,0,?,?,?,?,?,?)""",
               (snapshot["files"],snapshot["status"],snapshot["js"],snapshot["css"],snapshot["error"],caption))
    db.execute("UPDATE project_head SET version=1,revision=revision+1")
    if snapshot["status"] == "saved":
        db.execute("INSERT INTO manual_builds(version) VALUES(1)")
    return caption


def summaries(db):
    rows = db.execute("""SELECT v.id,v.parent,v.status,v.error,v.caption,
        CASE WHEN v.id=1 AND EXISTS(SELECT 1 FROM clone_origin) THEN '版本克隆'
             WHEN v.run_id=0 THEN '手动修改' ELSE 'Alex' END AS author,
        (SELECT approved FROM reviews WHERE version=v.id ORDER BY id DESC LIMIT 1) AS approved,
        coalesce(t.goal,r.text,'编辑源码') AS goal, m.created_at AS createdAt
        FROM versions v LEFT JOIN runs r ON r.id=v.run_id
        LEFT JOIN messages m ON m.id=(SELECT min(id) FROM messages WHERE version=v.id AND kind='version')
        LEFT JOIN agent_tasks t ON m.task_id=t.id ORDER BY v.id DESC""")
    items = []
    for row in rows:
        item = dict(row)
        goal = re.sub(r"^@\w+\s+", "", item.pop("goal")).strip()
        # 老版本没有独立标题。从当时的派工或用户要求取首句，避免整段提示词铺满卡片。
        item["title"] = item.pop("caption") or re.split(r"[。！？\n]",goal,maxsplit=1)[0][:80] or "编辑源码"
        items.append(item)
    return items


def detail(db, version):
    item = source(db, version, True)
    if version:
        parent = source(db,item["parent"], manual=not db.execute("SELECT run_id FROM versions WHERE id=?",(version,)).fetchone()[0])["files"]
        item["diff"] = {p:"".join(line if line.endswith("\n") else line+"\n\\ No newline at end of file\n"
                         for line in difflib.unified_diff(parent.get(p,"").splitlines(True),item["files"].get(p,"").splitlines(True),
                         fromfile=f"V{item['parent']}/{p}",tofile=f"V{version}/{p}"))
                        for p in sorted(parent.keys()|item["files"].keys()) if parent.get(p)!=item["files"].get(p)}
        item["checks"] = [dict(r) for r in db.execute("SELECT id,role,viewport,ok FROM checks WHERE version=? ORDER BY id",(version,))]
        item["reviews"] = [dict(r) for r in db.execute("SELECT role,approved,reason FROM reviews WHERE version=? ORDER BY id",(version,))]
    return item
