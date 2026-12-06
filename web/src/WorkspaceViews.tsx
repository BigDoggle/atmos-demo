import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import {
  Box,
  Check,
  ChevronRight,
  CodeXml,
  Copy,
  Download,
  Eye,
  FileCode,
  FileText,
  Folder,
  LayoutGrid,
  List,
  Monitor,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  Waypoints,
} from "lucide-react";
import { IconButton, Mark, readPreference, writePreference } from "./ui";
import type { Snapshot, VersionEditor } from "./useVersionEditor";

const SourceEditor = lazy(() => import("./SourceEditor"));

function downloadSource(file: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], {type:"text/plain;charset=utf-8"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = file.split("/").pop()!;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function CodePanel({ theme, editor, historical }: {
  theme:"dark"|"light"; editor:VersionEditor; historical:Snapshot|null;
}) {
  const source=historical ?? editor.snapshot;
  const [selected,setPath]=useState(()=>readPreference("preview-file") || "src/App.tsx");
  const files=source?.files ?? {};
  const edits=historical ? {} : editor.changes;
  const path=Object.hasOwn(files,selected) ? selected : Object.keys(files)[0];
  const [search, setSearch] = useState("");
  const [tree, setTree] = useState(true);
  const [folder, setFolder] = useState(true);
  const [copied, setCopied] = useState("");
  const [jump,setJump] = useState<{path:string;line:number}|null>(null);
  const oldKey = source?.id ? "drafts-v"+source.id : "preview-drafts";
  // 升级前浏览器内的草稿单独展示，由编辑者决定是否写入共享项目。
  const legacy = useMemo(() => {
    const keys = oldKey === "preview-drafts" ? [oldKey] : [oldKey,"preview-drafts"];
    return keys.flatMap(key=>{
      try {
        return Object.entries(JSON.parse(readPreference(key) || "{}"))
          .filter((entry):entry is [string,string]=>typeof entry[1]==="string")
          .map(([file,text])=>({key,file,text}));
      } catch {return [];}
    });
  },[oldKey]);
  const errorLocation = source?.error?.match(/(src\/[\w./-]+):(\d+)/);
  const value = edits[path] ?? files[path] ?? "";
  const paths = Object.keys(files).filter((p) =>
    p.toLowerCase().includes(search.toLowerCase()),
  );
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied("已复制");
    } catch {
      setCopied("请选中代码后复制");
    }
  }
  useEffect(() => {
    setCopied("");
  }, [path, value]);
  function fileButton(p: string) {
    return (
      <button
        key={p}
        className={"file-row " + (path === p ? "active" : "")}
        onClick={() => {
          if (!historical && editor.dirty && !editor.conflict) void editor.flush();
          setPath(p);
          writePreference("preview-file", p);
        }}
      >
        <FileCode size={14} />
        {p.replace(/^src\//, "")}
        {edits[p] !== undefined && <small>●</small>}
      </button>
    );
  }
  if (!source) return <div className="center-empty">{editor.loadError || "正在读取源码"}
    {editor.loadError && <button className="pill" onClick={editor.retryLoad}>重试</button>}</div>;
  return (
    <div className="code-view">
        <aside className="file-tree" inert={!tree} aria-hidden={!tree} id="source-files">
          <div className="file-search">
            <IconButton
              icon={PanelLeftClose}
              label="收起文件树"
              aria-expanded={tree} aria-controls="source-files"
              onClick={() => setTree(false)}
            />
            <label>
              <Search size={13} />
              <input
                aria-label="搜索文件"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="搜索"
              />
            </label>
          </div>
          <div className="file-list">
            {paths.filter(p=>!p.startsWith("src/")).map(fileButton)}
            {paths.some((p) => p.startsWith("src/")) && (
              <>
                <button
                  className="folder-row"
                  aria-expanded={folder || !!search}
                  onClick={() => setFolder(!folder)}
                >
                  <ChevronRight className="folder-chevron" />
                  <Folder size={14} />
                  src
                </button>
                <div className="chat-fold" data-open={folder || !!search} inert={!folder && !search} aria-hidden={!folder && !search}>
                  <div className="fold-clip folder-children">
                    {paths.filter((p) => p.startsWith("src/")).map(fileButton)}
                  </div>
                </div>
              </>
            )}
            {!paths.length && <p className="hint">没有匹配的文件</p>}
          </div>
        </aside>
      <section className="editor">
        <header>
          {!tree && (
            <IconButton
              icon={PanelLeftOpen}
              label="展开文件树"
              aria-expanded={tree} aria-controls="source-files"
              onClick={() => setTree(true)}
            />
          )}
          <span className="file-tab">
            <CodeXml size={14} />
            {path.split("/").pop()}
          </span>
          <span className="spacer" />
          <IconButton
            icon={copied === "已复制" ? Check : Copy}
            label="复制代码"
            onClick={copy}
          />
          <IconButton icon={Download} label="下载文件" onClick={()=>downloadSource(path,value)} />
        </header>
        {legacy.length>0 && <details className="legacy-draft"><summary>本机旧版草稿 · {legacy.length} 个文件</summary>
          {legacy.map(({key,file,text})=><div key={key+":"+file}><span>{key==="preview-drafts"?"初始源码 · ":""}{file}</span>
            {key===oldKey && !historical && Object.hasOwn(files,file) && <button onClick={()=>{setPath(file);editor.change(file,text);}}>应用到编辑器</button>}
            <button onClick={()=>downloadSource(file,text)}>下载草稿</button></div>)}</details>}
        <Suspense fallback={<div className="center-empty">正在打开编辑器</div>}>
          {path ? <SourceEditor
            key={path}
            file={path}
            value={value}
            theme={theme}
            readOnly={!!historical}
            jump={jump?.path===path ? jump:null}
            change={(text)=>{if (!historical) editor.change(path,text);}}
          /> : <div className="center-empty">此版本没有文件</div>}
        </Suspense>
        {source.error && <div className="source-error" role="alert"><pre>{source.error}</pre>
          {errorLocation && Object.hasOwn(files,errorLocation[1]) && <button className="pill" onClick={()=>{
            setPath(errorLocation[1]);setJump({path:errorLocation[1],line:Number(errorLocation[2])});
          }}>定位到第 {errorLocation[2]} 行</button>}</div>}
        {!historical && editor.conflict && <div className="source-conflict" role="alert">
          <b>{editor.conflict.message} · 当前 V{editor.conflict.current}</b>
          {editor.conflict.conflicts.map(c=><div key={c.path}><strong>{c.path}</strong>
            {c.parts.map((part,i)=><div key={i}>当前内容<pre>{part.current ?? "（已删除）"}</pre>我的修改<pre>{part.mine ?? "（删除）"}</pre></div>)}</div>)}
          <button className="pill" onClick={()=>void editor.resolve("current")}>采用当前版本</button>
          <button className="pill" onClick={()=>void editor.resolve("mine")}>使用我的修改</button>
        </div>}
        <footer><span>{copied || (historical ? "历史源码 · 只读" : editor.failure || (editor.conflict ? "等待处理冲突" :
          editor.saving ? "正在保存" : editor.dirty ? "待自动保存" : source.id ? "已保存" : "编辑后自动保存"))}</span>
          {editor.failure && !historical && <button onClick={()=>void editor.flush()}>重试保存</button>}
          <span>{source.id ? "源码 V"+source.id : "初始源码"}</span></footer>
      </section>
    </div>
  );
}

export function AssetsPanel() {
  const [list, setList] = useState(false);
  const [search, setSearch] = useState("");
  return (
    <section className="assets-view">
      <header>
        <IconButton
          icon={LayoutGrid}
          label="网格视图"
          aria-pressed={!list}
          onClick={() => setList(false)}
        />
        <IconButton
          icon={List}
          label="列表视图"
          aria-pressed={list}
          onClick={() => setList(true)}
        />
        <label>
          <Search size={14} />
          <input
            aria-label="搜索素材"
            placeholder="搜索素材"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
      </header>
      <span className="filter-chip">全部</span>
      <div className="center-empty">
        <Box size={32} />
        <p>{search ? "没有匹配的素材" : "暂无资源"}</p>
      </div>
    </section>
  );
}

export function Overview({
  preview,
  model,
  thinking,
  searchRoles,
  showCode,
  showPreview,
}: {
  preview: string;
  model?: string;
  thinking?: string;
  searchRoles?: string[];
  showCode: () => void;
  showPreview: () => void;
}) {
  return (
    <section className="overview">
      <div className="overview-head">
        <span className="app-mark">
          <Mark />
        </span>
        <div>
          <h2>共享工作台</h2>
          <span>{location.host}</span>
        </div>
      </div>
      <h3>管理</h3>
      <div className="management">
        <button onClick={showPreview}>
          <Eye />
          <span>
            应用预览<small>打开当前应用</small>
          </span>
          <ChevronRight />
        </button>
        <button onClick={showCode}>
          <FileText />
          <span>
            项目文件<small>查看与编辑共享源码</small>
          </span>
          <ChevronRight />
        </button>
      </div>
      <h3>项目详情</h3>
      <dl>
        <dt>
          <Monitor /> 预览地址
        </dt>
        <dd>
          {preview && (
            <a href={preview} target="_blank" rel="noreferrer">
              {new URL(preview).host}
            </a>
          )}
        </dd>
        <dt>
          <Waypoints /> 模型
        </dt>
        <dd>{model || "暂不可用"}</dd>
        {thinking && <><dt><Waypoints /> 思考强度</dt><dd>{thinking}</dd></>}
        {searchRoles && <><dt><Search /> 联网搜索</dt><dd>{searchRoles.length ? searchRoles.join("、") : "已关闭"}</dd></>}
      </dl>
    </section>
  );
}
