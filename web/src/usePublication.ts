import { useEffect, useRef, useState } from "react";
import { projectFetch } from "./projectPaths";

export type Domain = {
  prefix:string; version:number; url:string; enabled:boolean; revision:number; redirects:string[];
};
type Publication = {suffix:string; online:boolean; revision:number; links:Domain[]};

export function usePublication(enabled:boolean, revision:number) {
  const [data,setData] = useState<Publication>();
  const [error,setError] = useState("");
  const [busy,setBusy] = useState(false);
  const pending = useRef(false);
  const [reload,setReload] = useState(0);
  function receive(next:Publication) {
    // 设备同步和表单提交可以同时返回，旧快照不能覆盖刚保存的域名。
    setData(old=>old && old.revision>next.revision ? old : next);
  }
  useEffect(()=>{
    if (!enabled) return;
    const controller=new AbortController();
    projectFetch("/api/shares",{signal:controller.signal,cache:"no-store"}).then(async response=>{
      if (!response.ok) throw Error();
      const snapshot=await response.json();
      if (!controller.signal.aborted) receive(snapshot);
    }).catch(()=>{if (!controller.signal.aborted) setError("未能读取发布设置");});
    return ()=>controller.abort();
  },[enabled,revision,reload]);
  async function save(path:string, method:"POST"|"PATCH", body:object) {
    if (pending.current) return false;
    pending.current=true; setBusy(true); setError("");
    try {
      const response=await projectFetch(path,{method,headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
      const result=await response.json();
      if (!response.ok) throw Error(typeof result.detail==="string" ? result.detail : "请检查域名前缀和版本");
      receive(result);
      return true;
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "未能保存发布设置");
      setReload(n=>n+1);
      return false;
    } finally {pending.current=false;setBusy(false);}
  }
  return {data,busy,error,save,retry:()=>{setError("");setReload(n=>n+1);}};
}

export type PublicationStore = ReturnType<typeof usePublication>;
