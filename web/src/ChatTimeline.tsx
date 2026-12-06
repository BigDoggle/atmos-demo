import { currentRoot } from "./projectPaths";
import { Fragment, lazy, Suspense, useEffect, useLayoutEffect, useRef, useState, type ComponentType } from "react";
import { Brain, Check, CheckCircle2, ChevronDown, Copy, FileCode2, FileSearch, GitBranch, Globe, Handshake, History, ListChecks, MonitorCheck, Wrench } from "lucide-react";
import { Avatar, members, MentionText } from "./ui";
import type { Execution, Message, WebSource } from "./useSharedProject";
import type { MarkdownProps } from "./MessageMarkdown";
import type { VersionRow } from "./HistoryPanel";

const loadMarkdown = () => import("./MessageMarkdown");
const Markdown = lazy<ComponentType<MarkdownProps>>(() => loadMarkdown().catch(() => ({
  // 弱网下即使排版资源下载失败，已送达的正文仍可阅读、复制。
  default: ({ text }: MarkdownProps) => <div className="markdown-fallback">{text}</div>,
})));
const noSources: WebSource[] = [];
const modelSteps = new Set(["narration", "progress", "handoff", "delivery", "consultation", "advice", "review", "reply"]);
const typesetting = <span className="markdown-placeholder" aria-label="正在排版答复" />;

type AgentBlock = {
  type: "agent"; key: string; role: string; run?: number | null;
  firstId?: number; date: string; steps: Message[]; reply?: Message; error?: Message;
  working: boolean; actions: string[];
};
type Row = AgentBlock | { type: "user" | "system"; key: string; date: string; message: Message };

function conversation(messages: Message[], execution: Execution): Row[] {
  const rows: Row[] = [];
  const lastBlock = new Map<string, AgentBlock>();
  const seenRoles = new Set<string>();
  const current = execution.active;
  const running = current && ["ready", "running"].includes(current.status) ? current : null;
  const finalIds = new Map<number, number>();
  for (const m of messages) {
    if (!m.run_id) continue;
    // 旧记录可能在验收前写入多条回复。保留过程，只有成功收尾的最后一条独立展示。
    if (m.kind === "reply") finalIds.set(m.run_id, m.id);
    if (m.kind === "error" || m.author === "system") finalIds.delete(m.run_id);
  }
  function newBlock(role: string, run: AgentBlock["run"], date: string, firstId?: number) {
    // 首条状态常比执行事件晚到。占位和真实角色用同一把 key，保留动画与手动折叠状态。
    const roleKey = "run" + run + "-" + role;
    const key = run && !seenRoles.has(roleKey) ? roleKey : "m" + firstId;
    seenRoles.add(roleKey);
    const block: AgentBlock = {type: "agent", key, role, run, firstId, date, steps: [], working: false, actions: []};
    rows.push(block);
    if (running && run === running.id) {
      lastBlock.delete(role);
      lastBlock.set(role, block);
    }
    return block;
  }
  for (const m of messages) {
    // 升级前无作者的普通留言由用户发送。保留独立的系统通知样式。
    const author = m.author || ((!m.kind || m.kind === "message") ? "user" : "团队助手");
    if (author === "user" || author === "system") {
      rows.push({type: author, key: "m"+m.id, date: m.created_at, message: m});
      continue;
    }
    const prev = rows.at(-1);
    const block = prev?.type === "agent" && prev.role === author && prev.run === m.run_id && !prev.reply && !prev.error
      ? prev : newBlock(author, m.run_id, m.created_at, m.id);
    if (m.kind === "reply" && (!m.run_id || finalIds.get(m.run_id) === m.id)) {
      if (!m.run_id || m.run_id !== current?.id) block.reply = m;
    }
    else if (m.kind === "error") block.error = m;
    else if (m.kind !== "status" || m.text !== author + " 正在处理") block.steps.push(m);
  }
  if (running) {
    // 收到用户消息到角色首次调用模型之间也有可见反馈，刷新时从服务端状态重建。
    if (!lastBlock.size) {
      const request = messages.find(m => m.run_id === running.id);
      newBlock(running.recipient, running.id, request?.created_at || "", request?.id);
    }
    const last = [...lastBlock.values()].at(-1);
    if (last && !last.steps.some(s => s.kind === "delivery" || s.kind === "advice")) last.working = true;
    else if (lastBlock.has(running.recipient)) lastBlock.get(running.recipient)!.working = true;
    for (const action of execution.activeTools || []) {
      const block = lastBlock.get(action.role);
      if (block) { block.working = true; block.actions.push(action.label); }
    }
  }
  return rows;
}

function stepLabel(m: Message) {
  switch (m.kind) {
    case "question": return [ListChecks,"等待用户澄清"] as const;
    case "web_search": return [Globe, "联网搜索"] as const;
    case "tool":
      if (m.text.startsWith("查阅项目记录")) return [FileSearch, "查阅项目记录"] as const;
      if (m.text.startsWith("读取 V")) return [FileCode2, "读取源码"] as const;
      return [History, "查阅记录"] as const;
    case "handoff": return [GitBranch, "分派任务"] as const;
    case "delivery": return [Handshake, "成员交付"] as const;
    case "blocked": return [ListChecks, "成员受阻"] as const;
    case "pending": return [ListChecks, "待处理"] as const;
    case "correction": return [ListChecks, "更正交付"] as const;
    case "rework": return [Wrench, "返工"] as const;
    case "consultation": return [GitBranch, "请教成员"] as const;
    case "advice": return [Handshake, "成员答复"] as const;
    case "version": return [FileCode2, "保存源码"] as const;
    case "build": return [Wrench, "构建作品"] as const;
    case "check": return [MonitorCheck, "可视化检查"] as const;
    case "review": return [ListChecks, "版本验收"] as const;
    case "tool_error": return [Wrench, "工具执行异常"] as const;
    default: return [ListChecks, "工作进展"] as const;
  }
}

function CopyReply({text}:{text:string}) {
  const [state,setState]=useState<"idle"|"done"|"error">("idle");
  useEffect(()=>{if(state!=="idle"){const timer=setTimeout(()=>setState("idle"),2000);return ()=>clearTimeout(timer);}},[state]);
  return <div className="reply-actions"><button type="button" aria-label="复制回复" title="复制回复" onClick={async()=>{
    try { await navigator.clipboard.writeText(text); setState("done"); } catch { setState("error"); }
  }}>{state==="done"?<Check size={14}/>:<Copy size={14}/>}</button>
    <span aria-live="polite">{state==="done"?"已复制":state==="error"?"复制失败，请选中正文复制":""}</span></div>;
}

function VersionCard({id,rows,selected,open}:{id:number;rows:VersionRow[];selected:number;open:(id:number)=>void}) {
  return <button className="chat-version" data-chat-version={id} aria-pressed={selected===id} onClick={()=>open(id)}>
    <span>版本 {id}<History size={14}/></span><strong>{rows.find(r=>r.id===id)?.title || "查看此版本"}</strong>
  </button>;
}

function AgentTurn({ block, sources, historyEnd, fresh, openTask, openVersion, cards }: { block: AgentBlock; sources: WebSource[]; historyEnd: number; fresh: boolean; openTask:(id:number)=>void; openVersion:(id:number)=>void; cards:React.ReactNode }) {
  const [toggle, setToggle] = useState<{ working: boolean; open: boolean }>();
  const open = toggle?.working === block.working ? toggle.open : block.working;
  const body = useRef<HTMLDivElement>(null);
  const wasOpened = useRef(false);
  const wasWorking = useRef(false);
  const replyId = block.reply?.id;
  const [visibleReply, setVisibleReply] = useState(() => replyId && replyId <= historyEnd ? replyId : undefined);
  useLayoutEffect(() => {
    if (open) wasOpened.current = true;
    if (block.working) wasWorking.current = true;
  }, [open, block.working]);
  useLayoutEffect(() => {
    if (!replyId || replyId === visibleReply) return;
    // 等待本次真实发生的收起过渡。已折叠、历史回复或减少动态效果时可立即显示。
    const folds = block.run
      ? body.current?.closest(".timeline-content")?.querySelectorAll(`.agent-turn[data-run="${block.run}"] .chat-fold[data-open="false"]`)
      : body.current?.querySelectorAll('.chat-fold[data-open="false"]');
    const closing = Array.from(folds ?? []).flatMap(el => el.getAnimations())
      .filter(a => "transitionProperty" in a && a.transitionProperty === "grid-template-rows");
    if (!closing.length) { setVisibleReply(replyId); return; }
    let current = true;
    Promise.allSettled(closing.map(a => a.finished)).then(() => { if (current) setVisibleReply(replyId); });
    return () => { current = false; };
  }, [block.run, replyId, visibleReply]);
  const index = members.findIndex(m => m[0] === block.role);
  const stepCount = block.steps.filter(m => m.kind !== "narration").length;
  const stamp=block.reply?.created_at || block.date;
  const tasks=[...new Set(block.steps.flatMap(m=>m.task_id ? [m.task_id] : []))];
  return <article className={"agent-turn" + (fresh ? " turn-enter" : "")} data-author={block.role} data-run={block.run} aria-label={block.role + " 的回复"}>
    <header className="agent-identity"><Avatar index={Math.max(index, 0)} />
      <span>{block.role}</span>{index >= 0 && <small>{members[index][1]}</small>}
      {stamp && <time dateTime={stamp}>{new Date(stamp).toLocaleTimeString(undefined,{hour:"numeric",minute:"2-digit",hourCycle:"h23"})}</time>}
    </header>
    <div className="agent-body" ref={body}>
      {block.steps.length > 0 && <div className="workflow">
        <button className="workflow-toggle" aria-expanded={open} aria-controls={"steps-"+block.key}
          onClick={() => setToggle({working: block.working, open: !open})}>
          {block.working ? <Brain size={15}/> : <CheckCircle2 size={15}/>}
          {block.working || !stepCount ? "工作流程" : "已处理 " + stepCount + " 个步骤"}
          <ChevronDown className={open ? "up" : ""} size={14}/>
        </button>
        <div id={"steps-"+block.key} className="chat-fold" data-open={open} aria-hidden={!open} inert={!open}>
          <div className="fold-clip"><ol className="workflow-steps">
            {(open || wasOpened.current) && block.steps.map(m => {
              const narrated = m.kind === "narration";
              const [Icon, label] = stepLabel(m);
              const evidence = m.kind === "check" && m.text.match(/#(\d+)$/)?.[1];
              return <li key={m.id} className={m.id > historyEnd ? "step-enter" : undefined}>
                {!narrated && <div className="step-label"><Icon size={14}/>{label}</div>}
                {modelSteps.has(m.kind || "") ? <Suspense fallback={typesetting}><Markdown text={m.text}/></Suspense> : <p>{m.text}</p>}
                {m.kind === "web_search" && (m.sources?.length
                  ? <ul className="search-sources">{m.sources.filter(s => /^https?:\/\//i.test(s.url)).map(s =>
                      <li key={s.url}><a href={s.url} target="_blank" rel="noreferrer">{s.title}</a></li>)}</ul>
                  : <p>未找到相关来源</p>)}
                {evidence && <a href={currentRoot+"/api/checks/"+evidence+"/image"} target="_blank" rel="noreferrer">查看检查截图</a>}
                {!!m.version && <button className="version-link" onClick={()=>openVersion(m.version!)}>查看 V{m.version}</button>}
              </li>;
            })}
          </ol></div>
        </div>
      </div>}
      {(block.working || wasWorking.current) &&
        <div className="chat-fold working-fold" data-open={block.working} aria-hidden={!block.working} inert={!block.working}>
          <div className="fold-clip"><div className="agent-working"><i aria-hidden="true"/>{block.actions.length
            ? "正在执行 · " + block.actions.join("、") : block.role + " 正在思考"}</div></div>
        </div>}
      {tasks.map(id=><button key={id} className="task-entry" onClick={()=>openTask(id)}><ListChecks size={14}/>任务 #{id}<span>查看任务卡</span></button>)}
      {block.reply && visibleReply === replyId && <Suspense fallback={typesetting}>
        <div className={"agent-result" + (block.reply.id > historyEnd ? " answer-enter" : "")} aria-label="最终答复">
          <div className="answer-content"><Markdown text={block.reply.text} sources={sources}/></div>
        </div>
      </Suspense>}
      {cards}
      {block.reply && visibleReply === replyId && <CopyReply text={block.reply.text}/>}
      {block.error && <p className="agent-failure">{block.error.text}</p>}
    </div>
  </article>;
}

export function ChatTimeline({messages, execution,openTask,openVersion,versions,selected}: {messages: Message[]; execution: Execution;openTask:(id:number)=>void;openVersion:(id:number)=>void;versions:VersionRow[];selected:number}) {
  // 初次快照或重新打开对话时直接展示历史；只有这次打开后收到的消息才播放入场。
  const [historyEnd] = useState(() => messages.at(-1)?.id ?? 0);
  const [initialRun] = useState(execution.active?.id);
  const active = !!execution.active;
  useEffect(() => { if (active) void loadMarkdown().catch(() => {}); }, [active]);
  const rows = conversation(messages, execution);
  // 一版只放一张卡。轮次已有最终回复时，把对应交付卡放在答复下方。
  const cards = new Map<number,string>();
  for (const row of rows) {
    if (row.type!=="agent") continue;
    for (const step of row.steps) if (step.kind==="version" && step.version) cards.set(step.version,row.key);
    if (row.reply?.version) cards.set(row.reply.version,row.key);
  }
  const sourcesByRun = new Map<number, WebSource[]>();
  for (const m of messages) {
    if (m.run_id && m.sources?.length)
      sourcesByRun.set(m.run_id, [...(sourcesByRun.get(m.run_id) || []), ...m.sources.filter(s => /^https?:\/\//i.test(s.url))]);
  }
  return <>{rows.map((row, index) => {
    const date = new Date(row.date);
    const showDate = row.date && (!index || date.toDateString() !== new Date(rows[index-1].date).toDateString());
    return <Fragment key={row.key}>
      {showDate && <time className="day" dateTime={row.date}>{date.toLocaleDateString("zh-CN", {month:"long", day:"numeric"})}</time>}
      {row.type === "agent" ? <AgentTurn block={row} openTask={openTask} openVersion={openVersion} sources={sourcesByRun.get(row.run ?? 0) || noSources} historyEnd={historyEnd}
        cards={[...cards].filter(([,key])=>row.key===key).map(([id])=><VersionCard key={id} id={id} rows={versions} selected={selected} open={openVersion}/>)}
        fresh={row.firstId === undefined ? row.run !== initialRun : row.firstId > historyEnd}/> : row.type === "user" ?
        <article className={"user-turn" + (row.message.id > historyEnd ? " turn-enter" : "")} aria-label="用户消息"><div className="bubble" title={date.toLocaleString("zh-CN")}>{row.message.reply_to && <small className="reply-reference">回复问题 #{row.message.reply_to}</small>}<MentionText text={row.message.text} />
          {row.message.attachments?.map(file=><a className="message-file" key={file.id} download href={currentRoot+"/api/attachments/"+file.id}><FileCode2 size={14}/>{file.path}</a>)}
        </div></article>
        : row.message.kind==="version" && row.message.version ? <VersionCard id={row.message.version} rows={versions} selected={selected} open={openVersion}/>
        : <p className="system-notice">{row.message.version ? <button className="version-link" onClick={()=>openVersion(row.message.version!)}>{row.message.text}</button> : row.message.text}</p>}
    </Fragment>;
  })}</>;
}
