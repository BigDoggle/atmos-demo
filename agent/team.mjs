import { access, mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import Type from "typebox";
import {
  createAgentSession,
  DefaultResourceLoader,
  SessionManager,
} from "@earendil-works/pi-coding-agent";
import { applyChanges } from "./build.mjs";
import { sandbox } from "./sandbox.mjs";
import { roles, thinkingLevel, webSearchRoles } from "./capabilities.mjs";
import { rolePrompt } from "./prompts.mjs";
import { searchWeb } from "./web-search.mjs";
const str = Type.String();
const optional = Type.Optional;
const integer = Type.Integer({ minimum: 0 });
const publicNote = optional(Type.String({
  maxLength: 140,
  description: "跟随用户当前的语言，用一句话只说明这一步将查什么、改什么或验证什么。",
}));
const result = (value) => ({
  content: [{ type: "text", text: JSON.stringify(value) }],
  details: {},
});

async function openMemory(role, call) {
  const dir = join("/data/sessions", role);
  await mkdir(dir, { recursive: true });
  const saved = await call("session", { role });
  if (saved) {
    await access(saved.path);
    const manager = SessionManager.open(saved.path, dir);
    if (manager.getSessionId() !== saved.session_id)
      throw Error("会话登记与文件不一致");
    return manager;
  }
  const manager = SessionManager.create(dir, dir);
  // Pi 在第一次助手回复时才落盘。先创建原生会话头，使首次模型调用失败也可重开。
  try {
    await writeFile(
      manager.getSessionFile(),
      JSON.stringify(manager.getHeader()) + "\n",
      { flag: "wx", mode: 0o600 },
    );
  } catch (error) {
    if (error.code !== "EEXIST") throw error;
  }
  await call("session", {
    role,
    path: manager.getSessionFile(),
    session_id: manager.getSessionId(),
  });
  // 以打开已有文件的方式交给 Pi，首次追加时沿用该头部。
  return SessionManager.open(manager.getSessionFile(), dir);
}

export async function runTeam(job, runtime, model, call, signal) {
  if (!process.env.DEEPSEEK_API_KEY)
    throw Error("模型服务未配置 DEEPSEEK_API_KEY");
  let latestVersion = job.savedVersion || undefined;
  let reviewedVersion;
  let unsuccessfulBuilds = 0;
  let inspectionUnavailable = false;
  const sessionsInUse = new Map();
  const waiting = new Set();
  function waitsFor(from, target, seen = new Set()) {
    if (from === target) return true;
    if (seen.has(from)) return false;
    seen.add(from);
    return [...waiting].some(edge => edge.from === from && waitsFor(edge.to, target, seen));
  }
  function turn(role, instruction, options = {}) {
    // 两个并行子任务可能同时相互求助，先排除等待环再排队写角色记忆。
    const edge = { from: options.from, to: role };
    if (edge.from && waitsFor(role, edge.from)) throw Error("该成员正在等待你的结果，请先完成当前交付。");
    if (edge.from) waiting.add(edge);
    // 不同角色可以同时响应，但不能同时往同一角色的 JSONL 分支追加两轮。
    const previous = sessionsInUse.get(role) || Promise.resolve();
    const result = previous
      .catch(() => {})
      .then(() => performTurn(role, instruction, options))
      .finally(() => waiting.delete(edge));
    sessionsInUse.set(role, result);
    return result;
  }
  async function performTurn(role, instruction, { task, from, purpose = "direct", historyRequired = false }) {
    const memory = await openMemory(role, call);
    const publish = (kind, text, version) =>
      call("say", { role, kind, text, version });
    await publish("status", role + " 正在处理");
    const peerQuestion = purpose === "consult";
    const canImplement = !peerQuestion && purpose !== "summary" && purpose !== "review";
    const colleagues = Object.keys(roles).filter(name => name !== role && !waitsFor(name, role));
    let independentTopic = false;
    // 只有用户从另一成员切来时才区分承接与独立问题。判断只看当前原话，不访问聊天历史。
    if (!historyRequired && purpose === "direct" && job.reference && job.reference.role !== role && !job.resuming) {
      const decision = await runtime.completeSimple(model, {
        systemPrompt: "判断回答本条用户请求是否缺少此前其他成员的上下文。必须回看先前方案、成果或未在本条给出的信息时回答 HANDOFF（如“按刚才第二条继续”）。本条已给出所需材料、提出独立问题或发起新的分工时回答 NEW（如“请同事核算以下数字，再给我建议”）。切换角色、编号、要求协作本身都不表示依赖以前的工作。只返回一个标签。",
        messages: [{ role: "user", content: JSON.stringify({
          previousRole: job.reference.role, recipient: role, request: job.text,
        }), timestamp: Date.now() }],
      }, { maxTokens: 32, temperature: 0, signal });
      signal.throwIfAborted();
      const label = decision.content.filter(b => b.type === "text").map(b => b.text).join("").trim();
      independentTopic = label === "NEW";
      historyRequired = !independentTopic;
    }
    let consulted = false,
      delivered = "",
      source,
      built,
      terminalError;
    let stopTurn = () => {};
    const tools = [];
    function tool(name, label, description, fields, execute) {
      tools.push({
        name,
        label,
        description,
        parameters: Type.Object({ ...fields, note: publicNote }),
        execute: async (_id, args) => {
          signal.throwIfAborted();
          if (historyRequired && !consulted && name !== "project_history")
            throw Error("接手时请先调用 project_history 定位项目原文。");
          const value = await execute(args);
          return result(value);
        },
      });
    }
    tool(
      "project_history",
      "查阅项目记录",
      `用于定位本人会话中缺失的共享上下文；本条用户原话已在会话内。支持按消息 ID、作者、关键词和截止 ID 查询，每页最多20条，可翻页。本轮用户消息 #${job.message_id}。` +
        (job.anchor ? ` 发送时参考位置 #${job.anchor}。` : "") +
        (job.reference ? ` 当时可参考 ${job.reference.role} 的对话位置 #${job.reference.id}。` : ""),
      {
        id: optional(integer),
        author: optional(str),
        query: optional(str),
        before: optional(integer),
      },
      async (args) => {
        const rows = await call("history", args);
        if (historyRequired && !consulted && rows.length) session.setActiveToolsByName(roleTools);
        if (rows.length) consulted = true;
        await publish(
          "tool",
          "查阅项目记录" +
            (rows.length
              ? " · #" + rows[0].id + " 至 #" + rows.at(-1).id
              : " · 无匹配记录"),
        );
        return rows;
      },
    );
    if (webSearchRoles.includes(role)) {
      tool("web_search", "联网搜索", "用公开查询词检索网页，返回来源标题、网址及相关摘录。",
        { query: Type.String({ minLength: 1, maxLength: 400 }) },
        async ({ query }) => {
          query = query.trim();
          if (!query) throw Error("请输入搜索词。");
          const hits = await searchWeb(query, signal);
          await call("say", {
            role, kind: "web_search", text: query,
            sources: hits.map(({ title, url }) => ({ title, url })),
          });
          return { query, results: hits };
        });
    }
    tool(
      "recall",
      "回读角色记忆",
      "在自己的 Pi 原始条目中检索，或按条目 ID 回读压缩前的正文。",
      { id: optional(str), query: optional(str), before: optional(str) },
      async (args) => {
        const entries = memory.getEntries();
        const end = args.before
          ? entries.findIndex((e) => e.id === args.before)
          : entries.length;
        const candidates = args.id
          ? [memory.getEntry(args.id)].filter(Boolean)
          : entries.slice(0, Math.max(0, end)).reverse();
        const hits = [];
        for (const e of candidates) {
          const content = e.message?.content;
          const text =
            typeof content === "string"
              ? content
              : Array.isArray(content)
                ? content
                    .filter((p) => p.type === "text")
                    .map((p) => p.text)
                    .join("\n")
                : e.summary;
          if (text && (!args.query || text.includes(args.query)))
            hits.push({ id: e.id, text: args.id ? text : text.slice(0, 800) });
          if (hits.length === 12) break;
        }
        const references = hits.map((entry) => entry.id).join("、") || "无匹配条目";
        await publish("tool", "回读自己的 Pi 会话 · " + references);
        return hits;
      },
    );
    tool(
      "project_source",
      "查看源码",
      "读取当前版本和全部文件名，指定 path 读取文件正文。",
      { path: optional(str) },
      async ({ path }) => {
        source = await call("source", {});
        await publish(
          "tool",
          "读取 V" + source.id + " · " + (path || "文件列表"),
        );
        return path
          ? { version: source.id, path, content: source.files[path] ?? null }
          : {
              version: source.id,
              files: Object.keys(source.files),
              build: source.status,
            };
      },
    );
    if (role === "Alex" && canImplement)
      tool(
        "save_and_build",
        "保存并构建",
        "相对读过的当前版本提交一组文件变更并构建，可据真实错误修复。入口 src/App.tsx 默认导出 React 组件。",
        {
          base: integer,
          changes: Type.Array(
            Type.Object({ path: str, content: Type.Union([str, Type.Null()]) }),
            { minItems: 1 },
          ),
        },
        async (args) => {
          if (!source || source.id !== args.base)
            throw Error("请先用 project_source 读取当前版本");
          if (unsuccessfulBuilds >= 3) {
            terminalError = "构建及两次返工仍未通过，请查看构建记录。";
            stopTurn();
            throw Error(terminalError);
          }
          const files = applyChanges(source.files, args.changes);
          const saved = await call("save", { role, base: args.base, files });
          source = { id: saved.id, files };
          latestVersion = saved.id;
          if (saved.status === "built") {
            built = saved.id;
            return { version: built, built: true };
          }
          let bundle;
          try {
            bundle = await sandbox("build", { files });
          } catch (e) {
            unsuccessfulBuilds++;
            const error = (
              e.errors
                ?.map(
                  (x) =>
                    (x.location?.file || "") +
                    ":" +
                    (x.location?.line || "") +
                    " " +
                    x.text,
                )
                .join("\n") || e.message
            ).slice(0, 2500);
            await call("build", { role, version: saved.id, error });
            return { version: saved.id, built: false, error };
          }
          await call("build", { role, version: saved.id, ...bundle });
          built = saved.id;
          return {
            version: built,
            built: true,
            evidence: "编译通过；浏览器操作仍需验证",
          };
        },
      );
    if (role === "Alex" || role === "Mike") {
      tool(
        "version_evidence",
        "查看验收证据",
        "读取指定版本的浏览器检查、实际操作和结果。",
        { version: integer },
        async (args) => {
          const evidence = await call("evidence", args);
          await publish("tool", "查看 V" + args.version + " 验收证据 · " + evidence.length + " 项");
          return evidence;
        },
      );
      if (!peerQuestion && purpose !== "summary" && role === (job.team ? "Mike" : "Alex"))
        tool(
          "assess_version",
          "登记验收结论",
          "对照需求和本版证据，登记通过或未通过及理由。首版要求两个视口。",
          { version: integer, approved: Type.Boolean(), reason: str },
          async (args) => {
            const value = await call("assess", { role, ...args });
            reviewedVersion = args.version;
            return value;
          },
        );
      tools.push({
        name: "check_preview",
        label: "检查版本预览",
        description:
          "在独立 Chromium 操作指定版本并查看真实截图，检查结果和图片成为本轮证据。",
        parameters: Type.Object({
          note: publicNote,
          version: integer,
          viewport: Type.String({ enum: ["desktop", "mobile"] }),
          steps: Type.Array(
            Type.Object({
              action: Type.String({
                enum: ["click", "fill", "text", "reload"],
              }),
              target: str,
              value: optional(str),
            }),
            { maxItems: 10 },
          ),
        }),
        execute: async (_id, { version, viewport, steps }) => {
          signal.throwIfAborted();
          if (historyRequired && !consulted) throw Error("先查询项目记录");
          if (inspectionUnavailable)
            throw Error("验收环境重试后仍不可用，本轮请报告验收未完成。");
          const assets = await call("assets", { version });
          let checked;
          try {
            checked = await sandbox("inspect", { assets, viewport, steps });
          } catch {
            try {
              checked = await sandbox("inspect", { assets, viewport, steps });
            } catch {
              inspectionUnavailable = true;
              await publish(
                "error",
                "浏览器环境重试后仍不可用，本轮验收未完成。",
                version,
              );
              throw Error("浏览器验收环境未能启动");
            }
          }
          const { image, ...report } = checked;
          const evidence = await call("check", {
            role,
            version,
            viewport,
            report,
            image,
          });
          return {
            content: [
              {
                type: "text",
                text: JSON.stringify({
                  version,
                  evidence,
                  viewport,
                  ...report,
                }),
              },
              { type: "image", mimeType: "image/jpeg", data: image },
            ],
            details: { version, evidence },
          };
        },
      });
    }
    if (job.team && canImplement && colleagues.length)
      tool("ask_member", "请教成员", "请同事回答一个具体问题，返回其真实意见；你负责综合意见并回答原请求。",
        { to: Type.String({ enum: colleagues }), question: str },
        async ({ to, question }) => {
          if (!colleagues.includes(to)) throw Error("请选择可请教的其他成员");
          const id = await publish("consultation", `向 ${to} 请教 · ${question}`);
          const advice = await turn(to, `${role} 请教你（问题 #${id}）：\n${question}\n请直接回复这位同事。`,
            { from: role, purpose: "consult", historyRequired: true });
          await call("say", { role: to, kind: "advice", text: `回复 ${role}（#${id}） · ${advice.text}` });
          return advice;
        });
    if (job.team && !task && canImplement)
      tool(
        "delegate",
        "派工并接收交付",
        "按需让成员完成有明确完成条件的子任务。工程修改交 Alex。工具返回真实交付。",
        {
          to: Type.String({ enum: colleagues }),
          goal: str,
          acceptance: str,
        },
        async (args) => {
          if (!colleagues.includes(args.to))
            throw Error("无法向此成员派工");
          const goal = args.goal + "\n完成条件：" + args.acceptance;
          const id = await call("delegate", { role, to: args.to, goal });
          return await turn(args.to, goal, { task: id, from: role, historyRequired: true });
        },
      );
    if (task)
      tool(
        "deliver",
        "交付成果",
        "向派工人登记本任务的真实成果、检查和未验证项。",
        { summary: str },
        async ({ summary }) => {
          if (delivered) return { delivered: true };
          await call("delivery", { role, task, text: summary, version: built });
          delivered = summary;
          return { delivered: true };
        },
      );
    const loader = new DefaultResourceLoader({
      cwd: memory.getCwd(),
      agentDir: "/data/pi",
      noExtensions: true,
      noSkills: true,
      noPromptTemplates: true,
      noThemes: true,
      noContextFiles: true,
      systemPromptOverride: () => rolePrompt(role) + (independentTopic
        ? "\n\n本次用户开启了独立话题，其消息已给出理解这项请求的上下文。直接从问题本身开始，只有解决本题确实缺材料时再补查。"
        : ""),
    });
    await loader.reload();
    // 公共进度只含正在调用的工具标签。模型文本及推理片段不作为执行中的回复发送。
    for (const definition of tools) {
      const execute = definition.execute;
      definition.execute = async (id, args, ...rest) => {
        const activity = { role, call_id: id, label: definition.label };
        await call("activity_start", { ...activity, note: args.note });
        let failed = true;
        try {
          const outcome = await execute(id, args, ...rest);
          failed = false;
          return outcome;
        } catch (error) {
          if (definition.name === "web_search" && !signal.aborted) activity.detail = error.message;
          throw error;
        } finally {
          await call("activity_end", { ...activity, failed });
        }
      };
    }
    const roleTools = tools.map((t) => t.name);
    const { session } = await createAgentSession({
      modelRuntime: runtime,
      model,
      cwd: memory.getCwd(),
      sessionManager: memory,
      resourceLoader: loader,
      tools: roleTools,
      customTools: tools,
      thinkingLevel: memory.getLeafId() ? undefined : thinkingLevel,
    });
    // 恢复旧会话时同步启用新配置，由 Pi 在 JSONL 中登记实际的强度切换。
    session.setThinkingLevel(thinkingLevel);
    session.setActiveToolsByName(historyRequired ? ["project_history"] : roleTools);
    const abort = () => {
      void session.abort();
    };
    stopTurn = abort;
    signal.addEventListener("abort", abort, { once: true });
    const notices = [];
    session.subscribe((event) => {
      if (event.type === "compaction_end" && event.result && !event.aborted)
        notices.push(
          publish("tool", "Pi 已压缩角色上下文，原始会话条目仍可回读。").catch(
            () => {},
          ),
        );
    });
    try {
      signal.throwIfAborted();
      const input = task ? `${from} 派给你的正式任务：\n${instruction}` : instruction;
      await session.prompt(historyRequired ? `你正在承接既有工作。先用 project_history 定位相关原文，再完成以下请求。\n\n${input}` : input);
      if (terminalError) throw Error(terminalError);
      if (historyRequired && !consulted && session.state.messages.at(-1)?.stopReason !== "error")
        await session.prompt(
          "请调用 project_history 定位上游依据，找到相关记录后完成刚才的请求，直接给结论。",
        );
      if (
        task &&
        !delivered &&
        session.state.messages.at(-1)?.stopReason !== "error"
      )
        await session.prompt(
          "正式任务尚无交付，请用 deliver 提交已有结果，说明实际验证范围或具体阻碍。",
        );
      const last = session.state.messages
        .filter((m) => m.role === "assistant")
        .at(-1);
      if (last?.stopReason === "error" || last?.stopReason === "aborted")
        throw Error(
          last.errorMessage?.replace(/sk-[\w-]+/g, "[隐藏]").slice(0, 350) ||
            "模型调用中断",
        );
      const text = last?.content
        .filter((b) => b.type === "text")
        .map((b) => b.text)
        .join("")
        .trim();
      if (task && !delivered) {
        if (text) await publish("progress", text);
        throw Error(role + " 尚未登记正式交付，任务待处理");
      }
      if (!task && !text) throw Error(role + " 未返回面向用户的结论");
      if (historyRequired && !consulted) throw Error(role + " 尚未核对交接上下文");
      return { role, text: delivered || text, version: built };
    } finally {
      signal.removeEventListener("abort", abort);
      await Promise.all(notices);
      session.dispose();
    }
  }
  for (const task of job.pending || [])
    await turn(
      task.recipient,
      "继续原派工，先查已保存的版本与证据，补交已有结果。\n" + task.goal,
      { task: task.id, from: task.sender, historyRequired: true },
    );
  const reply = await turn(
    job.recipient,
    job.resuming
      ? "继续被中断的同一轮。先查原派工、交付和当前版本；已经完成的修改应直接核验。用户原话：" +
          job.text
      : job.text,
  );
  if (latestVersion && reviewedVersion !== latestVersion) {
    await call("say", { role: reply.role, kind: "progress", text: reply.text, version: latestVersion });
    const reviewer = job.team ? "Mike" : "Alex";
    const review = await turn(
      reviewer,
      `请查阅 R${job.id} 的交付和 V${latestVersion} 的证据，必要时使用 check_preview 后调用 assess_version 登记验收。此步仅评审。`,
      { purpose: "review", historyRequired: reviewer !== reply.role },
    );
    if (reviewer === reply.role) return { ...review, version: latestVersion };
    await call("say", { role: reviewer, kind: "progress", text: review.text, version: latestVersion });
    const summary = await turn(reply.role,
      `用户原话：${job.text}\n${reviewer} 对 V${latestVersion} 的验收结果：${review.text}\n结合结果，直接回答用户原先的请求。`,
      { purpose: "summary" });
    return { ...summary, version: latestVersion };
  }
  return { ...reply, version: latestVersion };
}
