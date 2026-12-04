import { useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";

function Preview() {
  const [count, setCount] = useState(0);
  const candidate = new URLSearchParams(location.search).get("sample");
  const sample = candidate && /^\d{6}$/.test(candidate) ? candidate : null;
  return (
    <main className="preview-page">
      <div className="specimen">
        <div className="ruler" aria-hidden="true"></div>
        <p className="eyebrow">PREVIEW / 预览检查</p>
        <h1>交互计数器</h1>
        <output aria-live="polite">{String(count).padStart(2, "0")}</output>
        <button onClick={() => setCount((n) => n + 1)}>
          增加一次 <span aria-hidden="true">↗</span>
        </button>
        {sample && <p className="sample">SAMPLE {sample}</p>}
      </div>
    </main>
  );
}
createRoot(document.getElementById("root")!).render(<Preview />);
