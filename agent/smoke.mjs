import { randomBytes } from "node:crypto";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { thinkingLevel } from "./capabilities.mjs";
import {
  createAgentSession,
  ModelRuntime,
  SessionManager,
} from "@earendil-works/pi-coding-agent";

if (!process.env.DEEPSEEK_API_KEY)
  throw new Error("请在运行时配置 DEEPSEEK_API_KEY");
const dir = await mkdtemp(join(tmpdir(), "atmos-probe-"));
const token = randomBytes(6).toString("hex");
const runtime = await ModelRuntime.create();
const model = runtime.getModel("deepseek", "deepseek-flash");
if (!model) throw new Error("Pi 未找到 deepseek-flash");
let session;
try {
  await writeFile(join(dir, "probe.txt"), token);
  ({ session } = await createAgentSession({
    modelRuntime: runtime,
    model,
    cwd: dir,
    tools: ["read"],
    sessionManager: SessionManager.inMemory(dir),
    thinkingLevel,
  }));
  let usedRead = false;
  session.subscribe((event) => {
    if (
      event.type === "tool_execution_end" &&
      event.toolName === "read" &&
      !event.isError
    )
      usedRead = true;
  });
  const answer = () =>
    session.state.messages
      .filter((m) => m.role === "assistant")
      .at(-1)
      ?.content.filter((p) => p.type === "text")
      .map((p) => p.text)
      .join("") ?? "";
  await session.prompt(
    "调用 read 读取当前目录 probe.txt，仅回答文件里的字符串。",
  );
  if (!usedRead || !answer().includes(token))
    throw new Error("模型或 Pi 工具往返未通过");
  const reasoned = session.state.messages.some(m => m.role === "assistant" &&
    m.content.some(p => p.type === "thinking" && p.thinking?.trim()));
  if (!reasoned) throw new Error("模型未返回可确认的思考段落");
  console.log("PASS DeepSeek thinking", thinkingLevel);
  console.log("PASS DeepSeek + Pi read");
  if (process.argv[2]) {
    const screenshot = await readFile(process.argv[2]);
    await session.prompt("图片中 SAMPLE 后面的六位数字是什么？只答数字。", {
      images: [
        {
          type: "image",
          mimeType: "image/png",
          data: screenshot.toString("base64"),
        },
      ],
    });
    if (
      !/^\d{6}$/.test(process.argv[3] ?? "") ||
      !answer().includes(process.argv[3])
    )
      throw new Error("截图中的标记未得到验证");
    console.log("PASS DeepSeek screenshot");
  }
} finally {
  session?.dispose();
  await rm(dir, { recursive: true, force: true });
}
