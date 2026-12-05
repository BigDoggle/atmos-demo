import { useEffect, useLayoutEffect, useState, type FormEvent } from "react";

type Message = { id: number; text: string; created_at: string };
type Snapshot = { messages: Message[]; cursor: number; preview: string };
type Runtime = { runtime: string; model: string; key_configured: boolean };

export function useSharedProject() {
  const [items, setItems] = useState<Message[]>([]);
  const [historyReady, setHistoryReady] = useState(false);
  const [preview, setPreview] = useState("");
  const [runtime, setRuntime] = useState<Runtime>();
  const [sync, setSync] = useState("连接中");

  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState<{ text: string; id: string }>();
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
        setHistoryReady(true);
        events = new EventSource("/api/events?after=" + project.cursor);
        events.onopen = () => setSync("已同步");
        events.onerror = () => setSync("重新连接中");
        events.onmessage = (event) => receive(JSON.parse(event.data));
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

  async function submit(event: FormEvent) {
    event.preventDefault();
    const text = draft.trim();
    if (busy || !text) return;
    // 首次提交可能已落库，重试同一正文时复用请求标识。
    const current =
      attempt?.text === text ? attempt : { text, id: crypto.randomUUID() };
    setAttempt(current);
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/messages", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ operation_id: current.id, text }),
      });
      if (!response.ok) throw Error();
      receive(await response.json());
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
    preview,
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
