import { useCallback, useEffect, useLayoutEffect, useState, type FormEvent } from "react";
import type { Head } from "./useVersionEditor";

export type WebSource = { title: string; url: string };
export type Message = { id: number; text: string; created_at: string; author?: string; kind?: string; run_id?: number | null; version?: number | null; sources?: WebSource[]; task_id?: number | null };
export type TaskSummary = {id:number; run_id:number; sender:string; recipient:string; goal:string; status:string; revision:number};
export type Execution = {
  active: {id: number; recipient: string; status: string} | null;
  queue: {id:number; text:string; recipient:string}[];
  activeTools?: {role:string; call_id:string; label:string}[];
  tasks?: TaskSummary[];
  version:number; previewVersion:number;
  epoch?:number; historyRevision?:number; reviewVersion?:number;
};
const idle: Execution = {active:null, queue:[], version:0, previewVersion:0};
type Snapshot = { messages: Message[]; cursor: number; preview: string; execution?:Execution };
type Runtime = { runtime: string; model: string; key_configured: boolean; thinking_level?: string; web_search?: {provider:string; roles:string[]} };

export function useSharedProject() {
  const [items, setItems] = useState<Message[]>([]);
  const [historyReady, setHistoryReady] = useState(false);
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
    let alive = true;
    let events: EventSource | undefined;
    async function connect() {
      try {
        const response = await fetch("/api/project", { signal: AbortSignal.timeout(20000) });
        if (!response.ok) throw Error();
        const project: Snapshot = await response.json();
        if (!alive) return;
        setPreview(project.preview);
        setItems(project.messages);
        setExecution(project.execution ?? idle);
        setHistoryReady(true);
        events = new EventSource("/api/events?after=" + project.cursor);
        events.onopen = () => setSync("已同步");
        events.onerror = () => setSync("重新连接中");
        events.onmessage = (event) => receive(JSON.parse(event.data));
        events.addEventListener("execution", event => {
          const next:Execution = JSON.parse(event.data);
          setExecution(old => (next.historyRevision ?? 0) < (old.historyRevision ?? 0) ? old : next);
        });
      } catch {
        if (alive) setSync("连接失败");
      }
    }
    void connect();
    void fetch("/api/runtime")
      .then((r) => (r.ok ? r.json() : undefined))
      .then((value) => {
        if (alive) setRuntime(value);
      })
      .catch(() => {});
    return () => {
      alive = false;
      events?.close();
    };
  }, [retry]);

  async function submit(event: FormEvent, team:boolean) {
    event.preventDefault();
    const text = draft.trim();
    if (busy || !text) return;
    // 首次提交可能已落库，重试同一正文时复用请求标识。
    const current =
      attempt?.text === text ? attempt : { text, team, anchor:items.at(-1)?.id ?? 0, id: crypto.randomUUID() };
    setAttempt(current);
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/messages", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ operation_id: current.id, text, team:current.team, anchor:current.anchor }),
      });
      if (!response.ok) throw Error();
      const saved = await response.json();
      if (!saved.queued) receive(saved);
      setDraft("");
      setAttempt(undefined);
    } catch {
      setError("未确认发送结果，请重试。");
    } finally {
      setBusy(false);
    }
  }

  return {
    items,
    historyReady,
    preview: preview && execution.previewVersion ? preview.replace(/\/$/, "") + "/v/" + execution.previewVersion + "/index.html" : preview,
    execution,
    updateHead,
    recover: async (decision: "resume" | "skip") => {
      if (!execution.active) return;
      try {
        const response = await fetch("/api/runs/"+execution.active.id+"/"+decision,{method:"POST"});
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
