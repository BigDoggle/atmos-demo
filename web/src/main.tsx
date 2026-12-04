import { useEffect, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";

type Message = { id: number; text: string; created_at: string };
type Snapshot = { messages: Message[]; cursor: number; preview: string };
type Runtime = { runtime: string; model: string; key_configured: boolean };

function Workbench() {
  const [items, setItems] = useState<Message[]>([]);
  const [preview, setPreview] = useState("");
  const [runtime, setRuntime] = useState<Runtime>();
  const [sync, setSync] = useState("连接中");
  const [tab, setTab] = useState<"project" | "preview">("project");
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState<{ text: string; id: string }>();
  const [retry, setRetry] = useState(0);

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
        const response = await fetch("/api/project");
        if (!response.ok) throw Error();
        const project: Snapshot = await response.json();
        if (!alive) return;
        setPreview(project.preview);
        setItems(project.messages);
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

  return (
    <main className="workbench">
      <header>
        <div className="brand">
          <span className="mark" aria-hidden="true">
            a
          </span>
          Atmos
        </div>
        <span className="connection" role="status">
          <i className={sync === "已同步" ? "online" : ""} />
          {sync}
          {sync === "连接失败" && (
            <button onClick={() => setRetry((n) => n + 1)}>重试</button>
          )}
        </span>
      </header>
      <div className="page-title">
        <p className="eyebrow">PROJECT WORKSPACE</p>
        <h1>共享工作台</h1>
      </div>
      <nav aria-label="面板">
        <button
          aria-pressed={tab === "project"}
          onClick={() => setTab("project")}
        >
          项目记录
        </button>
        <button
          aria-pressed={tab === "preview"}
          onClick={() => setTab("preview")}
        >
          预览
        </button>
      </nav>
      <div className="panels">
        <section className={"records " + (tab === "project" ? "selected" : "")}>
          <h2>项目记录</h2>
          <div className="feed" aria-live="polite">
            {items.length ? (
              items.map((item) => (
                <article key={item.id}>
                  <time dateTime={item.created_at}>
                    {new Date(item.created_at).toLocaleString("zh-CN", {
                      month: "2-digit",
                      day: "2-digit",
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                  </time>
                  <p>{item.text}</p>
                </article>
              ))
            ) : (
              <div className="empty">
                <h3>还没有项目记录</h3>
                <p>写下第一条需求，其他设备打开后也能看到。</p>
              </div>
            )}
          </div>
          <form onSubmit={submit}>
            <label htmlFor="note">共享留言</label>
            <textarea
              id="note"
              rows={3}
              maxLength={2000}
              disabled={busy}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder="记录需求或想法…"
            />
            <div className="actions">
              <span role="alert">{error}</span>
              <button disabled={!draft.trim() || busy || !preview}>
                {busy ? "发送中" : "发送留言"}
              </button>
            </div>
          </form>
        </section>
        <section
          className={"preview-panel " + (tab === "preview" ? "selected" : "")}
        >
          <div className="panel-head">
            <h2>预览</h2>
            {preview && (
              <a href={preview} target="_blank" rel="noreferrer">
                独立打开 ↗
              </a>
            )}
          </div>
          {preview && (
            <iframe
              title="独立应用预览"
              src={preview}
              sandbox="allow-scripts"
              referrerPolicy="no-referrer"
            />
          )}
          <footer>
            <span>
              {runtime
                ? runtime.runtime + " / " + runtime.model
                : "正在读取运行时状态"}
            </span>
            <span>初始化预览</span>
          </footer>
        </section>
      </div>
    </main>
  );
}
createRoot(document.getElementById("root")!).render(<Workbench />);
