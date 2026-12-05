// 从运行时实际使用的 Unix socket 走一遍构建、桌面和手机操作，无需模型密钥。
import assert from "node:assert/strict";
import { sandbox } from "./sandbox.mjs";
const source = `import {useState} from 'react';
export default function App(){const [n,set]=useState(0);return <button onClick={()=>set(n+1)}>{'Pages '+n}</button>}`;
const bundle = await sandbox("build", { files: { "src/App.tsx": source } });
const assets = {
  html: '<meta charset="utf-8"><div id="root"></div><script src="./app.js"></script>',
  ...bundle,
};
const checks = await Promise.all(
  ["desktop", "mobile"].map((viewport) =>
    sandbox("inspect", {
      assets,
      viewport,
      steps: [
        { action: "click", target: "Pages 0" },
        { action: "text", target: "Pages 1" },
      ],
    }),
  ),
);
for (const check of checks) {
  assert.equal(
    check.ok,
    true,
    JSON.stringify({ failure: check.failure, errors: check.errors }),
  );
  assert.ok(Buffer.from(check.image, "base64").length > 800);
}
console.log("PASS 隔离容器中的 Vite 构建、双视口点击与截图");
