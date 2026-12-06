import { projectFetch } from "./projectPaths";
import { useEffect, useState, type FormEvent } from "react";
import { Copy, ExternalLink } from "lucide-react";
import type { VersionRow } from "./HistoryPanel";

type Trial = {prefix:string; version:number; url:string; enabled:boolean; revision:number};
type Trials = {suffix:string; links:Trial[]};
type Props = {rows:VersionRow[]; selected:number; revision:number; listState:string; retryVersions:()=>void};

export function PublishPanel({rows, selected, revision, listState, retryVersions}:Props) {
  const [version,setVersion] = useState(selected);
  const [prefix,setPrefix] = useState("");
  const [data,setData] = useState<Trials>();
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");
  const [busy,setBusy] = useState(false);
  const [refresh,setRefresh] = useState(0);
  const built = rows.filter(row=>row.status==="built");
  const chosen = built.some(row=>row.id===version) ? version : 0;

  function receive(next:Trials) {
    // SSE 刷新与按钮请求可能交错返回。保留修订号总和较新的快照。
    const stamp = (value:Trials)=>value.links.reduce((total,link)=>total+link.revision,0);
    setData(old=>old && stamp(old)>stamp(next) ? old : next);
  }
  useEffect(()=>{
    const controller=new AbortController();
    projectFetch("/api/shares",{signal:controller.signal,cache:"no-store"}).then(async response=>{
      if (!response.ok) throw Error();
      receive(await response.json());
    }).catch(()=>{if (!controller.signal.aborted) setError("试玩链接读取失败，请重试");});
    return ()=>controller.abort();
  },[revision,refresh]);

  async function save(link?:Trial) {
    setBusy(true); setError(""); setNotice("");
    try {
      const response=await projectFetch(link ? "/api/shares/"+link.prefix : "/api/shares",{
        method:link ? "PATCH" : "POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify(link ? {enabled:!link.enabled,revision:link.revision} : {prefix,version:chosen}),
      });
      const result=await response.json();
      if (!response.ok) throw Error(typeof result.detail==="string" ? result.detail : "请检查子域名前缀和作品版本");
      receive(result);
      if (link) setNotice(link.enabled ? "已停用，再次打开会显示停用提示。" : "已重新开启原版本。");
      else {
        const saved=(result as Trials).links.find(item=>item.prefix===prefix.trim().toLowerCase());
        setNotice(saved?.enabled ? "试玩链接已开启。" : "此链接已停用，可在下方重新开启。");
        setPrefix("");
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "操作未确认，请刷新链接状态");
      setRefresh(i=>i+1);
    } finally {setBusy(false);}
  }
  function create(event:FormEvent) {
    event.preventDefault();
    if (chosen && prefix.trim() && !busy) void save();
  }
  async function copy(url:string) {
    try {await navigator.clipboard.writeText(url); setNotice("已复制试玩链接。");}
    catch {setNotice("请长按或右键链接，选择复制链接地址。");}
  }

  return <section className="trial-panel">
    <p>试玩链接固定到所选版本。后续修改或恢复版本，访客仍会打开这份作品。</p>
    <form onSubmit={create}>
      <label htmlFor="trial-version">作品版本</label>
      <select id="trial-version" value={chosen} onChange={e=>setVersion(Number(e.target.value))}>
        <option value={0} disabled>{built.length ? "选择可运行版本" : listState==="loading" ? "正在读取版本…" : "暂无可运行版本"}</option>
        {built.map(row=><option key={row.id} value={row.id}>V{row.id} · {row.title}</option>)}
      </select>
      {listState==="error" && <button type="button" onClick={retryVersions}>重新读取版本</button>}
      <label htmlFor="trial-prefix">子域名前缀</label>
      <div className="trial-address"><input id="trial-prefix" value={prefix} onChange={e=>setPrefix(e.target.value)}
        placeholder="diary" required maxLength={63} autoCapitalize="none" spellCheck={false} autoComplete="off"/>
        {data && <span>.{data.suffix}</span>}</div>
      <button className="pill primary" disabled={busy || !chosen || !prefix.trim() || !data}>开启试玩</button>
    </form>
    {error && <p role="alert">{error} <button onClick={()=>{setError("");setRefresh(i=>i+1);}}>刷新</button></p>}
    <div role="status" className="trial-notice">{notice}</div>
    {data && data.links.length>0 && <ul aria-label="已发布的试玩链接">{data.links.map(link=>
      <li key={link.prefix} data-trial={link.prefix}>
        <div><strong>V{link.version}</strong><small>{link.enabled ? "已开启" : "已停用"}</small></div>
        {link.enabled ? <a href={link.url} target="_blank" rel="noreferrer">{new URL(link.url).host}<ExternalLink size={13}/></a>
          : <span className="trial-disabled">{new URL(link.url).host}</span>}
        <div className="trial-actions">{link.enabled && <button onClick={()=>copy(link.url)}><Copy size={13}/>复制链接</button>}
          <button disabled={busy} onClick={()=>save(link)}>{link.enabled ? "停用" : "重新开启"}</button></div>
      </li>)}</ul>}
  </section>;
}
