import { createServer } from "node:http";
import { ModelRuntime } from "@earendil-works/pi-coding-agent";
import { setTimeout as delay } from "node:timers/promises";
import { runTeam } from "./team.mjs";
import { sandbox } from "./sandbox.mjs";
import { thinkingLevel, webSearchRoles } from "./capabilities.mjs";

const registry = await ModelRuntime.create();
const model = registry.getModel("deepseek", "deepseek-flash");
if (!model) throw new Error("Pi 模型目录缺少 deepseek-flash");

// 健康检查只读取模型目录和配置状态，付费联调通过容器内的 smoke 命令执行。
createServer(async (request, response) => {
  const url = new URL(request.url || "/", "http://agent");
  const match = request.method === "GET" && /^\/thumbnail\/([1-9]\d*)$/.exec(url.pathname);
  if (match) {
    try {
      const assets = {};
      for (const [name, file] of [["html","index.html"],["js","app.js"],["css","app.css"]]) {
        const res = await fetch(projectApi + projectPrefix(url.searchParams.get("project")) + "/v/" + match[1] + "/" + file,{signal:AbortSignal.timeout(10000)});
        if (!res.ok) throw Error("版本产物尚未就绪");
        assets[name] = await res.text();
      }
      const {image} = await sandbox("inspect", {assets,viewport:"desktop",thumbnail:true,steps:[]});
      response.writeHead(200,{"Content-Type":"image/jpeg"}).end(Buffer.from(image,"base64"));
    } catch {response.writeHead(503).end();}
    return;
  }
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
function projectPrefix(id) {
  if (!id || id === "default") return "";
  if (!/^[0-9a-f]{32}$/.test(id)) throw Error("项目编号无效");
  return "/p/" + id;
}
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
      const job = await post("/internal/jobs/run", {});
      if (job) {
        const call = (op, data) =>
          post(projectPrefix(job.project) + "/internal/runs/" + job.id + "/" + op, {
            ...data,
            lease: job.lease,
          });
        const controller = new AbortController();
        const heartbeat = setInterval(() => {
          call("heartbeat", {}).catch(() => controller.abort());
        }, 2000);
        try {
          let current = job;
          for (;;) {
            const reply = await runTeam(current,registry,model,call,controller.signal);
            const result = await call("finish",reply);
            if (!result.continueRole) break;
            current = {...job,pending:[],resuming:false,...result};
          }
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
// 一项任务等待用户澄清时，另一项目仍可执行。项目内的先后顺序由自己的租约与队列维护。
void work();

// 手动保存也使用同一隔离构建器。与模型轮次分别领取，重启后可继续构建已落库的快照。
async function buildManualVersions() {
  for (;;) {
    try {
      const job = await post("/internal/jobs/build", {});
      if (job) {
        let result;
        try { result = await sandbox("build", {files: job.files}); }
        catch (error) { result = {error: String(error.message || error).slice(0,2500)}; }
        await post(projectPrefix(job.project) + "/internal/builds/" + job.version, {token: job.token, ...result});
        continue;
      }
    } catch (error) { console.warn("手动构建待重试：", error.message); }
    await delay(1000);
  }
}
void buildManualVersions();
