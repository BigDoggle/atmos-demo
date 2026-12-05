import { readFile, writeFile } from "node:fs/promises";
import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { createServer } from "vite";

// 在构建时渲染同一棵工作台组件树。线上仍由 Caddy 提供静态文件。
const vite = await createServer({ server: { middlewareMode: true, hmr: false }, appType: "custom" });
try {
  const { Workbench } = await vite.ssrLoadModule("/src/main.tsx");
  const entry = "dist/index.html";
  const html = await readFile(entry, "utf8");
  const stylesheet = html.match(/<link rel="stylesheet"[^>]*href="([^"]+)"[^>]*>/);
  if (!stylesheet) throw new Error("找不到工作台首屏样式");
  const css = await readFile("dist" + stylesheet[1], "utf8");
  await writeFile(entry, html
    .replace(stylesheet[0], () => `<style>${css}</style>`)
    .replace('<div id="root"></div>', () => `<div id="root">${renderToString(createElement(Workbench))}</div>`));
} finally {
  await vite.close();
}
