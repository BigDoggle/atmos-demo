// 在独立本地 Compose 中暂停模型领取任务后运行。测试控制角色工具调用，源码、构建、截图与 SQLite 均走实际服务。
import assert from "node:assert/strict";
import { sandbox } from "./sandbox.mjs";

const api = "http://api:8000";
const origin = process.env.TASK_CARD_TEST_ORIGIN;
if (!origin || new URL(origin).hostname !== "localhost") throw Error("需要独立本地工作台");
async function request(path, data) {
  const res = await fetch(api+path, data ? {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)} : {});
  if (!res.ok) throw Error(res.status+" "+await res.text());
  return res.json();
}
const state = await request("/api/project");
assert.equal(state.preview, new URL(origin).origin.replace(/:\d+$/, ":"+(Number(new URL(origin).port)+1)));
assert.ok(!state.execution.active && !state.execution.queue.length);
const start = await request("/api/messages",{operation_id:crypto.randomUUID(),text:"任务卡联调样例 · 上游更正、受阻、退回与再次交付",team:true});
const run = await request("/internal/claim",{});
assert.equal(run.message_id,start.id);
const act = (op,role,data={})=>request("/internal/runs/"+run.id+"/"+op,{...data,role,lease:run.lease});
const assign = (to,goal,upstream=[])=>act("delegate","Mike",{to,goal,upstream});
const row = (id)=>request("/api/tasks/"+id);
const upstream = await assign("Bob","确认按钮及其完成条件");
await act("task_start","Bob",{task:upstream});
await act("delivery","Bob",{task:upstream,text:"按钮文字为「添加」，点击后显示已添加"});
const task = await assign("Alex","按上游要求实现按钮，并验证点击后的提示",[upstream]);
await act("task_start","Alex",{task});
await act("blocked","Alex",{task,text:"按钮的最终文字尚未确认，等待架构师更正",waiting_for:"Bob"});
assert.equal((await row(task)).status,"blocked");
const change = await act("correction","Bob",{task:upstream,text:"更正：按钮应叫「确认添加」，依据是用户最终选择的按钮文案。"});
assert.deepEqual(change.targets,["Alex","Mike"]);
assert.ok((await act("task_inbox","Alex")).some(e=>e.id===change.event));
await act("task_seen","Alex",{events:[change.event]});
assert.ok(!(await act("task_inbox","Alex")).some(e=>e.id===change.event));
await act("task_start","Alex",{task});
async function build(label) {
  const base = (await act("source","Alex")).id;
  const files = {"src/App.tsx":`import {useState} from 'react';
export default function App(){const [done,setDone]=useState(false);return <main><button onClick={()=>setDone(true)}>${label}</button>{done && <p>已添加</p>}</main>}`};
  const saved = await act("save","Alex",{task,base,files});
  const bundle = await sandbox("build",{files});
  await act("build","Alex",{version:saved.id,...bundle});
  return saved.id;
}
async function check(version,viewport) {
  const assets = await act("assets","Alex",{version});
  const {image,...report} = await sandbox("inspect",{assets,viewport,steps:[
    {action:"click",target:"确认添加"},{action:"text",target:"已添加"}]});
  const id = await act("check","Alex",{version,viewport,report,image});
  return {id,ok:report.ok};
}
const oldVersion = await build("添加");
const failed = await check(oldVersion,"mobile");
assert.equal(failed.ok,false);
await act("delivery","Alex",{task,version:oldVersion,text:"已交付按钮页面。手机检查未能点击约定文案。"});
const reject = await act("assess","Mike",{version:oldVersion,approved:false,reason:"手机上找不到「确认添加」，与更正后的文案不符。"});
assert.equal((await row(task)).status,"returned");
await act("rework","Mike",{task,review:reject.review});
await act("task_start","Alex",{task});
const newVersion = await build("确认添加");
const desktop = await check(newVersion,"desktop"), phone = await check(newVersion,"mobile");
assert.ok(desktop.ok && phone.ok);
await act("delivery","Alex",{task,version:newVersion,text:"已修正文案，桌面与手机均能点击并看到已添加。"});
await act("assess","Mike",{version:newVersion,approved:true,reason:"两种视口均可通过更正后的按钮完成操作。"});
await act("finish","Mike",{text:"任务卡联调样例已完成。退回原因和两次交付的截图都保存在同一张任务卡。",version:newVersion});
const card = await row(task);
assert.equal(card.status,"accepted");
assert.deepEqual(card.upstream,[upstream]);
assert.deepEqual((await row(upstream)).downstream,[task]);
assert.deepEqual(card.versions[0].reviews[0].checks,[failed.id]);
assert.deepEqual(card.versions[1].reviews[0].checks,[desktop.id,phone.id]);
assert.ok(["blocked","upstream_correction","returned","rework","accepted"].every(kind=>card.events.some(e=>e.kind===kind)));
console.log("PASS",JSON.stringify({task,upstream,oldVersion,newVersion,failed,desktop,phone}));
