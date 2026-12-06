import { projectFetch, currentRoot, projectRoot } from "./projectPaths";
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type FormEvent } from "react";
import type { Head } from "./useVersionEditor";

export type WebSource = { title: string; url: string };
export type Message = { id: number; text: string; created_at: string; author?: string; kind?: string; reply_to?:number|null; run_id?: number | null; version?: number | null; sources?: WebSource[]; task_id?: number | null };
export type TaskSummary = {id:number; run_id:number; sender:string; recipient:string; goal:string; status:string; revision:number};
export type QueueAction = "pause"|"play"|"move"|"edit"|"remove"|"send_item"|"guide"|"answer";
export type QueueInput = {item?:number;run?:number;before?:number|null;text?:string;expected?:string;question?:number};
export type Execution = {
  paused?: boolean;
  questions?: {id:number;role:string;text:string;task:number|null}[];
  active: {id: number; recipient: string; status: string} | null;
  queue: {id:number; text:string; recipient:string}[];
  activeTools?: {role:string; call_id:string; label:string}[];
  tasks?: TaskSummary[];
  version:number; previewVersion:number;
  epoch?:number; historyRevision?:number; reviewVersion?:number; shareRevision?:number;
};
const idle: Execution = {active:null, queue:[], version:0, previewVersion:0};
type Snapshot = { messages: Message[]; cursor: number; preview: string; artifactOrigin?:string; execution?:Execution };
type Runtime = { runtime: string; model: string; key_configured: boolean; thinking_level?: string; web_search?: {provider:string; roles:string[]} };

export function useSharedProject(inWorkspace:boolean) {
  const [items, setItems] = useState<Message[]>([]);
  const [historyReady, setHistoryReady] = useState(false);
  const [artifactOrigin,setArtifactOrigin] = useState("");
  const [preview, setPreview] = useState("");
  const [execution, setExecution] = useState<Execution>(idle);
  const updateHead = useCallback((head:Head) => setExecution(old =>
    head.historyRevision < (old.historyRevision ?? 0) ? old : {...old,...head}), []);
  const [runtime, setRuntime] = useState<Runtime>();
  const [sync, setSync] = useState("连接中");

  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState<{ text: string; id: string; team:boolean; anchor:number }>();
  const pendingControls = useRef(new Map<string,string>());
  const [retry, setRetry] = useState(0);

  useLayoutEffect(() => {
    const configured = document.querySelector<HTMLMetaElement>('meta[name="preview-origin"]')?.content;
    if (configured && /^https?:\/\//.test(configured)) setPreview(configured);
    // 静态 HTML 已可输入。接管时读取原生输入框，保留用户较早键入的内容。
    setDraft(document.querySelector<HTMLTextAreaElement>(".composer textarea")?.value ?? "");
  }, []);

  function receive(message: Message) {
    setItems((old) =>
      old.some((x) => x.id === message.id)
        ? old
        : [...old, message].sort((a, b) => a.id - b.id).slice(-100),
    );
  }

  useEffect(() => {
    if (!inWorkspace) return;
    let alive = true;
    let events: EventSource | undefined;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let backoff = 800;
    let hadSnapshot = false;
    function reconnect() {
      if (!alive || timer !== undefined) return;
      events?.close();
      setSync("重新连接中");
      timer = setTimeout(()=>{timer=undefined;void connect();},backoff);
      backoff = Math.min(backoff*2,5000);
    }
    async function connect() {
      try {
        const response = await projectFetch("/api/project", { signal: AbortSignal.timeout(20000) });
        if (!response.ok) throw Error();
        const project: Snapshot = await response.json();
        if (!alive) return;
        setPreview(project.preview);
        setArtifactOrigin(project.artifactOrigin || project.preview);
        setItems(project.messages);
        setExecution(project.execution ?? idle);
        setHistoryReady(true);
        hadSnapshot = true;
        events = new EventSource(currentRoot+"/api/events?after=" + project.cursor);
        events.onopen = () => {backoff=800;setSync("已同步");};
        // 重启窗口可能返回 502，此时原生 EventSource 会永久关闭。重读带游标的快照再订阅。
        events.onerror = reconnect;
        events.onmessage = (event) => receive(JSON.parse(event.data));
        events.addEventListener("execution", event => {
          const next:Execution = JSON.parse(event.data);
          setExecution(old => (next.historyRevision ?? 0) < (old.historyRevision ?? 0) ? old : next);
        });
      } catch {
        if (alive && hadSnapshot) reconnect();
        else if (alive) setSync("连接失败");
      }
    }
    void connect();
    void projectFetch("/api/runtime")
      .then((r) => (r.ok ? r.json() : undefined))
      .then((value) => {
        if (alive) setRuntime(value);
      })
      .catch(() => {});
    return () => {
      alive = false;
      clearTimeout(timer);
      events?.close();
    };
  }, [retry,inWorkspace]);

  async function submit(event: FormEvent, team:boolean, create=false) {
    event.preventDefault();
    const text = draft.trim();
    if (busy || !text) return;
    // 首次提交可能已落库，重试同一正文时复用请求标识。
    const current =
      attempt?.text === text && attempt.team === team ? attempt : { text, team, anchor:items.at(-1)?.id ?? 0, id: crypto.randomUUID() };
    setAttempt(current);
    setBusy(true);
    setError("");
    try {
      const response = await fetch(create ? "/api/projects" : currentRoot+"/api/messages", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ operation_id: current.id, text, team:current.team, anchor:current.anchor }),
      });
      if (!response.ok) throw Error();
      const saved = await response.json();
      if (create) {location.assign(projectRoot(saved.id)+"/"); return;}
      if (!saved.queued) receive(saved);
      setDraft("");
      setAttempt(undefined);
    } catch {
      setError("未确认发送结果，请重试。");
    } finally {
      setBusy(false);
    }
  }

  async function control(action:QueueAction, data:QueueInput = {}) {
    // 网络结果未知时复用同一编号；双击及跨端竞争由数据库事务裁定。
    const key = JSON.stringify([action,data]);
    const id = pendingControls.current.get(key) ?? crypto.randomUUID();
    pendingControls.current.set(key,id);
    try {
      const res = await projectFetch("/api/queue",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({action,...data,operation_id:id})});
      if (!res.ok) {
        if (res.status < 500) pendingControls.current.delete(key);
        throw Error((await res.json()).detail || "队列操作失败");
      }
      pendingControls.current.delete(key);
      setError("");
      // 共享状态由同一 SSE 流顺序应用，避免慢到的 HTTP 回复倒退队列。
      return true;
    } catch (e) {
      setError(e instanceof Error ? e.message : "未确认队列操作，请重试。");
      return false;
    }
  }

  return {
    control,
    items,
    historyReady,
    artifactOrigin:artifactOrigin || preview,
    preview: artifactOrigin && execution.previewVersion ? artifactOrigin.replace(/\/$/, "") + "/v/" + execution.previewVersion + "/index.html" : preview,
    execution,
    updateHead,
    recover: async (decision: "resume" | "skip" | "stop") => {
      if (!execution.active) return;
      try {
        const response = await projectFetch("/api/runs/"+execution.active.id+"/"+decision,{method:"POST"});
        if (!response.ok) throw Error();
        setExecution(await response.json());
        setError("");
      } catch { setError("任务状态已变化，请刷新后重试。"); }
    },
    runtime,
    sync,
    retryConnection: () => {
      setSync("连接中");
      setRetry((n) => n + 1);
    },
    draft,
    setDraft,
    busy,
    error,
    submit,
  };
}
