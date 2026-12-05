import { createServer } from "node:http";
import { ModelRuntime } from "@earendil-works/pi-coding-agent";
import { setTimeout as delay } from "node:timers/promises";
import { runTeam } from "./team.mjs";
import { thinkingLevel, webSearchRoles } from "./capabilities.mjs";

const registry = await ModelRuntime.create();
const model = registry.getModel("deepseek", "deepseek-flash");
if (!model) throw new Error("Pi 模型目录缺少 deepseek-flash");

// 健康检查只读取模型目录和配置状态，付费联调通过容器内的 smoke 命令执行。
createServer((request, response) => {
  if (request.method !== "GET" || request.url !== "/health") {
    response.writeHead(404).end();
    return;
  }
  response.writeHead(200, { "Content-Type": "application/json" });
  response.end(
    JSON.stringify({
      status: "ready",
      runtime: "Pi",
      model: model.id,
      thinking_level: thinkingLevel,
      web_search: { provider: "Exa", roles: webSearchRoles },
      key_configured: Boolean(process.env.DEEPSEEK_API_KEY),
    }),
  );
}).listen(3001, "0.0.0.0");

const projectApi = process.env.PROJECT_API || "http://api:8000";
async function post(path, data) {
  const response = await fetch(projectApi + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
    signal: AbortSignal.timeout(15000),
  });
  if (!response.ok)
    throw Error(
      "项目服务 " +
        response.status +
        " · " +
        (await response.text()).slice(0, 250),
    );
  return response.json();
}

// 项目租约只由服务端发放。关闭浏览器不会打断正在运行的 Pi 会话。
async function work() {
  for (;;) {
    try {
      const job = await post("/internal/claim", {});
      if (job) {
        const call = (op, data) =>
          post("/internal/runs/" + job.id + "/" + op, {
            ...data,
            lease: job.lease,
          });
        const controller = new AbortController();
        const heartbeat = setInterval(() => {
          call("heartbeat", {}).catch(() => controller.abort());
        }, 10000);
        try {
          const reply = await runTeam(job, registry, model, call, controller.signal);
          await call("finish", reply);
        } catch (e) {
          await call("finish", { error: String(e.message || e).slice(0, 500) });
        } finally {
          clearInterval(heartbeat);
        }
      }
    } catch (e) {
      console.warn("等待项目服务：", e.message);
      await delay(3000);
    }
    await delay(600);
  }
}
void work();
