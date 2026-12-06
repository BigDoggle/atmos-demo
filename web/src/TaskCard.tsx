import { projectFetch, currentRoot } from "./projectPaths";
import { useEffect, useState } from "react";
import { Dialog } from "./ui";
import type { TaskSummary } from "./useSharedProject";

export const taskStatus: Record<string,string> = {
  assigned:"已派工", working:"处理中", delivered:"已交付", accepted:"验收通过", returned:"已退回", blocked:"受阻", pending:"待处理",
};
type Event = {id:number; kind:string; actor:string; body:string; version:number | null; targets:string[]};
type Evidence = {id:number; role:string; viewport:string; ok:number; report:{
  steps?:{action:string;target:string}[]; results?:{action:string;target:string;ok:boolean}[]; failure?:string; errors?:string[]
}};
type Version = {id:number;status:string;error?:string;checks:Evidence[];reviews:{
  id:number;role:string;approved:number;reason:string;checks:number[]
}[]};
type Card = TaskSummary & {request:string; result?:string; upstream:number[]; downstream:number[]; versions:Version[]; events:Event[]};
const labels:Record<string,string> = {assigned:"派工", delivery_reminder:"提醒交付", task_start:"开始处理", version:"保存源码", check:"检查版本",
  delivery:"交付", accepted:"验收通过", returned:"退回", rework:"开始返工", correction:"更正原交付",
  upstream_correction:"收到上游更正", notification:"成员通知", referenced:"交付被引用", blocked:"受阻", pending:"待处理"};
const actions:Record<string,string> = {click:"点击",fill:"填写",text:"核对文字",reload:"刷新"};

function CheckEvidence({check:c}:{check:Evidence}) {
  const results=c.report.results || [];
  const unfinished=c.ok ? undefined : c.report.steps?.[results.length];
  return <details id={"evidence-"+c.id}><summary>证据 #{c.id} · {c.viewport==="mobile"?"手机":"桌面"} · {c.ok?"通过":"未通过"}</summary>
    <p>{c.role} · {results.map(s=>(actions[s.action]||s.action)+" "+s.target).join(" → ") || "页面检查"}</p>
    {unfinished && <p>未完成的操作 · {actions[unfinished.action] || unfinished.action} {unfinished.target}</p>}
    {c.report.failure && <p>{c.report.failure}</p>}{c.report.errors?.length ? <p>{c.report.errors.join("\n")}</p>:null}
    <a href={currentRoot+"/api/checks/"+c.id+"/image"} target="_blank" rel="noreferrer">打开截图 ↗</a></details>;
}

export function TaskCard({id,revision,preview,select,close}:{
  id:number;revision?:number;preview:string;select:(id:number)=>void;close:()=>void
}) {
  const [card,setCard] = useState<Card>();
  const [error,setError] = useState(false);
  const [retry,setRetry] = useState(0);
  const [goal,acceptance]=card?.goal.split("\n完成条件：") || [];
  useEffect(() => {
    const abort = new AbortController();
    setError(false);
    projectFetch("/api/tasks/"+id,{signal:abort.signal}).then(async response => {
      if (!response.ok) throw Error();
      const next = await response.json();
      if (!abort.signal.aborted) setCard(next);
    }).catch(()=>{if (!abort.signal.aborted) setError(true);});
    return ()=>abort.abort();
  },[id,revision,retry]);
  return <Dialog title={"任务 #"+id} close={close}>
    {error && <button onClick={()=>setRetry(v=>v+1)}>未能读取任务，重试</button>}
    {!card && !error && <p role="status">正在读取任务…</p>}
    {card && <div className="task-sheet">
      <div className="task-meta">{card.sender} → {card.recipient}<b>{taskStatus[card.status] || card.status}</b></div>
      <details><summary>本轮用户要求</summary><p>{card.request}</p></details>
      <section><h3>任务要求</h3><p>{goal}</p>
        {acceptance && <><h3>完成条件</h3><p>{acceptance}</p></>}</section>
      {([["上游交付",card.upstream],["引用本交付",card.downstream]] as const).map(([name,ids])=>ids.length>0 &&
        <div className="task-links" key={name}>{name} {ids.map(n=><button key={n} onClick={()=>select(n)}>任务 #{n}</button>)}</div>)}
      <section><h3>处理记录</h3><ol className="task-history">{card.events.filter(e=>!["assigned","check"].includes(e.kind)).map(e=>
        <li key={e.id} data-kind={e.kind}><strong>{labels[e.kind] || e.kind}</strong> <small>{e.actor}{e.version ? " · V"+e.version : ""}</small>
          {e.body && <p>{e.body}</p>}{e.targets.length>0 && <small>{e.kind==="blocked"?"等待":"通知"} {e.targets.join("、")}</small>}</li>)}</ol>
      {card.events.every(e=>e.kind==="assigned") && <p>等待成员接手</p>}</section>
      {card.versions.map(v=><section className="task-version" key={v.id}><h3>版本 V{v.id}
        {v.status==="built" && /^https?:\/\//.test(preview) && <a href={new URL("/v/"+v.id+"/index.html",preview).href} target="_blank" rel="noreferrer">打开此版预览 ↗</a>}</h3>
        {v.error && <p>{v.error}</p>}
        {v.checks.map(c=><CheckEvidence key={c.id} check={c}/>)}
        {v.reviews.map(r=><div className="task-verdict" key={r.id}><strong>{r.role} · {r.approved?"验收通过":"退回原因"}</strong><p>{r.reason}</p>
          {r.checks.map(n=><button key={n} onClick={e=>{
            const item=e.currentTarget.closest("dialog")?.querySelector<HTMLDetailsElement>("#evidence-"+n);
            if(item){item.open=true;item.scrollIntoView({block:"nearest"});item.querySelector("summary")?.focus();}
          }}>查看依据 #{n}</button>)}</div>)}</section>)}
    </div>}
  </Dialog>;
}
