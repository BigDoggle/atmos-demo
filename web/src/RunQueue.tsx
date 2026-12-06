import { useState } from "react";
import { ArrowDown, ArrowUp, Check, ChevronDown, CornerDownLeft, GripVertical, Pause, Pencil, Play, Trash2, X } from "lucide-react";
import { MentionText } from "./ui";
import type { Execution, QueueAction, QueueInput } from "./useSharedProject";

type Controls = { state:Execution; control:(action:QueueAction,input?:QueueInput)=>Promise<boolean>;
  recover:(action:"resume"|"skip"|"stop")=>Promise<void> };

function Question({question,run,control}:{question:NonNullable<Execution["questions"]>[number];run:number;control:Controls["control"]}) {
  const [open,setOpen] = useState(false);
  const [answer,setAnswer] = useState("");
  const [sending,setSending] = useState(false);
  return <section className="run-question" aria-label={question.role+" 的澄清问题"}>
    <strong>{question.role} 等待你的答复</strong><p>{question.text}</p>
    {open ? <form onSubmit={async e=>{
      e.preventDefault();
      if (!answer.trim() || sending) return;
      setSending(true);
      await control("answer",{run,question:question.id,text:answer.trim()});
      setSending(false);
    }}>
      <input aria-label="对这个问题的答复" value={answer} onChange={e=>setAnswer(e.target.value)} maxLength={2000} autoFocus/>
      <button disabled={sending || !answer.trim()}>发送答复</button>
    </form> : <button onClick={()=>setOpen(true)}>回复此问题</button>}
  </section>;
}

export function RunQueue({state,control,recover}:Controls) {
  const [open,setOpen] = useState(true);
  const [edit,setEdit] = useState<{id:number;original:string;value:string}|null>(null);
  const [drag,setDrag] = useState<number|null>(null);
  const {active,queue,paused} = state;
  const live = active && ["running","ready"].includes(active.status);
  const icon = (label:string, child:React.ReactNode, action:()=>void, disabled=false) =>
    <button type="button" title={label} aria-label={label} onClick={action} disabled={disabled}>{child}</button>;
  function move(id:number,before:number|null) {
    if (id!==before) void control("move",{item:id,before});
  }
  if (!queue.length && (!active || (live && !state.questions?.length))) return null;
  return <div className="run-controls">
    {active && !live && <div className="run-strip"><span>本轮待处理</span>
      <button onClick={()=>recover("resume")}>继续这轮</button><button onClick={()=>recover("skip")}>结束这轮</button>
    </div>}
    {live && state.questions?.map(q=><Question key={q.id} question={q} run={active.id} control={control}/>)}
    {queue.length>0 && <section className="run-queue" aria-label="待发送队列">
      <header><button aria-expanded={open} onClick={()=>setOpen(!open)}>队列 ({queue.length}) <ChevronDown size={13}/></button>
        {paused && <small>已暂停</small>}
        {icon(paused?"恢复队列":"暂停队列",paused?<Play/>:<Pause/>,()=>void control(paused?"play":"pause"))}
      </header>
      <div className="chat-fold" data-open={open} inert={!open} aria-hidden={!open}><div className="fold-clip"><ol>{queue.map((q,i)=><li key={q.id}
        onDragOver={e=>e.preventDefault()} onDrop={e=>{
          e.preventDefault();
          const rect=e.currentTarget.getBoundingClientRect();
          const before=e.clientY < rect.top+rect.height/2 ? q.id : queue[i+1]?.id??null;
          if (drag!==null) move(drag,before);
          setDrag(null);
        }}>
        <span className="queue-grip" draggable onDragStart={e=>{setDrag(q.id);e.dataTransfer.setData("text/plain",String(q.id));}} onDragEnd={()=>setDrag(null)} title="拖动排序"><GripVertical/></span>
        {edit?.id===q.id ? <form onSubmit={async e=>{
          e.preventDefault();
          if (edit.value.trim() && await control("edit",{item:q.id,text:edit.value.trim(),expected:edit.original})) setEdit(null);
        }}>
          <input autoFocus aria-label="编辑待发消息" maxLength={2000} value={edit.value} onChange={e=>setEdit({...edit,value:e.target.value})}/>
          <button aria-label="保存队列编辑" disabled={!edit.value.trim()}><Check/></button>
          {icon("取消编辑",<X/>,()=>setEdit(null))}
        </form> : <>
          <span className="queue-text"><MentionText text={q.text}/></span>
          {!!q.fileCount && <small>{q.fileCount} 个附件</small>}
          {queue.length>1 && <>{icon("上移",<ArrowUp/>,()=>move(q.id,queue[i-1]?.id),i===0)}
            {icon("下移",<ArrowDown/>,()=>move(q.id,queue[i+2]?.id??null),i===queue.length-1)}</>}
          {(live || !active) && icon("立即发送此条",<CornerDownLeft/>,()=>void control("send_item",{item:q.id,run:active?.id,expected:q.text}))}
          {icon("编辑",<Pencil/>,()=>setEdit({id:q.id,value:q.text,original:q.text}))}
          {icon("删除",<Trash2/>,()=>void control("remove",{item:q.id,expected:q.text}))}
        </>}
      </li>)}</ol></div></div>
    </section>}
  </div>;
}
