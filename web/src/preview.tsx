import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Hash, Plus } from "lucide-react";
import "./preview.css";

function Preview() {
  const [count, setCount] = useState(0);
  useEffect(() => {
    if (window.parent === window) return;
    // 此时按钮的事件处理器已经挂载。父页可在缓存命中或切换视图后再次确认。
    const ready = () => window.parent.postMessage("atmos:preview-ready", "*");
    const check = (event: MessageEvent) => {
      if (event.source === window.parent && event.data === "atmos:check-preview") ready();
    };
    window.addEventListener("message", check);
    ready();
    return () => window.removeEventListener("message", check);
  }, []);
  const candidate = new URLSearchParams(location.search).get("sample");
  const sample = candidate && /^\d{6}$/.test(candidate) ? candidate : null;
  return (
    <main className="preview-page">
      <header>
        <span>
          <Hash size={18} /> 计数器
        </span>
        <time>
          {new Intl.DateTimeFormat("zh-CN", {
            year: "numeric",
            month: "long",
            day: "numeric",
          }).format(new Date())}
        </time>
      </header>
      <div className="stage">
        <section className="specimen">
          <div className="ruler" aria-hidden="true"></div>
          <h1>交互计数器</h1>
          <output aria-live="polite">{String(count).padStart(2, "0")}</output>
          <button onClick={() => setCount((n) => n + 1)}>
            <Plus size={16} />
            增加一次
          </button>
          {sample && <p className="sample">SAMPLE {sample}</p>}
        </section>
      </div>
    </main>
  );
}
createRoot(document.getElementById("root")!).render(<Preview />);
