import { setTimeout as delay } from "node:timers/promises";

// Pi 在 turn_end 时已收齐这一步的工具结果，随后才检查 steering 队列。
// 以用户消息写入角色会话为收讫点，进程中断后仍能按公开消息 ID 补送。
export function attachGuidance(session, memory, role, call) {
  const queued = new Map();
  function textOf(message) {
    if (message?.role !== "user") return "";
    return typeof message.content === "string" ? message.content :
      message.content?.filter(part => part.type === "text").map(part => part.text).join("\n");
  }
  function formatted(msg) {
    const files = msg.attachments?.length ? "\n用户附件：" + JSON.stringify(msg.attachments) : "";
    return `用户在本轮追加的指令（项目消息 #${msg.id}）：\n${msg.text}${files}`;
  }
  async function unread() {
    const fresh = [];
    for (const msg of await call("guidance",{role})) {
      const text = formatted(msg);
      if ([...queued.values()].some(ids=>ids.includes(msg.id))) continue;
      if (memory.getEntries().some(entry => textOf(entry.message)?.includes(text))) {
        await call("guidance_seen",{role,ids:[msg.id]});
      } else fresh.push(msg);
    }
    return fresh;
  }
  const detach = session.agent.subscribe(async event => {
    if (event.type === "message_end" && queued.has(textOf(event.message))) {
      await call("guidance_seen",{role,ids:queued.get(textOf(event.message))});
      queued.delete(textOf(event.message));
    }
    if (event.type !== "turn_end" || ["error","aborted"].includes(event.message.stopReason)) return;
    for (const msg of await unread()) {
      const text = formatted(msg);
      queued.set(text,[msg.id]);
      await session.steer(text);
    }
  });
  return {detach, async prepare(input) {
    const batch = await unread();
    if (batch.length) {
      input += "\n\n"+batch.map(formatted).join("\n\n");
      queued.set(input,batch.map(msg=>msg.id));
    }
    return input;
  }};
}

export async function waitForAnswer(call, role, id, signal) {
  for (;;) {
    signal.throwIfAborted();
    const {answer} = await call("question_status",{role,id});
    if (answer !== null) return answer;
    await delay(800,undefined,{signal});
  }
}
