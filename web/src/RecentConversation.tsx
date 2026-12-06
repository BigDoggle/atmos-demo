import { useId, useRef, useState } from "react";
import { Ellipsis, Pencil, Trash2 } from "lucide-react";
import { Dialog } from "./ui";
import type { ProjectEntry } from "./projectPaths";

export function RecentConversation({entry,selected,open,refresh}:{
  entry:ProjectEntry; selected:boolean; open:()=>void; refresh:()=>void;
}) {
  const menu = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const menuId = useId();
  const [action,setAction] = useState<"rename"|"delete"|null>(null);
  const [expanded,setExpanded] = useState(false);
  const [title,setTitle] = useState("");
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  function choose(next:"rename"|"delete") {
    menu.current?.hidePopover();
    setTitle(entry.title);setError("");setAction(next);
  }
  function close() {
    setAction(null);
    requestAnimationFrame(()=>trigger.current?.focus());
  }
  async function save() {
    if (busy || (action==="rename" && !title.trim())) return;
    setBusy(true);setError("");
    try {
      const response=await fetch("/api/projects/"+entry.id,action==="delete" ? {method:"DELETE"} :
        {method:"PATCH",headers:{"Content-Type":"application/json"},body:JSON.stringify({title:title.trim()})});
      if (!response.ok) throw Error();
      if (action==="delete" && selected) {location.replace("/home");return;}
      close();refresh();
    } catch {setError("操作未确认，请重试。");}
    finally {setBusy(false);}
  }
  return <div className={"recent-row"+(selected?" selected":"")}>
    <button title={entry.title} className="recent-open" aria-current={selected?"page":undefined} onClick={open}>{entry.title}</button>
    <button ref={trigger} type="button" popoverTarget={menuId} className="recent-more" aria-label={entry.title+"的更多操作"} aria-expanded={expanded}
      onClick={()=>{
        const node=menu.current!, rect=trigger.current!.getBoundingClientRect();
        node.style.left=Math.max(6,rect.right-150)+"px";
        node.style.top=(rect.bottom+100 < window.innerHeight ? rect.bottom+3 : rect.top-90)+"px";
      }}><Ellipsis size={17}/></button>
    <div ref={menu} id={menuId} popover="auto" className="recent-menu" onToggle={e=>setExpanded(e.currentTarget.matches(":popover-open"))}>
      <button onClick={()=>choose("rename")}><Pencil size={15}/>重命名</button>
      <button className="destructive" onClick={()=>choose("delete")}><Trash2 size={15}/>删除</button>
    </div>
    {action && <Dialog title={action==="rename"?"重命名对话":"删除对话"} close={()=>{if (!busy) close();}}>
      <form className="clone-form" onSubmit={e=>{e.preventDefault();void save();}}>
        {action==="rename" ? <label>对话名称<input autoFocus onFocus={e=>e.target.select()} maxLength={80} required value={title}
          onChange={e=>setTitle(e.target.value)}/></label> :
          <p>删除「{entry.title}」后，所有设备将无法打开这段对话，已发布的试玩链接也会停用。</p>}
        {error && <p role="alert">{error}</p>}
        <footer><button type="button" className="pill" disabled={busy} onClick={close}>取消</button>
          <button className={"pill "+(action==="delete"?"danger":"primary")} disabled={busy || (action==="rename" && !title.trim())}>
            {action==="rename"?"保存":"确认删除"}</button></footer>
      </form>
    </Dialog>}
  </div>;
}
