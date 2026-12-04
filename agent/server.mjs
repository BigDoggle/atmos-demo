import { createServer } from "node:http";
import { ModelRuntime } from "@earendil-works/pi-coding-agent";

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
      key_configured: Boolean(process.env.DEEPSEEK_API_KEY),
    }),
  );
}).listen(3001, "0.0.0.0");
