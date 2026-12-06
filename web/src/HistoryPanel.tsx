import { projectFetch, currentRoot } from "./projectPaths";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ChevronDown, Shuffle, ImageOff, LoaderCircle, Undo2, UserRound, X } from "lucide-react";
import { Avatar, Dialog, IconButton, members } from "./ui";

export type VersionRow = {id:number; parent:number; author:string; status:string; approved:number|null; title:string; createdAt:string|null};
const buildLabel:Record<string,string> = {saved:"等待构建",built:"构建成功",error:"构建失败"};

function when(value:string|null, full=false) {
  if (!value) return "时间未记录";
  return new Date(value).toLocaleString("zh-CN",{year:full?"numeric":undefined,month:"long",day:"numeric",
    hour:"numeric",minute:"2-digit",second:full?"2-digit":undefined});
}

export function useVersionList(revision:number, enabled:boolean) {
  const [rows,setRows] = useState<VersionRow[]>([]);
  const [state,setState] = useState<"loading"|"ready"|"error">("loading");
  const [retry,setRetry] = useState(0);
  useEffect(()=>{
    if (!enabled) return;
    const controller = new AbortController();
    projectFetch("/api/versions",{signal:controller.signal}).then(async response=>{
      if (!response.ok) throw Error();
      const rows:VersionRow[] = await response.json();
      if (!controller.signal.aborted) {setRows(rows);setState("ready");}
    }).catch(()=>{if (!controller.signal.aborted) setState("error");});
    return ()=>controller.abort();
  },[enabled,revision,retry]);
  return {rows,state,retry:()=>{setState("loading");setRetry(i=>i+1);}};
}

export function Thumbnail({row}:{row:VersionRow}) {
  const [failed,setFailed] = useState(false);
  const [visible,setVisible] = useState(false);
  const holder = useRef<HTMLSpanElement>(null);
  useEffect(()=>{
    if (!holder.current || row.status!=="built") return;
    const observer = new IntersectionObserver(entries=>{
      if (entries.some(e=>e.isIntersecting)) {setVisible(true);observer.disconnect();}
    },{root:holder.current.closest(".history-cards")});
    observer.observe(holder.current);
    return ()=>observer.disconnect();
  },[row.status]);
  return <span className="history-thumbnail" ref={holder}>
    {row.status==="built" && !failed ? visible
      ? <img src={currentRoot+"/api/versions/"+row.id+"/thumbnail"} loading="lazy" alt="" onError={()=>setFailed(true)}/>
      : null : <><ImageOff size={18}/><small>{row.status==="built"?"查看预览":buildLabel[row.status]}</small></>}
  </span>;
}

type DrawerProps = {
  open:boolean;
  list:ReturnType<typeof useVersionList>; current:number; selected:number; pending:number|null; error:string;
  close:()=>void; inspect:(id:number)=>void; projectTitle:string; cloneProject:(version:number,name:string,operation:string)=>Promise<void>; restore:(row:VersionRow)=>void;
};

export function HistoryPanel({open,list,current,selected,pending,error,close,inspect,projectTitle,cloneProject,restore}:DrawerProps) {
  const [clone,setClone] = useState<VersionRow|null>(null);
  const drawer = useRef<HTMLDialogElement>(null);
  useLayoutEffect(()=>{
    const node=drawer.current!;
    if (open && !node.open) node.showModal();
    if (!open && node.open) node.close();
  },[open]);
  return <><dialog ref={drawer} className="history-drawer" aria-label="历史记录" onCancel={e=>{e.preventDefault();close();}}
    onClick={e=>{if (e.target===drawer.current) close();}}>
    <section className="history-sheet">
      <header><h2>历史记录</h2><IconButton icon={X} label="关闭历史记录" onClick={close}/></header>
      <div className="history-tab"><span>版本</span></div>
      {error && <p className="history-feedback" role="alert">{error}</p>}
      {list.state==="error" && <button onClick={list.retry}>版本列表读取失败 · 重试</button>}
      <div className="history-cards">
        {!list.rows.length && list.state!=="error" && <p className="hint">{list.state==="loading"?"正在读取版本":"还没有代码版本"}</p>}
        {list.rows.map(row=><article className="history-card" key={row.id} data-selected={selected===row.id} data-version={row.id}>
          <button className="history-select" aria-label={"查看版本 V"+row.id+" · "+row.title} aria-pressed={selected===row.id}
            onClick={()=>inspect(row.id)}>
            <Thumbnail row={row}/>
            <span className="history-copy"><strong title={row.title}>{row.title}</strong>
              <small className="history-author">创建者 {row.author==="Alex" ? <Avatar index={members.findIndex(m=>m[0]==="Alex")}/>
                : <UserRound size={14}/>} {row.author==="手动修改"?"共享用户":row.author}</small>
              <time dateTime={row.createdAt ?? undefined}>{when(row.createdAt)}</time>
              <span className="history-tags"><span>v{row.id}</span>{row.status!=="built" && <small>{buildLabel[row.status]}</small>}
                {pending===row.id && <LoaderCircle size={13} className="history-spin"/>}</span>
            </span>
          </button>
          <div className="history-card-actions">
            <button aria-label={"克隆 V"+row.id} title="从此版本克隆新项目" onClick={()=>setClone(row)}><Shuffle size={14}/></button>
            {row.id!==current && <button aria-label={"恢复 V"+row.id} onClick={()=>restore(row)}><Undo2 size={13}/>恢复</button>}
          </div>
        </article>)}
      </div>
    </section>
  </dialog>
    {clone && <CloneVersion row={clone} projectTitle={projectTitle} close={()=>setClone(null)} cloneProject={cloneProject}/>}</>;
}

function CloneVersion({row,projectTitle,close,cloneProject}:{
  row:VersionRow;projectTitle:string;close:()=>void;cloneProject:DrawerProps["cloneProject"];
}) {
  const [name,setName]=useState(("V"+row.id+" - "+projectTitle).slice(0,80));
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const attempt=useRef<{name:string;id:string}|null>(null);
  async function submit(event:React.FormEvent) {
    event.preventDefault();
    const title=name.trim();
    if (!title || busy) return;
    if (attempt.current?.name!==title) attempt.current={name:title,id:crypto.randomUUID()};
    setBusy(true);setError("");
    try {
      await cloneProject(row.id,title,attempt.current.id);
    } catch (reason) {
      setError(reason instanceof Error && reason.name==="Error"?reason.message:"未确认克隆结果，请重试");
      setBusy(false);
    }
  }
  return <Dialog title="从当前版本重新制作" close={()=>{if (!busy) close();}}>
    <form className="clone-form" onSubmit={submit}>
      <p>获取 V{row.id} 的作品，并在新项目中继续编辑。</p>
      <label>项目名称<input value={name} onChange={e=>setName(e.target.value)} maxLength={80} required disabled={busy}/></label>
      <label>目标工作区<span className="fixed-workspace"><select disabled defaultValue="shared"><option value="shared">共享工作区</option></select><ChevronDown aria-hidden="true" size={14}/></span></label>
      {error && <p role="alert">{error}</p>}
      <footer><button type="button" className="pill" onClick={close} disabled={busy}>取消</button>
        <button className="pill primary" disabled={!name.trim() || busy}><Shuffle size={14}/>{busy?"正在克隆…":"克隆"}</button></footer>
    </form>
  </Dialog>;
}

export function ConfirmRestore({row,close,restore}:{row:VersionRow;close:()=>void;restore:(id:number)=>Promise<string>}) {
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  return <Dialog title="要恢复到此版本吗？" close={()=>{if (!busy) close();}}>
    <p>项目将恢复到 V{row.id}「{row.title}」{row.createdAt && <>（{when(row.createdAt,true)}）</>}。之后的改动会保留在历史记录中，随时可以再次恢复。</p>
    {error && <p role="alert">{error}</p>}
    <div className="restore-actions"><button className="pill" disabled={busy} onClick={close}>取消</button>
      <button className="pill confirm-restore" disabled={busy} onClick={async()=>{
        setBusy(true);
        try { const problem=await restore(row.id); if (problem) setError(problem); else close(); }
        finally {setBusy(false);}
      }}>{busy?"正在恢复":"恢复"}</button></div>
  </Dialog>;
}
