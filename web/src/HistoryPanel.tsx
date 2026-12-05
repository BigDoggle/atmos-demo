import { useEffect, useRef, useState } from "react";
import { CodeXml, ImageOff, Info, LoaderCircle, Undo2, UserRound, X } from "lucide-react";
import { Avatar, Dialog, IconButton, members } from "./ui";
import type { Snapshot } from "./useVersionEditor";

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
    fetch("/api/versions",{signal:controller.signal}).then(async response=>{
      if (!response.ok) throw Error();
      const rows:VersionRow[] = await response.json();
      if (!controller.signal.aborted) {setRows(rows);setState("ready");}
    }).catch(()=>{if (!controller.signal.aborted) setState("error");});
    return ()=>controller.abort();
  },[enabled,revision,retry]);
  return {rows,state,retry:()=>{setState("loading");setRetry(i=>i+1);}};
}

function Thumbnail({row}:{row:VersionRow}) {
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
      ? <img src={"/api/versions/"+row.id+"/thumbnail"} loading="lazy" alt="" onError={()=>setFailed(true)}/>
      : null : <><ImageOff size={18}/><small>{row.status==="built"?"查看预览":buildLabel[row.status]}</small></>}
  </span>;
}

type DrawerProps = {
  list:ReturnType<typeof useVersionList>; current:number; selected:number; pending:number|null; error:string;
  close:()=>void; inspect:(id:number)=>void; details:(id:number)=>void; restore:(row:VersionRow)=>void;
};

export function HistoryPanel({list,current,selected,pending,error,close,inspect,details,restore}:DrawerProps) {
  const drawer = useRef<HTMLDialogElement>(null);
  useEffect(()=>{
    const node=drawer.current!;
    node.showModal();
    return ()=>node.close();
  },[]);
  return <dialog ref={drawer} className="history-drawer" aria-label="历史记录" onCancel={close}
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
            <button aria-label={"V"+row.id+" 版本详情"} title="版本详情" onClick={()=>details(row.id)}><Info size={14}/></button>
            {row.id!==current && <button aria-label={"恢复 V"+row.id} onClick={()=>restore(row)}><Undo2 size={13}/>恢复</button>}
          </div>
        </article>)}
      </div>
    </section>
  </dialog>;
}

export function VersionDetails({row,close,inspect}:{row:VersionRow;close:()=>void;inspect:(id:number,view:"code"|"preview")=>void}) {
  const [item,setItem] = useState<Snapshot>();
  const [error,setError] = useState(false);
  const [retry,setRetry] = useState(0);
  useEffect(()=>{
    const controller = new AbortController();
    setError(false);
    fetch("/api/versions/"+row.id,{signal:controller.signal}).then(async r=>{
      if (!r.ok) throw Error();
      const data = await r.json();
      if (!controller.signal.aborted) setItem(data);
    }).catch(()=>{if (!controller.signal.aborted) setError(true);});
    return ()=>controller.abort();
  },[row.id,row.status,row.approved,retry]);
  return <Dialog title={"V"+row.id+" 版本详情"} close={close}>
    <section className="version-details"><h3>{row.title}</h3>
      <p>{row.author} · 父版本 {row.parent?"V"+row.parent:"初始源码"} · {buildLabel[row.status]} · {row.approved==null?"未验收":row.approved?"验收通过":"验收退回"}</p>
      <button className="pill" onClick={()=>inspect(row.id,"code")}><CodeXml size={14}/>查看源码</button>
      {error && <button onClick={()=>setRetry(i=>i+1)}>读取详情失败 · 重试</button>}
      {item && <>{item.error && <pre className="source-error">{item.error}</pre>}
        <h4>相对{row.parent?" V"+row.parent:"初始源码"}的差异</h4>
        {Object.entries(item.diff ?? {}).map(([path,diff])=><details key={path}><summary>{path}</summary><pre>{diff}</pre></details>)}
        <h4>验收依据</h4>
        {!item.checks?.length && <p>此版本尚无功能检查证据</p>}
        {item.checks?.map(c=><a key={c.id} href={"/api/checks/"+c.id+"/image"} target="_blank" rel="noreferrer">
          #{c.id} · {c.role} · {c.viewport==="mobile"?"手机":"桌面"} · {c.ok?"通过":"未通过"} ↗</a>)}
        {item.reviews?.map((r,i)=><p key={i}>{r.role} · {r.approved?"通过":"退回"} · {r.reason}</p>)}
      </>}
    </section>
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
