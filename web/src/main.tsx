import {
  useEffect,
  useLayoutEffect,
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
  CircleCheck,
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
  ListChecks,
  Menu,
  Monitor,
  Moon,
  PanelLeftClose,
  Play,
  Plus,
  RefreshCw,
  Smartphone,
  Sun,
  Users,
  X,
  AtSign,
} from "lucide-react";
import {
  AssetsPanel,
  CodePanel,
  HistoryPanel,
  Overview,
} from "./WorkspaceViews";
import { ChatTimeline } from "./ChatTimeline";
import { TaskCard, taskStatus } from "./TaskCard";
import { useSharedProject } from "./useSharedProject";
import { ChatSkeleton, PreviewPanel } from "./LoadingPanels";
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
  const project = useSharedProject();
  const [view, setView] = useState<View>("preview");
  const [popup, setPopup] = useState<Popup>(null);
  const [modal, setModal] = useState<"share" | "publish" | null>(null);
  const [nav, setNav] = useState(false);
  const [home, setHome] = useState(false);
  const [chat, setChat] = useState(true);
  const [history, setHistory] = useState(false);
  const [mobileWork, setMobileWork] = useState(false);
  const [earlyPreview] = useState(() => import.meta.env.SSR ? "" :
    document.querySelector(".preview-stage iframe")?.getAttribute("src") || "");
  const [previewOpened, setPreviewOpened] = useState(false);
  const [viewportWidth, setViewportWidth] = useState(1024);
  const [phone, setPhone] = useState(false);
  const [reload, setReload] = useState(0);
  const [task, setTask] = useState(true);
  const [tasksOpen, setTasksOpen] = useState(false);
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
  const stage = useRef<HTMLDivElement>(null);
  const form = useRef<HTMLFormElement>(null);
  const toggle = (p: Popup) => setPopup((old) => (old === p ? null : p));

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
      if (e.key === "Escape") {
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
    if (!list || !container) return;
    let previousBottom = 0;
    // 读取实际位置，避免新消息先于 scroll 事件到达时抢走读者的位置。
    const observer = new ResizeObserver(() => {
      if (!container.clientHeight) return;
      const bottom = Math.max(0, container.scrollHeight - container.clientHeight);
      if (container.scrollTop >= Math.min(previousBottom, bottom) - 56)
        container.scrollTop = bottom;
      previousBottom = bottom;
    });
    observer.observe(list);
    observer.observe(container);
    return () => observer.disconnect();
  }, [project.historyReady, home, chat, history]);
  function pick(next: View) {
    if (next === "preview") setPreviewOpened(true);
    setView(next);
    setHome(false);
    setMobileWork(true);
    setPopup(null);
    setNav(false);
  }
  function enterProject() {
    setHome(false);
    setNav(false);
    setChat(true);
    setMobileWork(false);
    setPopup(null);
  }
  function navigateHome() {
    setHome(true);
    setNav(window.matchMedia("(min-width: 1051px)").matches);
    setPopup(null);
  }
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
    setHistory(true);
    setHome(false);
    setChat(true);
    setMobileWork(false);
    setPopup(null);
    setNav(false);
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
    if (home && project.draft.trim()) enterProject();
    if (feed.current && project.draft.trim()) feed.current.scrollTop = feed.current.scrollHeight;
    setPopup(null);
    await project.submit(e, team);
  }
  function share() {
    setCopyHint("");
    setModal("share");
    setPopup(null);
  }
  async function copyLink() {
    try {
      await navigator.clipboard.writeText(location.origin);
      setCopyHint("已复制");
    } catch {
      setCopyHint("请选中上方链接复制");
    }
  }
  function connection() {
    return (
      <span className="connection" role="status">
        <i data-online={project.sync === "已同步"} />
        {project.sync}
        {project.sync === "连接失败" && (
          <button onClick={project.retryConnection}>重试</button>
        )}
      </span>
    );
  }
  function composer() {
    return (
      <form className="composer" onSubmit={send} ref={form}>
        {project.error && (
          <div role="alert" className="error">
            {project.error}
          </div>
        )}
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
            placeholder={
              project.execution.active ? "按回车加入队列" : team ? "让智能体团队实现你的想法" : "让 Alex 实现你的想法"
            }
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
                if (project.draft.trim() && project.historyReady)
                  form.current?.requestSubmit();
              }
            }}
          />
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
          <span className="voice" title="语音输入尚未接入">
            <AudioLines size={16} />
          </span>
          <button
            type="submit"
            title="发送 · Enter"
            aria-label="发送留言"
            className="send round"
            disabled={!project.draft.trim() || project.busy || !project.historyReady}
          >
            <ArrowUp size={18} />
          </button>
        </div>
      </form>
    );
  }
  function sidebar() {
    return (
      <aside className="sidebar">
        <header>
          <span className="brand">
            <Mark />
            Atmos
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
        <button onClick={enterProject} className={!home ? "selected" : ""}>
          <FolderClosed />
          项目
        </button>
        <div className="side-section">最近</div>
        <button onClick={enterProject}>共享工作台</button>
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
          共享工作台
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
  const previewUrl = (previewOpened ? project.preview : "") || earlyPreview;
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
      {nav && (
        <>
          <button
            className="nav-backdrop"
            aria-label="关闭导航"
            onClick={() => setNav(false)}
          />
          {sidebar()}
        </>
      )}
      {home ? (
        <section className="home">
          <header>
            <button className="brand" onClick={() => setNav(!nav)}>
              <Mark />
              Atmos
            </button>
            <button className="pill" onClick={enterProject}>
              打开项目 <ChevronRight size={14} />
            </button>
          </header>
          <div className="home-main">
            <h1>你想创造什么？</h1>
            {composer()}
            <div className="recent-project">
              <h2>最近项目</h2>
              <button onClick={enterProject}>
                <FolderClosed size={18} />
                共享工作台
                <ChevronRight size={15} />
              </button>
            </div>
          </div>
        </section>
      ) : (
        <div className="stage-layout" ref={stage}>
          <section
            className={"chat-column " + (!chat ? "chat-collapsed" : "")}
            aria-label="项目对话"
          >
            <header className="chat-bar">
              <button
                className="nav-trigger"
                aria-label="展开侧边栏"
                onClick={() => setNav(!nav)}
              >
                <span className="desktop-mark">
                  <Mark />
                </span>
                <Menu className="mobile-menu" size={18} />
              </button>
              {projectMenu()}
              <IconButton
                icon={ListChecks}
                className="task-toggle"
                label={task ? "隐藏任务" : "显示任务"}
                onClick={() => {
                  setTask(!task);
                  setTasksOpen(false);
                }}
              />
              <span className="spacer desktop-only" />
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
            {history ? (
              <HistoryPanel version={project.execution.version} close={() => setHistory(false)} />
            ) : (
              <>
                <div className="chat-scroll-area">
                {task && (
                  <div className="task-wrap">
                    <div className="task-banner">
                      <button
                        aria-expanded={tasksOpen}
                        onClick={() => setTasksOpen(!tasksOpen)}
                      >
                        {tasks.length ? "项目任务" : "优化你的网站"}<span>{tasks.length ? tasks.length+" 项" : "下一步"}</span>
                      </button>
                      <IconButton
                        icon={X}
                        label="关闭任务提示"
                        onClick={() => setTask(false)}
                      />
                    </div>
                    {tasksOpen && (
                      <div className="task-list">
                        {tasks.map(t=><button key={t.id} onClick={()=>{setSelectedTask(t.id);setTasksOpen(false);}}>
                          <span>#{t.id} · {t.recipient}<small>{t.goal.split("\n")[0]}</small></span><em>{taskStatus[t.status] || t.status}</em>
                        </button>)}
                        {!tasks.length && <>
                        <button
                          onClick={() => {
                            pick("overview");
                            setTasksOpen(false);
                          }}
                        >
                          <CircleCheck />
                          查看应用信息
                          <ChevronRight />
                        </button>
                        <button
                          onClick={() => {
                            pick("preview");
                            setTasksOpen(false);
                          }}
                        >
                          <Monitor />
                          检查预览
                          <ChevronRight />
                        </button>
                        </>}
                      </div>
                    )}
                  </div>
                )}
                <div
                  className="feed"
                  ref={feed}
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
                      <ChatTimeline messages={project.items} execution={project.execution} openTask={setSelectedTask} />
                    </div>
                    {!project.items.length && !project.execution.active && <div className="chat-empty">
                      <Mark />
                      <h1>你想构建什么？</h1>
                    </div>}
                  </>)}
                </div>
                </div>
                <div className="compose-dock">
                  {project.execution.active && <div className="run-strip">
                    {["failed","interrupted"].includes(project.execution.active.status) ? <>
                      <span>本轮待处理</span>
                      <button onClick={() => project.recover("resume")}>继续这轮</button>
                      <button onClick={() => project.recover("skip")}>结束这轮</button>
                    </> : <span>{project.execution.active.recipient} · 本轮处理中</span>}
                  </div>}
                  {project.execution.queue.length > 0 && <details className="run-queue" open>
                    <summary>待发送队列（{project.execution.queue.length}）</summary>
                    <ol>{project.execution.queue.map(q=><li key={q.id}><MentionText text={q.text} /></li>)}</ol>
                  </details>}
                  <div className="connection-strip">
                    {connection()}
                    <button onClick={() => pick("overview")}>项目概览</button>
                  </div>
                  {composer()}
                </div>
              </>
            )}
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
          <section className="workspace" aria-label="工作区">
            <header className="workspace-bar">
              {!chat && (
                <IconButton
                  icon={ChevronsRight}
                  label="打开聊天框"
                  className="desktop-only"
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
                          <button
                            onClick={() => {
                              setReload((n) => n + 1);
                              setPopup(null);
                            }}
                          >
                            <RefreshCw />
                            重新加载预览
                          </button>
                          {project.preview && (
                            <a
                              href={project.preview}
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
                  {project.preview && (
                    <a
                      className="icon-button"
                      href={project.preview}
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
                    onClick={() => setReload((n) => n + 1)}
                  />
                </div>
              )}
              <div className="project-actions">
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
                  发布
                </button>
              </div>
            </header>
            <div className="canvas">
              <div
                hidden={view !== "preview"}
                className={"preview-holder " + (phone ? "phone" : "")}
              >
                {project.execution.version > 0 && <div className="version-strip">
                  当前源码 V{project.execution.version} · {project.execution.previewVersion ? "预览 V"+project.execution.previewVersion : "尚无可运行预览"}
                </div>}
                {project.execution.version > 0 && !project.execution.previewVersion ? <div className="center-empty">等待成功构建</div> : <PreviewPanel
                  key={previewUrl + ":" + reload}
                  url={previewUrl}
                  onRetry={() => setReload((n) => n + 1)}
                />}
              </div>
              {view === "overview" && (
                <Overview
                  preview={project.preview}
                  model={project.runtime?.model}
                  thinking={project.runtime?.thinking_level}
                  searchRoles={project.runtime?.web_search?.roles}
                  showCode={() => pick("code")}
                  showPreview={() => pick("preview")}
                />
              )}
              {view === "assets" && <AssetsPanel />}
              {view === "code" && <CodePanel theme={theme} version={project.execution.version} />}
            </div>
          </section>
        </div>
      )}
      {selectedTask !== null && <TaskCard key={selectedTask} id={selectedTask} revision={tasks.find(t=>t.id===selectedTask)?.revision}
        preview={project.preview} select={setSelectedTask} close={()=>setSelectedTask(null)}/>}
      {modal && (
        <Dialog
          title={modal === "share" ? "分享工作台" : "发布作品"}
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
                  value={location.origin}
                  onFocus={(e) => e.target.select()}
                />
              </label>
              <button className="pill primary" onClick={copyLink}>
                <Copy size={15} />
                {copyHint || "复制链接"}
              </button>
            </>
          ) : (
            <>
              <p>作品发布尚未接入。你可以先在工作区预览当前应用。</p>
              <button
                className="pill primary"
                onClick={() => {
                  setModal(null);
                  pick("preview");
                }}
              >
                查看预览
              </button>
            </>
          )}
        </Dialog>
      )}
    </main>
  );
}
if (!import.meta.env.SSR) {
  const root = document.getElementById("root")!;
  if (root.hasChildNodes()) hydrateRoot(root, <Workbench />);
  else createRoot(root).render(<Workbench />);
}
