import { useEffect, useRef, useState } from "react";

export function ChatSkeleton() {
  return (
    <div className="chat-skeleton skeleton" aria-hidden="true">
      <i className="sk-date" /><i className="sk-bubble" />
      <div className="sk-reply"><i className="sk-avatar" /><div><i /><i /><i /></div></div>
      <i className="sk-bubble short" />
    </div>
  );
}

function PreviewSkeleton() {
  return (
    <div className="preview-cover" aria-hidden="true">
      <div className="preview-skeleton skeleton">
        <header><i /><i /></header>
        <div className="sk-title"><i /><i /></div>
        <div className="sk-cards"><i /><i /><i /></div>
        <i className="sk-block" />
      </div>
    </div>
  );
}

export function PreviewPanel({ url, onRetry }: { url: string; onRetry: () => void }) {
  const frame = useRef<HTMLIFrameElement>(null);
  const [state, setState] = useState<"pending" | "ready" | "slow">("pending");
  useEffect(() => {
    // sandbox 没有 allow-same-origin。每次刷新都新建 iframe，只接收本次窗口发来的就绪信号。
    const slow = window.setTimeout(() => setState("slow"), 20000);
    const receive = (event: MessageEvent) => {
      if (event.origin === "null" && event.source === frame.current?.contentWindow &&
          event.data === "atmos:preview-ready") {
        clearTimeout(slow);
        setState("ready");
      }
    };
    window.addEventListener("message", receive);
    if (frame.current?.dataset.ready === "true") {
      clearTimeout(slow);
      setState("ready");
    }
    window.dispatchEvent(new Event("atmos:preview-attached"));
    frame.current?.contentWindow?.postMessage("atmos:check-preview", "*");
    return () => {
      clearTimeout(slow);
      window.removeEventListener("message", receive);
    };
  }, [url]);

  return (
    <div className="preview-stage" aria-busy={state === "pending"}>
      <iframe ref={frame} title="独立应用预览" src={url || undefined} sandbox="allow-scripts"
        referrerPolicy="no-referrer" tabIndex={state === "ready" ? 0 : -1}
        aria-hidden={state !== "ready"}
        suppressHydrationWarning
        onLoad={() => frame.current?.contentWindow?.postMessage("atmos:check-preview", "*")} />
      {state === "pending" && <PreviewSkeleton />}
      {state === "slow" && <div className="preview-cover panel-retry">
        <p>预览响应较慢</p><button className="pill" onClick={onRetry}>重新加载预览</button>
      </div>}
    </div>
  );
}
