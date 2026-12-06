import { projectFetch, currentRoot, projectRoot, projectId } from "./projectPaths";
import { RecentConversation } from "./RecentConversation";
import { ComposerHint } from "./ComposerHint";
import { filePath } from "./uploads";
import {
  lazy,
  Suspense,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
  type ReactNode,
} from "react";
import { flushSync } from "react-dom";
import { createRoot, hydrateRoot } from "react-dom/client";
import {
  ArrowLeft,
  ArrowUp,
  AudioLines,
  Check,
  ChevronDown,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  CodeXml,
  Copy,
  CornerDownLeft,
  Ellipsis,
  ExternalLink,
  Eye,
  FolderClosed,
  FolderOpen,
  History,
  House,
  LayoutGrid,
  Link2,
  Menu,
  Monitor,
  Moon,
  PanelLeftClose,
  Play,
  Plus,
  Paperclip,
  X,
  RefreshCw,
  Smartphone,
  Square,
  Sun,
  Users,
  AtSign,
} from "lucide-react";
import {
  AssetsPanel,
  CodePanel,
} from "./WorkspaceViews";
import { ConfirmRestore, HistoryPanel, useVersionList, type VersionRow } from "./HistoryPanel";
import { ProjectGallery, useProjectCatalog } from "./ProjectGallery";
import { usePublication, type Domain } from "./usePublication";
import { useVersionEditor, type Snapshot } from "./useVersionEditor";
import { RunQueue } from "./RunQueue";
import { ChatTimeline } from "./ChatTimeline";
import { TaskCard } from "./TaskCard";
import { useSharedProject, type Message } from "./useSharedProject";
import { ChatSkeleton, PreviewPanel, PreviewSkeleton } from "./LoadingPanels";
import emptyPreviewNailong from "./assets/empty-preview-nailong.webp";
import {
  Avatar,
  Dialog,
  IconButton,
  Mark,
  MentionText,
  type DraftComposition,
  members,
  readPreference,
  writePreference,
} from "./ui";
import "@fontsource/ibm-plex-sans/latin-400.css";
import "@fontsource/ibm-plex-sans/latin-500.css";
import "@fontsource/ibm-plex-sans/latin-600.css";
import "./style.css";

// 概览和发布菜单按需加载，让首次打开对话沿用轻量的工作台入口。
const Overview = lazy(()=>import("./PublishPanel").then(m=>({default:m.Overview})));
const PublishPanel = lazy(()=>import("./PublishPanel").then(m=>({default:m.PublishPanel})));
const DomainSettings = lazy(()=>import("./PublishPanel").then(m=>({default:m.DomainSettings})));

type View = "preview" | "overview" | "code" | "assets";
type Popup =
  | "project"
  | "tools"
  | "page"
  | "compose"
  | "mentions"
  | "members"
  | null;
const views = [
  { id: "preview", name: "预览", icon: Eye },
  { id: "overview", name: "概览", icon: LayoutGrid },
  { id: "code", name: "代码", icon: CodeXml },
  { id: "assets", name: "素材", icon: FolderOpen },
] as const;

function ViewToolbar({ view, pick, children }: {
  view: View; pick: (view: View) => void; children: ReactNode;
}) {
  const group = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const node = group.current!;
    const active = node.querySelector<HTMLButtonElement>('.tool[aria-pressed="true"]')!;
    function measure() {
      if (!active.offsetWidth) return;
      node.style.setProperty("--tab-left", active.offsetLeft + "px");
      node.style.setProperty("--tab-width", active.offsetWidth + "px");
      node.dataset.measured = "true";
    }
    measure();
    // 工作区宽度也可能被拖动分栏、打开侧栏或手机切屏改变。
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    for (const tab of node.querySelectorAll(".tool")) observer.observe(tab);
    return () => observer.disconnect();
  }, [view]);
  return <div ref={group} className="tool-group" role="toolbar" aria-label="工作区工具">
    <i className="tool-highlight" aria-hidden="true" />
    {views.map(({ id, name, icon: Icon }) => (
      <button key={id} className={"tool " + (view === id ? "active" : "")}
        aria-pressed={view === id} aria-label={name} title={name} onClick={() => pick(id)}>
        <Icon size={15} />{view === id && <span>{name}</span>}
      </button>
    ))}
    {children}
  </div>;
}

function mentionAtCaret(text: string, caret: number) {
  return /(?<![A-Za-z0-9_@])@([A-Za-z]*)$/.exec(text.slice(0, caret));
}

export function Workbench() {
  const path = typeof location === "undefined" ? "/" : location.pathname.replace(/\/$/, "");
  const home = path === "/home";
  const gallery = path === "/projects";
  const landing = home || gallery;
  const project = useSharedProject(!landing);
  const [view, setView] = useState<View>("preview");
  const [popup, setPopup] = useState<Popup>(null);
  const [modal, setModal] = useState<"share" | "publish" | "domains" | null>(null);
  const [domainToEdit,setDomainToEdit] = useState<Domain|null>(null);
  const [nav, setNav] = useState(()=>landing && window.matchMedia("(min-width:1051px)").matches);
  useLayoutEffect(()=>{
    if (!landing && projectId!=="default" && window.matchMedia("(min-width:1250px)").matches) setNav(true);
  },[landing]);
  const catalog = useProjectCatalog(nav || landing, projectId!=="default");
  const title = project.execution.projectTitle ?? catalog.rows.find(entry=>entry.id===projectId)?.title ?? "共享工作台";
  const filePicker = useRef<HTMLInputElement>(null);
  const folderPicker = useRef<HTMLInputElement>(null);
  const running = !landing && project.execution.active && ["ready","running"].includes(project.execution.active.status);
  const [chat, setChat] = useState(true);
  // 首次打开后保留原生抽屉，让关闭动画和快速重开都沿用同一个节点。
  const [historyOpen, setHistory] = useState<boolean|null>(null);
  const history = historyOpen === true;
  const [historical,setHistorical] = useState<Snapshot|null>(null);
  const [contextMessages,setContextMessages] = useState<Message[]|null>(null);
  const chatMessages = useMemo(()=>{
    if (!contextMessages) return project.items;
    const merged=new Map([...contextMessages,...project.items].map(message=>[message.id,message]));
    return [...merged.values()].sort((a,b)=>a.id-b.id);
  },[contextMessages,project.items]);
  const [chatAnchor,setChatAnchor] = useState<number|null>(null);
  const [restoreTarget,setRestoreTarget] = useState<{row:VersionRow;current:number;epoch:number}|null>(null);
  const [loadingVersion,setLoadingVersion] = useState<number|null>(null);
  const [historyError,setHistoryError] = useState("");
  const selectionRequest = useRef<AbortController|null>(null);
  const publishing = view==="overview" || modal==="publish" || modal==="domains";
  const versionList = useVersionList(project.execution.historyRevision ?? 0,history || publishing || project.execution.version>0);
  const publication = usePublication(publishing,project.execution.shareRevision ?? 0);
  const selectedId = historical?.id ?? project.execution.version;
  const releaseProps = {store:publication,rows:versionList.rows,selected:selectedId,listState:versionList.state,retryVersions:versionList.retry};
  const published = !!publication.data?.links.length || !!project.execution.shareRevision;
  function manageDomains(link:Domain|null) {
    setDomainToEdit(link);pick("overview");setModal("domains");
  }
  const selectedRow = versionList.rows.find(row=>row.id===selectedId);
  useEffect(()=>{
    if (!historical || !selectedRow || historical.status===selectedRow.status) return;
    const controller=new AbortController();
    // 查看正在构建的历史源码时，也能收到该版本随后产生的产物或报错。
    projectFetch("/api/versions/"+historical.id+"?details=false",{signal:controller.signal}).then(async r=>{
      if (!r.ok) return;
      const snapshot:Snapshot=await r.json();
      if (!controller.signal.aborted) setHistorical(snapshot);
    }).catch(()=>{});
    return ()=>controller.abort();
  },[historical,selectedRow]);
  const editor = useVersionEditor(project.execution.version,project.execution.epoch ?? 0,
    project.execution.historyRevision ?? 0,project.historyReady && view === "code" && !historical,project.updateHead);
  const [mobileWork, setMobileWork] = useState(false);
  const [previewOpened, setPreviewOpened] = useState(false);
  const [initialHead, setInitialHead] = useState<{version:number; previewVersion:number; artifactOrigin:string} | null>(null);
  useEffect(() => {
    if (landing || !previewOpened || project.historyReady) return;
    // 聊天快照可能较大；先查轻量版本指针，让已有作品独立就绪。
    const controller = new AbortController();
    projectFetch("/api/versions/head", {signal:controller.signal}).then(async response => {
      if (response.ok) {
        const head = await response.json();
        if (!controller.signal.aborted) setInitialHead(head);
      }
    }).catch(() => {});
    return () => controller.abort();
  }, [landing, previewOpened, project.historyReady]);
  const [viewportWidth, setViewportWidth] = useState(1024);
  const [phone, setPhone] = useState(false);
  const [reload, setReload] = useState(0);
  const [selectedTask, setSelectedTask] = useState<number | null>(null);
  const tasks = project.execution.tasks || [];
  const [team, setTeam] = useState(true);
  const [theme, setTheme] = useState<"dark" | "light">(
    readPreference("theme") === "light" ? "light" : "dark",
  );
  const [width, setWidth] = useState(
    () => Number(readPreference("chat-width")) || 0,
  );
  const [drag, setDrag] = useState(false);
  const [copyHint, setCopyHint] = useState("");
  const input = useRef<HTMLTextAreaElement>(null);
  const mirror = useRef<HTMLDivElement>(null);
  const [memberQuery, setMemberQuery] = useState("");
  const [memberOption, setMemberOption] = useState(0);
  const [composition, setComposition] = useState<DraftComposition | null>(null);
  const matchingMembers = members.filter(([name]) => name.toLowerCase().startsWith(memberQuery));
  const feed = useRef<HTMLDivElement>(null);
  const timeline = useRef<HTMLDivElement>(null);
  const readingVersion = useRef(false);
  const visibleBeforeInsert = useRef<{node:Element;top:number}|null>(null);
  const stage = useRef<HTMLDivElement>(null);
  const form = useRef<HTMLFormElement>(null);
  const toggle = (p: Popup) => setPopup((old) => (old === p ? null : p));

  useLayoutEffect(()=>{
    const container=feed.current;
    if (chatAnchor===null || !container?.clientHeight || (viewportWidth<=740 && mobileWork)) return;
    // 较早的交付可能刚从服务端补入。先保持原先可见的消息，再从这一位置滑向版本卡。
    const before=visibleBeforeInsert.current;
    if (before?.node.isConnected) container.scrollTop+=before.node.getBoundingClientRect().top-before.top;
    visibleBeforeInsert.current=null;
    const frame=requestAnimationFrame(()=>{
      const target=timeline.current?.querySelector('[data-chat-version="'+chatAnchor+'"]');
      if (!target) return;
      const card=target.getBoundingClientRect();
      const top=container.scrollTop+card.top-container.getBoundingClientRect().top-(container.clientHeight-card.height)/2;
      container.scrollTo({top,behavior:matchMedia("(prefers-reduced-motion: reduce)").matches?"instant":"smooth"});
      setChatAnchor(null);
    });
    return ()=>cancelAnimationFrame(frame);
  },[chatAnchor,mobileWork,viewportWidth,contextMessages,project.items]);

  function syncMentionScroll() {
    if (input.current && mirror.current)
      mirror.current.style.transform = `translateY(${-input.current.scrollTop}px)`;
  }
  useLayoutEffect(() => {
    // 粘贴多行或接管首屏草稿时，浏览器可能先滚动输入框，再渲染标签层。
    syncMentionScroll();
  }, [project.draft, home, history, chat, mobileWork]);
  useLayoutEffect(() => {
    if (!input.current || !mirror.current) return;
    // 分栏或字体变化引起换行时，使用输入框的实际滚动位置重排底色。
    const observer = new ResizeObserver(syncMentionScroll);
    observer.observe(input.current);
    observer.observe(mirror.current);
    return () => observer.disconnect();
  }, [home, history, chat]);

  useEffect(() => {
    if (popup === "mentions") {
      form.current?.querySelector('[role="option"][aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
    }
  }, [popup, memberOption]);

  useEffect(() => {
    function resizeViewport() {
      setViewportWidth(window.innerWidth);
      if (window.matchMedia("(min-width: 741px)").matches) setPreviewOpened(true);
    }
    resizeViewport();
    window.addEventListener("resize", resizeViewport);
    return () => window.removeEventListener("resize", resizeViewport);
  }, []);

  useEffect(() => {
    const dismiss = (e: PointerEvent) => {
      if (!(e.target as Element).closest("[data-popup]")) setPopup(null);
    };
    const escape = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented) {
        setPopup(null);
        setNav(false);
      }
    };
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("keydown", escape);
    };
  }, []);
  useEffect(() => {
    const list = timeline.current;
    const container = feed.current;
    // 阅读历史时由版本卡定位；手机重新显示聊天触发的 resize 不能把它拉回最新消息。
    if (!list || !container || historical) return;
    let previousBottom = 0;
    // 读取实际位置，避免新消息先于 scroll 事件到达时抢走读者的位置。
    const observer = new ResizeObserver(() => {
      if (!container.clientHeight) return;
      const bottom = Math.max(0, container.scrollHeight - container.clientHeight);
      if (!readingVersion.current && container.scrollTop >= Math.min(previousBottom, bottom) - 56)
        container.scrollTop = bottom;
      previousBottom = bottom;
    });
    observer.observe(list);
    observer.observe(container);
    return () => observer.disconnect();
  }, [project.historyReady, home, historical?.id]);
  useEffect(() => {
    const el=feed.current;
    if (!el) return;
    let until=0, timer=0;
    const arm=()=>{until=performance.now()+800;readingVersion.current=false;};
    const show=()=>{
      if (performance.now()>until) return;
      until=performance.now()+800;
      el.classList.add("scrolling");
      clearTimeout(timer);
      timer=window.setTimeout(()=>el.classList.remove("scrolling"),700);
    };
    const events=["wheel","touchmove","pointerdown","keydown"];
    events.forEach(name=>el.addEventListener(name,arm,{passive:true}));
    el.addEventListener("scroll",show,{passive:true});
    return ()=>{clearTimeout(timer);events.forEach(name=>el.removeEventListener(name,arm));el.removeEventListener("scroll",show);};
  },[home,history,chat]);
  function pick(next: View) {
    if (view === "code" && next !== "code" && editor.dirty && !editor.conflict) void editor.flush();
    if (next === "preview") setPreviewOpened(true);
    setView(next);
    setMobileWork(true);
    setPopup(null);
    setNav(false);
  }
  async function navigate(path:string) {
    if (editor.dirty && !await editor.flush()) return;
    window.location.assign(path);
  }
  function navigateHome() {void navigate("/home");}
  function navigateProjects() {void navigate("/projects");}
  function swapTheme() {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    writePreference("theme", next);
    setPopup(null);
  }
  function mention(name: string) {
    const editor = input.current;
    if (!editor) return;
    const { value, selectionStart, selectionEnd } = editor;
    const match = mentionAtCaret(value, selectionStart);
    const before = value.slice(0, match?.index ?? selectionStart);
    let after = value.slice(selectionEnd);
    // 光标在一个已有名字中间时，换人应覆盖完整名字，保留后面的正文。
    if (match && selectionStart === selectionEnd) {
      const suffix = after.match(/^[A-Za-z]+/)?.[0] ?? "";
      if (members.some(([member]) => member.toLowerCase() === (match[1] + suffix).toLowerCase()))
        after = after.slice(suffix.length);
    }
    const gap = /[A-Za-z0-9_@]$/.test(before) ? " " : "";
    const inserted = gap + "@" + name + (/^\s/.test(after) ? "" : " ");
    const next = before + inserted + after;
    if (next.length > editor.maxLength) return;
    flushSync(() => { project.setDraft(next); setPopup(null); });
    editor.focus();
    const caret = before.length + inserted.length + (/^[ \t]/.test(after) ? 1 : 0);
    editor.setSelectionRange(caret, caret);
  }
  function filterMentions(editor: HTMLTextAreaElement) {
    const match = mentionAtCaret(editor.value, editor.selectionStart);
    const query = match?.[1].toLowerCase();
    if (query !== undefined && members.some(([name]) => name.toLowerCase().startsWith(query))) {
      setMemberQuery(query);
      setMemberOption(0);
      setPopup("mentions");
    } else if (popup === "mentions") setPopup(null);
  }
  function openHistory() {
    setHistoryError("");
    if (editor.dirty && !editor.conflict) void editor.flush();
    setHistory(true);
    setPopup(null);
    setNav(false);
  }
  function closeHistory() {
    selectionRequest.current?.abort();
    setLoadingVersion(null);setHistory(false);
  }
  function exitHistorical() {
    readingVersion.current=false;visibleBeforeInsert.current=null;
    closeHistory();setHistorical(null);setContextMessages(null);setChatAnchor(null);
    requestAnimationFrame(()=>{if (feed.current) feed.current.scrollTop=feed.current.scrollHeight;});
  }
  async function inspectVersion(id:number, next?:"code"|"preview") {
    selectionRequest.current?.abort();
    const controller = new AbortController();
    selectionRequest.current = controller;
    setLoadingVersion(id);setHistoryError("");
    try {
      const needsContext = !chatMessages.some(m=>m.kind==="version" && m.version===id);
      const [source,context] = await Promise.all([
        projectFetch("/api/versions/"+id+"?details=false",{signal:controller.signal}),
        needsContext ? projectFetch("/api/versions/"+id+"/conversation",{signal:controller.signal}):null
      ]);
      if (!source.ok || (context && !context.ok)) throw Error();
      const snapshot:Snapshot=await source.json();
      const messages:Message[]|null=context ? await context.json():null;
      if (controller.signal.aborted) return;
      readingVersion.current=true;
      const container=feed.current;
      const visible=container?.clientHeight && Array.from(timeline.current?.children ?? []).find(node=>
        node.getBoundingClientRect().bottom>container.getBoundingClientRect().top);
      visibleBeforeInsert.current=visible ? {node:visible,top:visible.getBoundingClientRect().top} : null;
      setHistorical(id===project.execution.version ? null:snapshot);
      if (messages?.length) setContextMessages(previous=>{
        const merged=new Map([...(previous ?? []),...messages].map(message=>[message.id,message]));
        return [...merged.values()].sort((a,b)=>a.id-b.id);
      });
      setHistory(false);setChat(true);pick(next ?? (snapshot.status==="built"?"preview":"code"));
      setChatAnchor(id);
    } catch {if (!controller.signal.aborted) {setHistoryError("版本读取失败，请再试一次");setHistory(true);}}
    finally {if (!controller.signal.aborted) setLoadingVersion(null);}
  }
  async function cloneProject(version:number,name:string,operation:string) {
    if (!await editor.flush()) throw Error("请先处理当前项目的源码保存问题，再克隆版本");
    const response=await projectFetch("/api/versions/"+version+"/clone",{
      method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({title:name,operation_id:operation}),signal:AbortSignal.timeout(30000)
    });
    const result=await response.json();
    if (!response.ok) throw Error(typeof result.detail==="string"?result.detail:"克隆失败，请重试");
    location.assign(projectRoot(result.id)+"/");
  }
  function confirmRestore(row:VersionRow) {
    setRestoreTarget({row,current:project.execution.version,epoch:project.execution.epoch ?? 0});
  }
  async function restoreVersion(version:number) {
    if (!restoreTarget) return "请重新选择要恢复的版本";
    let head={version:restoreTarget.current,epoch:restoreTarget.epoch};
    const pending=editor.dirty;
    if (!await editor.flush()) {
      exitHistorical();setRestoreTarget(null);pick("code");
      return "请先处理当前代码的保存问题";
    }
    try {
      if (pending) {
        const latest = await projectFetch("/api/versions/head",{cache:"no-store"});
        if (!latest.ok) throw Error();
        head = await latest.json();
      }
      const response=await projectFetch("/api/versions/"+version+"/restore",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({operation_id:crypto.randomUUID(),current:head.version,epoch:head.epoch})});
      const result=await response.json();
      if (!response.ok) return result.detail || "恢复失败";
      project.updateHead(result);exitHistorical();return "";
    } catch {return "恢复结果未确认，请检查当前版本";}
  }
  function resize(x: number) {
    const rect = stage.current?.getBoundingClientRect();
    if (!rect) return;
    const w = Math.round(
      Math.max(290, Math.min(x - rect.left, rect.width * 0.6)),
    );
    setWidth(w);
    writePreference("chat-width", String(w));
  }
  async function send(e: FormEvent) {
    if (project.outgoing) {readingVersion.current=false;if (historical || contextMessages) exitHistorical();}
    if (feed.current && project.outgoing) feed.current.scrollTop = feed.current.scrollHeight;
    setPopup(null);
    await project.submit(e, team, home);
  }
  function share() {
    setCopyHint("");
    setModal("share");
    setPopup(null);
  }
  async function copyLink() {
    try {
      await navigator.clipboard.writeText(location.origin+currentRoot+ (currentRoot?"/":""));
      setCopyHint("已复制");
    } catch {
      setCopyHint("请选中上方链接复制");
    }
  }
  function composer() {
    const idleHint = team ? "让智能体团队实现你的想法" : "让 Alex 实现你的想法";
    const queueHint = !home && !!project.execution.active;
    return (
      <form className="composer" onSubmit={send} ref={form}>
        {historical && !home && <div className="viewing-version"><History size={14}/>正在查看版本 {historical.id}
          <button type="button" onClick={exitHistorical}>返回当前版本</button></div>}
        {project.error && (
          <div role="alert" className="error">
            {project.error}
          </div>
        )}
        <input hidden type="file" multiple ref={filePicker} aria-label="选择文件" disabled={project.busy}
          onChange={e=>{project.addFiles(Array.from(e.target.files||[]));e.target.value="";}}/>
        <input hidden type="file" multiple {...{webkitdirectory:""}} ref={folderPicker} aria-label="选择文件夹" disabled={project.busy}
          onChange={e=>{project.addFiles(Array.from(e.target.files||[]));e.target.value="";}}/>
        {!!project.files.length && <div className="draft-files">{project.files.map(file=>
          <span key={filePath(file)} title={filePath(file)}><Paperclip size={13}/><small>{filePath(file)}</small>
            <button type="button" aria-label={"移除 "+filePath(file)} disabled={project.busy} onClick={()=>project.removeFile(file)}><X size={13}/></button>
          </span>)}</div>}
        <div className="mention-editor" data-composing={composition !== null}>
          <div className="mention-backdrop" aria-hidden="true">
            <div className="mention-mirror" ref={mirror}><MentionText text={project.draft} editing composition={composition} />{"\u200b"}</div>
          </div>
          <textarea
            ref={input}
            aria-label="共享留言"
            aria-autocomplete="list"
            aria-controls={popup === "mentions" ? "mention-members" : undefined}
            aria-activedescendant={popup === "mentions" ? "mention-" + matchingMembers[memberOption]?.[0] : undefined}
            rows={2}
            maxLength={2000}
            value={project.draft}
            disabled={project.busy}
            placeholder={queueHint ? "按回车加入队列" : idleHint}
            onChange={(e) => {
              project.setDraft(e.target.value);
              if (!(e.nativeEvent as InputEvent).isComposing) filterMentions(e.currentTarget);
            }}
            onScroll={syncMentionScroll}
            onCompositionStart={(e) => {
              const { value, selectionStart, selectionEnd } = e.currentTarget;
              setComposition({ value, start: selectionStart, end: selectionEnd });
              if (popup === "mentions") setPopup(null);
            }}
            onCompositionEnd={() => setComposition(null)}
            onKeyUp={(e) => {
              if (popup === "mentions" && ["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key))
                filterMentions(e.currentTarget);
            }}
            onKeyDown={(e) => {
              if (e.nativeEvent.isComposing || e.nativeEvent.keyCode === 229) return;
              if (popup === "mentions" && matchingMembers.length && !e.shiftKey) {
                if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                  e.preventDefault();
                  const count = matchingMembers.length;
                  setMemberOption((i) => (i + (e.key === "ArrowDown" ? 1 : count - 1)) % count);
                  return;
                }
                if (e.key === "Enter") {
                  e.preventDefault();
                  mention(matchingMembers[memberOption][0]);
                  return;
                }
              }
              if (
                e.key === "Enter" &&
                !e.shiftKey
              ) {
                e.preventDefault();
                if (project.outgoing && (home || project.historyReady))
                  form.current?.requestSubmit();
              }
            }}
          />
          {!queueHint && !project.draft && !project.busy && !composition && (home || !chatHidden) &&
            <ComposerHint key={idleHint} initial={idleHint}/>}
          {popup === "mentions" && (
            <div className="popover above mention-list" data-popup>
              <strong className="mention-heading">组成员</strong>
              <div className="mention-options" id="mention-members" role="listbox" aria-label="提及成员">
                {matchingMembers.map(([name, role], i) => (
                  <button key={name} type="button" role="option" id={"mention-" + name} aria-selected={i === memberOption}
                    onPointerMove={e => { if (e.pointerType === "mouse") setMemberOption(i); }}
                    onMouseDown={e => e.preventDefault()} onClick={() => mention(name)}>
                    <Avatar index={members.findIndex((m) => m[0] === name)} />
                    <b>{name}</b>
                    <small>{role}</small>
                    {i === memberOption && <CornerDownLeft aria-hidden="true" />}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
        <div className="compose-actions">
          <div className="anchor" data-popup>
            <IconButton
              icon={Plus}
              label="更多输入选项"
              className="round"
              aria-expanded={popup === "compose"}
              onClick={() => toggle("compose")}
            />
            {popup === "compose" && (
              <div className="popover above">
                <button type="button" disabled={project.busy} onClick={()=>{setPopup(null);filePicker.current?.click();}}><Paperclip/>上传文件</button>
                <button type="button" disabled={project.busy} onClick={()=>{setPopup(null);folderPicker.current?.click();}}><FolderOpen/>上传文件夹</button>
                <button type="button"
                  aria-pressed={team}
                  onClick={() => {
                    setTeam(!team);
                    setPopup(null);
                  }}
                >
                  <Users />
                  团队模式
                  <span className={"switch " + (team ? "enabled" : "")} />
                </button>
                <button type="button" onClick={() => {
                  setMemberQuery(""); setMemberOption(0); setPopup("mentions"); input.current?.focus();
                }}>
                  <AtSign />
                  提及成员
                </button>
              </div>
            )}
          </div>
          <span className="spacer" />
          {running && project.outgoing && <>
            <button type="submit" className="send-now" disabled={project.busy}>加入队列</button>
            <button type="button" className="send-now" disabled={project.busy} onClick={()=>project.sendGuide(project.execution.active!.id)}>立即发送</button></>}
          <span className="voice" title="语音输入尚未接入">
            <AudioLines size={16} />
          </span>
          {running ? <button type="button" title="停止执行" aria-label="停止执行" className="send round"
            onClick={()=>project.recover("stop")}><Square size={13} fill="currentColor"/></button>
          : <button type="submit" title="发送 · Enter" aria-label="发送留言" className="send round"
              disabled={!project.outgoing || project.busy || (!home && !project.historyReady)}><ArrowUp size={18}/></button>}
        </div>
      </form>
    );
  }
  function sidebar() {
    return (
      <aside className="sidebar" id="project-navigation" aria-label="项目导航" inert={!nav} aria-hidden={!nav}>
        <header>
          <span className="brand">
            <Mark />
            AtomsDemo
          </span>
          <IconButton
            icon={PanelLeftClose}
            label="收起侧边栏"
            onClick={() => setNav(false)}
          />
        </header>
        <div className="space-name">
          <span>A</span>共享工作区
        </div>
        <button onClick={navigateHome} className={home ? "selected" : ""}>
          <House />
          首页
        </button>
        <button onClick={navigateProjects} className={gallery ? "selected" : ""}>
          <FolderClosed />
          项目
        </button>
        <div className="side-section">最近</div>
        <div className="sidebar-recent">{catalog.rows.map(entry=>
          <RecentConversation key={entry.id} entry={entry} selected={!landing && entry.id===projectId}
            refresh={catalog.refresh} open={()=>void navigate(projectRoot(entry.id)+"/")}/>)}</div>
        <span className="spacer" />
        <button onClick={swapTheme}>
          {theme === "dark" ? <Sun /> : <Moon />}切换到
          {theme === "dark" ? "浅色" : "深色"}外观
        </button>
      </aside>
    );
  }
  function projectMenu() {
    return (
      <div data-popup className="anchor project-menu">
        <button
          className="project-name"
          onClick={() => toggle("project")}
          aria-expanded={popup === "project"}
        >
          <span className="current-project-title">{title}</span>
          <ChevronDown size={13} />
        </button>
        {popup === "project" && (
          <div className="popover">
            <button onClick={navigateHome}>
              <House />
              首页
            </button>
            <button onClick={openHistory}>
              <History />
              历史记录
            </button>
            <button onClick={share}>
              <Link2 />
              分享工作台
            </button>
            <button onClick={swapTheme}>
              {theme === "dark" ? <Sun /> : <Moon />}切换外观
            </button>
          </div>
        )}
      </div>
    );
  }
  const layoutStyle = width
    ? ({ "--chat-width": width + "px" } as CSSProperties)
    : undefined;
  const head = project.historyReady ? project.execution : initialHead;
  const previewVersion = historical ? (historical.status === "built" ? historical.id : 0) : head?.previewVersion;
  const origin = project.artifactOrigin || initialHead?.artifactOrigin;
  const externalPreview = previewVersion && origin ? new URL("/v/"+previewVersion+"/index.html",origin).href : "";
  const previewUrl = previewOpened ? externalPreview : "";
  const chatHidden = viewportWidth<=740 ? mobileWork : !chat;
  const workspaceHidden = viewportWidth<=740 && !mobileWork;
  return (
    <main
      className={
        "workbench " +
        theme +
        (nav ? " nav-visible" : "") +
        (mobileWork ? " mobile-work" : "") +
        (drag ? " dragging" : "")
      }
      style={layoutStyle}
    >
      <button className="nav-backdrop" aria-label="关闭导航" inert={!nav} onClick={() => setNav(false)}/>
      {sidebar()}
      {gallery ? <ProjectGallery catalog={catalog} nav={nav} openNav={()=>setNav(true)}/> : home ? (
        <section className="home">
          <header>
            <button className="brand" aria-controls="project-navigation" aria-expanded={nav} onClick={() => setNav(!nav)}>
              <Mark />
              AtomsDemo
            </button>
            <a className="pill repo-link" href="https://github.com/BigDoggle/atoms-demo"
              target="_blank" rel="noopener noreferrer">
              GitHub <ExternalLink size={14} aria-hidden="true"/>
            </a>
          </header>
          <div className="home-main">
            <h1>你想创造什么？</h1>
            {composer()}
            <div className="recent-project">
              <h2>最近项目</h2>
              {catalog.rows.slice(0,4).map(entry=><button key={entry.id} onClick={()=>navigate(projectRoot(entry.id)+"/")}>
                <FolderClosed size={18}/>{entry.title}<ChevronRight size={15}/></button>)}
            </div>
          </div>
        </section>
      ) : (
        <div className="stage-layout" ref={stage}>
          <section
            className={"chat-column " + (!chat ? "chat-collapsed" : "")}
            id="project-chat" inert={chatHidden} aria-hidden={chatHidden}
            aria-label="项目对话"
          >
            <header className="chat-bar">
              <button
                className="nav-trigger"
                aria-label={nav?"收起项目导航":"展开侧边栏"}
                aria-controls="project-navigation" aria-expanded={nav}
                onClick={() => setNav(!nav)}
              >
                <span className="desktop-mark">
                  <Mark />
                </span>
                <Menu className="mobile-menu" size={18} />
              </button>
              {projectMenu()}
              <span className="spacer desktop-only" />
              {historical && <button className="history-return desktop-only" title="返回当前版本" aria-label="返回当前版本" onClick={exitHistorical}><ArrowLeft size={14}/> v{historical.id}</button>}
              <IconButton
                icon={History}
                label="历史记录"
                className="desktop-only"
                onClick={openHistory}
              />
              <IconButton
                icon={ChevronsLeft}
                label="关闭聊天框"
                className="desktop-only"
                aria-controls="project-chat" aria-expanded={chat}
                onClick={() => setChat(false)}
              />
              <IconButton
                icon={Play}
                label="预览"
                className="mobile-launch"
                title="打开工作区"
                onClick={() => pick("preview")}
              />
            </header>
                <div className="chat-scroll-area">
                <div
                  className="feed"
                  ref={feed}
                  tabIndex={0}
                  data-sync={project.sync}
                  aria-live="polite"
                  aria-busy={!project.historyReady && project.sync !== "连接失败"}
                >
                  {!project.historyReady ? (
                    project.sync === "连接失败" ? (
                      <div className="panel-retry">
                        <p>未能读取对话记录</p>
                        <button className="pill" onClick={project.retryConnection}>
                          重新获取对话
                        </button>
                      </div>
                    ) : (
                      <ChatSkeleton />
                    )
                  ) : (<>
                    <div className="timeline-content" ref={timeline}>
                      <ChatTimeline messages={chatMessages} execution={project.execution} openTask={setSelectedTask} openVersion={inspectVersion}
                        versions={versionList.rows} selected={selectedId}/>
                    </div>
                    {!project.items.length && !project.execution.active && <div className="chat-empty">
                      <Mark />
                      <h1>你想构建什么？</h1>
                    </div>}
                  </>)}
                </div>
                </div>
                <div className="compose-dock">
                  <RunQueue state={project.execution} control={project.control} recover={project.recover}/>
                  {composer()}
                </div>
          </section>
          {chat && (
            <div
              className="splitter"
              role="separator"
              tabIndex={0}
              aria-label="调整对话宽度"
              aria-orientation="vertical"
              aria-valuemin={290}
              aria-valuemax={Math.max(
                500,
                Math.round(
                  (stage.current?.clientWidth ?? viewportWidth) * 0.6,
                ),
              )}
              aria-valuenow={
                width ||
                Math.round(
                  Math.max(290, Math.min(500, viewportWidth * 0.326)),
                )
              }
              onPointerDown={(e) => {
                e.currentTarget.setPointerCapture(e.pointerId);
                setDrag(true);
              }}
              onPointerMove={(e) => {
                if (e.currentTarget.hasPointerCapture(e.pointerId))
                  resize(e.clientX);
              }}
              onLostPointerCapture={() => setDrag(false)}
              onDoubleClick={() => {
                setWidth(0);
                writePreference("chat-width", "0");
              }}
              onKeyDown={(e) => {
                if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
                  e.preventDefault();
                  resize(
                    e.currentTarget.getBoundingClientRect().left +
                      (e.key === "ArrowRight" ? 20 : -20),
                  );
                }
              }}
            />
          )}
          <section className="workspace" aria-label="工作区" inert={workspaceHidden} aria-hidden={workspaceHidden}>
            <header className="workspace-bar">
              {!chat && (
                <IconButton
                  icon={ChevronsRight}
                  label="打开聊天框"
                  className="desktop-only"
                  aria-controls="project-chat" aria-expanded={chat}
                  onClick={() => setChat(true)}
                />
              )}
              <IconButton
                icon={ArrowLeft}
                label="返回对话"
                className="mobile-back"
                onClick={() => {
                  setMobileWork(false);
                  setChat(true);
                }}
              />
              <ViewToolbar view={view} pick={pick}>
                <div className="anchor" data-popup>
                  <IconButton
                    icon={Ellipsis}
                    label="更多工作区工具"
                    onClick={() => toggle("tools")}
                  />
                  {popup === "tools" && (
                    <div className="popover tools-menu">
                      <button onClick={openHistory}>
                        <History />
                        历史记录
                      </button>
                      {view === "preview" && (
                        <>
                          <button disabled={!externalPreview}
                            onClick={() => {
                              setReload((n) => n + 1);
                              setPopup(null);
                            }}
                          >
                            <RefreshCw />
                            重新加载预览
                          </button>
                          {externalPreview && (
                            <a
                              href={externalPreview}
                              target="_blank"
                              rel="noreferrer"
                              onClick={() => setPopup(null)}
                            >
                              <ExternalLink />
                              独立打开预览
                            </a>
                          )}
                        </>
                      )}
                      <button onClick={swapTheme}>
                        {theme === "dark" ? <Sun /> : <Moon />}切换外观
                      </button>
                    </div>
                  )}
                </div>
              </ViewToolbar>
              {view === "preview" && (
                <div className="viewer-tools">
                  <IconButton
                    icon={phone ? Smartphone : Monitor}
                    label={phone ? "显示桌面预览" : "显示移动预览"}
                    aria-pressed={phone}
                    onClick={() => setPhone(!phone)}
                  />
                  <div className="anchor route-anchor" data-popup>
                    <button
                      className="route"
                      aria-label="选择预览页面"
                      onClick={() => toggle("page")}
                    >
                      <House size={13} />
                      <span>首页</span>
                      <ChevronDown size={13} />
                    </button>
                    {popup === "page" && (
                      <div className="popover">
                        <button
                          onClick={() => {
                            setReload((n) => n + 1);
                            setPopup(null);
                          }}
                        >
                          <House />
                          首页 <small>/</small>
                          <Check />
                        </button>
                      </div>
                    )}
                  </div>
                  {externalPreview && (
                    <a
                      className="icon-button"
                      href={externalPreview}
                      aria-label="在浏览器中打开预览"
                      title="在浏览器中打开预览"
                      target="_blank"
                      rel="noreferrer"
                    >
                      <ExternalLink size={14} />
                    </a>
                  )}
                  <IconButton
                    icon={RefreshCw}
                    label="重新加载预览"
                    disabled={!externalPreview}
                    onClick={() => setReload((n) => n + 1)}
                  />
                </div>
              )}
              <div className="project-actions">
                {historical && selectedRow ? <>
                  <button className="pill" aria-label="结束历史预览" onClick={exitHistorical}><ArrowLeft size={14}/><span>返回当前</span></button>
                  {historical.id!==project.execution.version && <button className="pill primary" onClick={()=>confirmRestore(selectedRow)}>恢复到此版本</button>}
                </> : <>
                <div className="anchor" data-popup>
                  <button
                    className="member-stack"
                    aria-label="团队成员"
                    aria-expanded={popup === "members"}
                    onClick={() => toggle("members")}
                  >
                    {[0, 1, 2, 3].map((i) => (
                      <Avatar key={i} index={i} />
                    ))}
                    <span>···</span>
                  </button>
                  {popup === "members" && (
                    <div className="popover right members">
                      <strong>团队成员</strong>
                      {members.map(([name, role], i) => (
                        <div key={name}>
                          <Avatar index={i} />
                          <b>{name}</b>
                          <small>{role}</small>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
                <button className="pill" onClick={share}>
                  分享
                </button>
                <button
                  className="pill primary"
                  onClick={() => setModal("publish")}
                >
                  {published?"更新":"发布"}
                </button>
                </>}
              </div>
            </header>
            <div className="canvas">
              <div
                hidden={view !== "preview"}
                className={"preview-holder " + (phone ? "phone" : "")}
              >
                {!historical && project.execution.version > 0 && <div className="version-strip">
                  当前源码 V{project.execution.version} · {project.execution.previewVersion ? "预览 V"+project.execution.previewVersion : "尚无可运行预览"} · {project.execution.reviewVersion ? "验收记录 V"+project.execution.reviewVersion:"尚未验收"}
                </div>}
                {!head && project.sync === "连接失败" ? <div className="center-empty"><p>未能读取项目预览</p><button className="pill" onClick={project.retryConnection}>重试</button></div>
                  : !head ? <div className="preview-stage" aria-busy="true"><PreviewSkeleton /></div>
                  : !historical && head.version === 0 ? (
                    <div className="preview-empty" role="status">
                      <img src={emptyPreviewNailong} alt="" width={104} height={104} />
                      <h2>创建点什么吧~</h2>
                    </div>
                  )
                  : !previewVersion ? <div className="center-empty">此版尚无可运行产物，请查看源码或历史记录</div>
                  : previewUrl && <PreviewPanel
                  key={previewUrl + ":" + reload}
                  url={previewUrl}
                  onRetry={() => setReload((n) => n + 1)}
                />}
              </div>
              {view === "overview" && (
                <Suspense fallback={<p className="release-empty">正在读取概览…</p>}><Overview store={publication}
                  rows={versionList.rows} close={()=>pick("preview")} publish={()=>setModal("publish")} manage={manageDomains}
                  inspect={id=>void inspectVersion(id,"preview")}/></Suspense>
              )}
              {view === "assets" && <AssetsPanel revision={project.items.filter(m=>m.attachments?.length).at(-1)?.id ?? 0} />}
              {view === "code" && <CodePanel theme={theme} editor={editor} historical={historical} />}
            </div>
          </section>
        </div>
      )}
      {historyOpen!==null && <HistoryPanel open={history} list={versionList} current={project.execution.version} selected={selectedId}
        pending={loadingVersion} error={historyError} close={closeHistory} inspect={inspectVersion} projectTitle={title} cloneProject={cloneProject} restore={confirmRestore}/>}
      {restoreTarget && <ConfirmRestore row={restoreTarget.row} close={()=>setRestoreTarget(null)} restore={restoreVersion}/>}
      {selectedTask !== null && <TaskCard key={selectedTask} id={selectedTask} revision={tasks.find(t=>t.id===selectedTask)?.revision}
        preview={project.artifactOrigin} select={setSelectedTask} close={()=>setSelectedTask(null)}/>}
      {modal && (
        <Dialog
          title={modal === "share" ? "分享工作台" : modal==="domains" ? "域名设置" : published?"已发布":"发布作品"}
          close={() => setModal(null)}
        >
          {modal === "share" ? (
            <>
              <p>任何打开链接的人都可以进入这个共享项目。</p>
              <label className="share-url">
                <Link2 size={16} />
                <input
                  aria-label="工作台链接"
                  readOnly
                  value={location.origin+currentRoot+(currentRoot?"/":"")}
                  onFocus={(e) => e.target.select()}
                />
              </label>
              <button className="pill primary" onClick={copyLink}>
                <Copy size={15} />
                {copyHint || "复制链接"}
              </button>
            </>
          ) : <Suspense fallback={<p>正在读取发布设置…</p>}>{modal==="domains" ? <DomainSettings {...releaseProps} initial={domainToEdit}/>
            : <PublishPanel {...releaseProps} manage={manageDomains}/>}</Suspense>}
        </Dialog>
      )}
    </main>
  );
}
if (!import.meta.env.SSR) {
  const root = document.getElementById("root")!;
  if (root.hasChildNodes() && !/^\/(home|projects)\/?$/.test(location.pathname)) hydrateRoot(root, <Workbench />);
  else createRoot(root).render(<Workbench />);
}
