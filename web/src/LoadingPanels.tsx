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
  // 已生成作品始终在另一个来源运行，使该作品可以使用自身的浏览器存储。
  const workOrigin = url && /^https?:\/\//.test(url) && /\/v\/\d+\/index\.html$/.test(url) &&
    new URL(url).origin !== window.location.origin ? new URL(url).origin : null;
  const [state, setState] = useState<"pending" | "ready" | "slow">("pending");
  useEffect(() => {
    // 固定示例使用不透明来源，生成作品使用自己的预览来源；均只接收本次 iframe 的信号。
    const slow = window.setTimeout(() => setState("slow"), 20000);
    const receive = (event: MessageEvent) => {
      // 已发布的历史版本也使用此消息，品牌更名后继续兼容。
      if (event.origin === (workOrigin || "null") && event.source === frame.current?.contentWindow &&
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
  }, [url, workOrigin]);

  return (
    <div className="preview-stage" aria-busy={state === "pending"}>
      <iframe ref={frame} title="独立应用预览" src={url || undefined} sandbox={workOrigin ? "allow-scripts allow-same-origin" : "allow-scripts"}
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
