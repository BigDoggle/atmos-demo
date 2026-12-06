import { posix } from "node:path";
import { build } from "esbuild";
import { build as viteBuild } from "vite";
const entry = `
import React, { useEffect } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
function Work() {
  useEffect(() => {
    const ready = () => { if (parent !== window) parent.postMessage("atoms:preview-ready", "*"); };
    const check = e => { if (e.source === parent && e.data === "atoms:check-preview") ready(); };
    window.addEventListener("message", check);
    ready();
    return () => window.removeEventListener("message", check);
  }, []);
  return <App />;
}
createRoot(document.getElementById("root")).render(<Work />);
`;

export function applyChanges(files, changes) {
  const next = { ...files };
  for (const { path, content } of changes) {
    if (
      !/^src\/(?:[A-Za-z0-9_-]+\/)*[A-Za-z0-9_-]+\.(?:tsx?|jsx?|css)$/.test(
        path,
      )
    ) {
      throw Error("文件必须是 src/ 下的 TS、JS、JSX、TSX 或 CSS 文件");
    }
    if (content === null) delete next[path];
    else next[path] = content;
  }
  if (
    Object.keys(next).length > 80 ||
    Buffer.byteLength(JSON.stringify(next)) > 1_000_000
  )
    throw Error("当前作品超过 80 个文件或 1 MB");
  return next;
}

export async function compile(files) {
  // 用户文件只存在于虚拟文件系统。只有可信的 React 依赖才交给文件解析器。
  const sources = { ...files, "src/:entry.tsx": entry };
  const result = await build({
    bundle: true,
    entryPoints: ["atoms:entry"],
    outfile: "app.js",
    write: false,
    platform: "browser",
    format: "esm",
    target: "es2022",
    jsx: "automatic",
    define: { "import.meta": "{}" },
    logLevel: "silent",
    plugins: [
      {
        name: "project-source",
        setup(builder) {
          builder.onResolve({ filter: /^atoms:entry$/ }, (args) =>
            args.kind === "entry-point"
              ? { path: "src/:entry.tsx", namespace: "project" }
              : undefined,
          );
          builder.onResolve(
            { filter: /.*/, namespace: "project" },
            ({ path, importer }) => {
              if (
                [
                  "react",
                  "react/jsx-runtime",
                  "react-dom/client",
                  "react-dom",
                ].includes(path)
              )
                return { path, external: true };
              if (/^\.\.?\//.test(path)) {
                const base = posix.join(posix.dirname(importer), path);
                for (const suffix of [
                  "",
                  ".tsx",
                  ".ts",
                  ".jsx",
                  ".js",
                  "/index.tsx",
                  "/index.ts",
                ]) {
                  if (Object.hasOwn(files, base + suffix))
                    return { path: base + suffix, namespace: "project" };
                }
              }
              throw Error("无法解析作品依赖：" + path);
            },
          );
          builder.onLoad(
            { filter: /.*/, namespace: "project" },
            ({ path }) => ({
              contents: sources[path],
              loader: posix.extname(path).slice(1),
            }),
          );
        },
      },
    ],
  });
  // Vite 只接收已解析完的作品模块和固定的框架依赖，不读取作品配置或 .env。
  const module = result.outputFiles.find((f) => f.path.endsWith(".js")).text;
  const virtualEntry = "\0atoms-entry";
  const bundle = await viteBuild({
    configFile: false,
    envFile: false,
    publicDir: false,
    logLevel: "silent",
    plugins: [
      {
        name: "atoms-entry",
        resolveId: (id) => (id === "virtual:work" ? virtualEntry : null),
        load: (id) => (id === virtualEntry ? module : null),
      },
    ],
    define: { "process.env.NODE_ENV": '"production"' },
    build: {
      write: false,
      rolldownOptions: { input: "virtual:work" },
      lib: { entry: "virtual:work", name: "AtomsWork", formats: ["iife"] },
    },
  });
  const output = (Array.isArray(bundle) ? bundle[0] : bundle).output;
  return {
    js: output.find((f) => f.type === "chunk" && f.isEntry).code,
    css: result.outputFiles.find((f) => f.path.endsWith(".css"))?.text || "",
  };
}
