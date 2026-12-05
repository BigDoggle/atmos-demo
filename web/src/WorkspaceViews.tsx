import { lazy, Suspense, useEffect, useState } from "react";
import {
  Box,
  Check,
  ChevronDown,
  ChevronRight,
  CodeXml,
  Copy,
  Download,
  Eye,
  FileCode,
  FileText,
  Folder,
  History,
  LayoutGrid,
  List,
  Monitor,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  Waypoints,
} from "lucide-react";
import { IconButton, Mark, readPreference, writePreference } from "./ui";
import entry from "../preview.html?raw";
import component from "./preview.tsx?raw";
import stylesheet from "./preview.css?raw";

const exampleFiles: Record<string, string> = {
  "preview.html": entry,
  "src/preview.tsx": component,
  "src/preview.css": stylesheet,
};

const SourceEditor = lazy(() => import("./SourceEditor"));

export function CodePanel({ theme, version }: { theme: "dark" | "light"; version:number }) {
  const [source, setSource] = useState<{version:number; files:Record<string,string>}>();
  const [error, setError] = useState(false);
  useEffect(() => {
    if (!version) return;
    const controller = new AbortController();
    setError(false);
    fetch("/api/versions/"+version,{signal:controller.signal}).then(async r => {
      if (!r.ok) throw Error();
      const result = await r.json();
      if (!controller.signal.aborted) setSource({version,files:result.files});
    }).catch(()=>{if (!controller.signal.aborted) setError(true);});
    return () => controller.abort();
  },[version]);
  if (version && source?.version !== version) return <div className="center-empty">{error ? "源码读取失败" : "正在读取源码"}</div>;
  const files = version ? source!.files : exampleFiles;
  if (!Object.keys(files).length) return <div className="center-empty">这个源码版本没有文件</div>;
  return <SourceFiles key={version} theme={theme} version={version} files={files} />;
}

function SourceFiles({theme,version,files}:{theme:"dark"|"light"; version:number; files:Record<string,string>}) {
  const draftKey = version ? "drafts-v"+version : "preview-drafts";
  const [path, setPath] = useState(() => {
    const last = readPreference("preview-file");
    return last && Object.hasOwn(files, last) ? last : version ? Object.keys(files)[0] : "src/preview.tsx";
  });
  const [edits, setEdits] = useState<Record<string, string>>(() => {
    try {
      const value = JSON.parse(readPreference(draftKey) || "{}");
      return Object.fromEntries(
        Object.entries(value).filter(
          ([k, v]) => Object.hasOwn(files, k) && typeof v === "string",
        ),
      ) as Record<string, string>;
    } catch {
      return {};
    }
  });
  const [search, setSearch] = useState("");
  const [tree, setTree] = useState(true);
  const [folder, setFolder] = useState(true);
  const [copied, setCopied] = useState("");
  const value = edits[path] ?? files[path];
  const paths = Object.keys(files).filter((p) =>
    p.toLowerCase().includes(search.toLowerCase()),
  );
  function update(text: string) {
    const next = { ...edits };
    if (text === files[path]) delete next[path];
    else next[path] = text;
    setEdits(next);
    writePreference(draftKey, JSON.stringify(next));
  }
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
  function download() {
    const url = URL.createObjectURL(
      new Blob([value], { type: "text/plain;charset=utf-8" }),
    );
    const a = document.createElement("a");
    a.href = url;
    a.download = path.split("/").pop()!;
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  function fileButton(p: string) {
    return (
      <button
        key={p}
        className={"file-row " + (path === p ? "active" : "")}
        onClick={() => {
          setPath(p);
          writePreference("preview-file", p);
        }}
      >
        <FileCode size={14} />
        {p.split("/").pop()}
        {edits[p] !== undefined && <small>●</small>}
      </button>
    );
  }
  return (
    <div className="code-view">
      {tree && (
        <aside className="file-tree">
          <div className="file-search">
            <IconButton
              icon={PanelLeftClose}
              label="收起文件树"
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
            {paths.includes("preview.html") && fileButton("preview.html")}
            {paths.some((p) => p.startsWith("src/")) && (
              <>
                <button
                  className="folder-row"
                  aria-expanded={folder || !!search}
                  onClick={() => setFolder(!folder)}
                >
                  {folder || search ? <ChevronDown /> : <ChevronRight />}
                  <Folder size={14} />
                  src
                </button>
                {(folder || search) && (
                  <div className="folder-children">
                    {paths.filter((p) => p.startsWith("src/")).map(fileButton)}
                  </div>
                )}
              </>
            )}
            {!paths.length && <p className="hint">没有匹配的文件</p>}
          </div>
        </aside>
      )}
      <section className="editor">
        <header>
          {!tree && (
            <IconButton
              icon={PanelLeftOpen}
              label="展开文件树"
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
          <IconButton icon={Download} label="下载文件" onClick={download} />
        </header>
        <Suspense fallback={<div className="center-empty">正在打开编辑器</div>}>
          <SourceEditor
            key={path}
            file={path}
            value={value}
            theme={theme}
            change={update}
          />
        </Suspense>
        <footer>
          {copied ||
            (edits[path] !== undefined
              ? "草稿已保存在此浏览器"
              : version ? "源码 V"+version : "预览示例源码")}
          <span title="此阶段的修改仅保存在此浏览器。">本机草稿</span>
        </footer>
      </section>
    </div>
  );
}

export function HistoryPanel({ close, version }: { close: () => void; version:number }) {
  return (
    <section className="history-panel">
      <header>
        <h2>历史记录</h2>
        <IconButton
          icon={PanelLeftClose}
          label="关闭历史记录"
          onClick={close}
        />
      </header>
      <div className="history-tab">版本</div>
      <div className="center-empty">
        <History size={28} />
        <p>{version ? "当前源码版本 V"+version : "还没有代码版本"}</p>
      </div>
    </section>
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
            项目文件<small>查看源码与本机草稿</small>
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
