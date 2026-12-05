import { useEffect } from "react";
import { createRoot } from "react-dom/client";
import App from "./StarterApp";

function Preview() {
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
  return <App />;
}
createRoot(document.getElementById("root")!).render(<Preview />);
