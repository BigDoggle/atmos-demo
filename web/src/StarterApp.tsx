import { useState } from "react";
import "./preview.css";

export default function App() {
  const [count, setCount] = useState(0);
  const candidate = new URLSearchParams(location.search).get("sample");
  const sample = candidate && /^\d{6}$/.test(candidate) ? candidate : null;
  return (
    <main className="preview-page">
      <header>
        <span>
          <span aria-hidden="true">#</span> 计数器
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
            <span aria-hidden="true">＋</span>
            增加一次
          </button>
          {sample && <p className="sample">SAMPLE {sample}</p>}
        </section>
      </div>
    </main>
  );
}
