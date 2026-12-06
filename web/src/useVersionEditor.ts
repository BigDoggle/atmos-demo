import { projectFetch, currentRoot } from "./projectPaths";
import { useCallback, useEffect, useRef, useState } from "react";

export type Head = {version:number; epoch:number; previewVersion:number; reviewVersion:number; historyRevision:number};
export type Snapshot = {id:number; parent:number; files:Record<string,string>; status:string; error:string|null;
  diff?:Record<string,string>; checks?:{id:number;role:string;viewport:string;ok:number}[];
  reviews?:{role:string;approved:number;reason:string}[]};
export type Conflict = {current:number; epoch:number; message:string; restored?:boolean;
  conflicts:{path:string; parts:{current:string|null;mine:string|null}[]}[]};
type Edit = {base:number; epoch:number; changes:Record<string,string>; operation_id:string;
  choice?:"current"|"mine"; expected?:[number,number]; continued_from?:string};
type Journal = {draft?:Edit; flight?:Edit};
const key = "atmos:source-autosave" + currentRoot;

function loadJournal(): Journal {
  try { return JSON.parse(sessionStorage.getItem(key) || "{}"); } catch { return {}; }
}

export function useVersionEditor(version:number, epoch:number, revision:number, enabled:boolean, updateHead:(head:Head)=>void) {
  const [journal, setJournal] = useState<Journal>(loadJournal);
  const live = useRef(journal);
  const active = useRef<Promise<boolean>|null>(null);
  const [conflict,setConflict] = useState<Conflict>();
  const [failure,setFailure] = useState("");
  const [snapshot,setSnapshot] = useState<Snapshot>();
  const [loadError,setLoadError] = useState("");
  const [reload,setReload] = useState(0);
  const target = journal.draft?.base ?? version;
  const targetEpoch = journal.draft?.epoch ?? epoch;

  function record(next:Journal) {
    live.current=next;
    try {
      if (next.draft || next.flight) sessionStorage.setItem(key,JSON.stringify(next));
      else sessionStorage.removeItem(key);
    } catch { /* 存储不可用时仍保留当前页面的草稿。 */ }
    setJournal(next);
  }
  useEffect(() => {
    if (!enabled && !live.current.draft) return;
    const controller = new AbortController();
    setLoadError("");
    projectFetch("/api/versions/"+target+"?details=false",{signal:controller.signal}).then(async r=>{
      if (!r.ok) throw Error();
      const s:Snapshot = await r.json();
      if (!controller.signal.aborted) setSnapshot(s);
    }).catch(()=>{ if (!controller.signal.aborted) setLoadError("源码读取失败"); });
    return ()=>controller.abort();
  },[enabled,target,targetEpoch,revision,reload]);

  const flush = useCallback(():Promise<boolean> => {
    if (active.current) return active.current;
    if (!live.current.draft && !live.current.flight) return Promise.resolve(true);
    const save = async () => {
      while (live.current.draft || live.current.flight) {
        const sent = (live.current.flight ?? live.current.draft)!;
        record({...live.current,flight:sent});
        try {
          const response = await projectFetch("/api/versions",{method:"POST",headers:{"Content-Type":"application/json"},
            body:JSON.stringify(sent),signal:AbortSignal.timeout(20000)});
          const result = await response.json();
          if (!response.ok) {
            if (response.status === 409 && typeof result.detail === "object" && result.detail.conflicts) {
              setConflict(result.detail); setFailure("");
              record({draft:live.current.draft}); return false;
            }
            if (response.status < 500) record({draft:live.current.draft});
            throw Error(typeof result.detail === "string" ? result.detail : "未确认保存，可重试");
          }
          setSnapshot(result.snapshot);
          updateHead(result.head);
          setConflict(undefined); setFailure("");
          const extra = Object.fromEntries(Object.entries(live.current.draft?.changes ?? {})
            .filter(([path,value]) => value !== sent.changes[path]));
          record(Object.keys(extra).length ? {draft:{base:result.id,epoch:result.epoch,changes:extra,
            operation_id:crypto.randomUUID(),continued_from:sent.operation_id}} : {});
        } catch (e) {
          setFailure(e instanceof Error ? e.message : "保存失败"); return false;
        }
      }
      return true;
    };
    active.current=save().finally(()=>{active.current=null;});
    return active.current;
  },[updateHead]);
  useEffect(()=>{
    if ((!journal.draft && !journal.flight) || conflict || failure || active.current) return;
    const timer=window.setTimeout(()=>void flush(),650);
    return ()=>clearTimeout(timer);
  },[journal,conflict,failure,flush]);
  function change(path:string,value:string) {
    if (!snapshot) return;
    const prior=live.current.draft;
    record({...live.current,draft:{base:snapshot.id,epoch:targetEpoch,...prior,
      changes:{...prior?.changes,[path]:value},operation_id:crypto.randomUUID()}});
    setFailure("");
  }
  async function resolve(choice:"current"|"mine") {
    if (!conflict || !live.current.draft) return;
    if (choice==="current" && conflict.restored) {record({});setConflict(undefined);return;}
    record({draft:{...live.current.draft,choice,expected:[conflict.current,conflict.epoch],operation_id:crypto.randomUUID()}});
    await flush();
  }
  return {snapshot:snapshot?.id===target?snapshot:undefined,changes:journal.draft?.changes ?? {},
    dirty:!!journal.draft,saving:!!journal.flight,conflict,failure,loadError,retryLoad:()=>setReload(i=>i+1),
    change,resolve,flush};
}

export type VersionEditor = ReturnType<typeof useVersionEditor>;
