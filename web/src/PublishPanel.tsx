import { useId, useState, type FormEvent } from "react";
import { Copy, Globe2, Pencil, Plus } from "lucide-react";
import { WorkbenchSelect } from "./WorkbenchSelect";
import { Thumbnail, type VersionRow } from "./HistoryPanel";
import { IconButton } from "./ui";
import type { Domain, PublicationStore } from "./usePublication";

type Versions = {rows:VersionRow[]; selected:number; listState:string; retryVersions:()=>void};
type Props = Versions & {store:PublicationStore};

function Badge({online}:{online:boolean}) {
  return <span className="release-badge" data-online={online}>{online?"在线":"离线"}</span>;
}

function Feedback({store}:{store:PublicationStore}) {
  return store.error ? <p className="release-error" role="alert">{store.error} <button onClick={store.retry}>重新读取</button></p> : null;
}

function DomainRow({link,online,edit}:{link:Domain;online:boolean;edit:()=>void}) {
  const [message,setMessage]=useState("");
  const host=new URL(link.url).host;
  async function copy() {
    try {await navigator.clipboard.writeText(link.url);setMessage("已复制");}
    catch {setMessage("请选中地址并复制");}
  }
  return <div className="release-domain" data-trial={link.prefix}>
    <Globe2 size={16}/>
    {online && link.enabled ? <a href={link.url} target="_blank" rel="noreferrer">{host}</a> : <strong>{host}</strong>}
    <Badge online={online && link.enabled}/>
    <span className="release-tools"><IconButton icon={Copy} label="复制链接" onClick={copy}/>
      <IconButton icon={Pencil} label="编辑域名" onClick={edit}/></span>
    {message && <small role="status">{message}</small>}
  </div>;
}

export function Overview({store,rows,close,publish,manage,inspect}:{
  store:PublicationStore;rows:VersionRow[];close:()=>void;publish:()=>void;
  manage:(domain:Domain)=>void;inspect:(version:number)=>void;
}) {
  const {data}=store;
  const links=data?.links ?? [];
  const versionIds=[...new Set(links.filter(link=>link.enabled).map(link=>link.version))];
  return <section className="release-overview">
    <header><h2>线上应用和域名</h2><button className="release-secondary" onClick={close}>关闭</button></header>
    <Feedback store={store}/>
    <div className="release-section"><div><h3>应用状态</h3><p>选择应用上线状态</p></div><div className="release-status">
      {links.length && data ? <WorkbenchSelect label="应用状态" value={data.online?"on":"off"}
        badge={<Badge online={data.online}/>} disabled={store.busy} options={[{value:"on",label:"在线"},{value:"off",label:"离线"}]}
        onChange={value=>void store.save("/api/publication/status","PATCH",{online:value==="on",revision:data.revision})}/>
        : <span>{data?"未发布":"读取中…"}</span>}
    </div></div>
    <div className="release-section"><div><h3>线上应用版本</h3><p>{data && !data.online?"重新上线后展示的版本":"当前用户可见的版本"}</p></div>
      <div className="release-stack">{versionIds.length ? versionIds.map(id=>{
        const row=rows.find(item=>item.id===id);
        return <button className="release-version" key={id} onClick={()=>inspect(id)}>
          {row && <Thumbnail row={row}/>}<span><strong>{row?.title || "版本 "+id}</strong>
          {row?.createdAt && <time dateTime={row.createdAt}>{new Date(row.createdAt).toLocaleString("zh-CN",{month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"})}</time>}
          <b>v{id}</b></span></button>;
      }) : <div className="release-empty">{data?"暂无线上版本":"读取中…"}</div>}</div></div>
    <div className="release-section"><div><h3>已连接的域名</h3><p>管理用户如何访问你的应用</p></div>
      <div className="release-stack">{links.map(link=><DomainRow key={link.prefix} link={link} online={!!data?.online} edit={()=>manage(link)}/>)}
      {data && !links.length && <button className="release-empty" onClick={publish}><Plus size={15}/> 发布作品并设置地址</button>}</div></div>
  </section>;
}

function VersionSelect({rows,version,change,listState,retryVersions}:Versions & {version:number;change:(id:number)=>void}) {
  const built=rows.filter(row=>row.status==="built");
  const id=useId();
  return <div className="release-field"><label htmlFor={id}>作品版本</label>
    <WorkbenchSelect id={id} label="作品版本" value={built.some(row=>row.id===version)?String(version):""}
      placeholder={listState==="loading"?"正在读取版本…":built.length?"选择可运行版本":"暂无可运行版本"}
      disabled={!built.length} onChange={value=>change(Number(value))} options={built.map(row=>({value:String(row.id),label:"V"+row.id+" · "+row.title}))}/>
    {listState==="error" && <button type="button" onClick={retryVersions}>重新读取版本</button>}</div>;
}

function suggestedVersion(rows:VersionRow[],selected:number) {
  return rows.find(row=>row.id===selected && row.status==="built")?.id ?? rows.find(row=>row.status==="built")?.id ?? 0;
}

function DomainForm({link,done,...props}:Props & {link:Domain|null;done:()=>void}) {
  const {store,rows,selected}=props;
  const [prefix,setPrefix]=useState(link?.prefix ?? "");
  const [version,setVersion]=useState<number|null>(link?.version ?? null);
  const [redirect,setRedirect]=useState(true);
  const chosen=version ?? suggestedVersion(rows,selected);
  const normalized=prefix.trim().toLowerCase();
  const changed=link?.prefix!==normalized || chosen!==link.version;
  async function submit(event:FormEvent) {
    event.preventDefault();
    const success=link ? await store.save("/api/shares/"+link.prefix,"PATCH",{prefix:normalized,version:chosen,revision:link.revision,redirect})
      : await store.save("/api/shares","POST",{prefix:normalized,version:chosen});
    if (success) done();
  }
  return <form className="release-form" onSubmit={submit}>
    <label htmlFor="trial-prefix">子域名前缀</label>
    <div className="trial-address"><input id="trial-prefix" value={prefix} onChange={event=>setPrefix(event.target.value)}
      placeholder="diary" required maxLength={63} autoCapitalize="none" autoComplete="off" spellCheck={false}/>
      <span>.{store.data?.suffix}</span></div>
    <VersionSelect {...props} version={chosen} change={setVersion}/>
    {link && normalized!==link.prefix && <label className="release-check"><input type="checkbox" checked={redirect} onChange={e=>setRedirect(e.target.checked)}/>让原地址跳转到新地址（最多保留两个）</label>}
    {link && link.redirects.length>0 && <small>跳转至此的地址：{link.redirects.map(alias=>alias+"."+store.data?.suffix).join("、")}</small>}
    <button className="pill primary" disabled={!store.data || store.busy || !changed || !normalized || !rows.some(r=>r.id===chosen && r.status==="built")}>{link?"保存更改":"确认发布"}</button>
  </form>;
}

export function DomainSettings({initial,...props}:Props & {initial:Domain|null}) {
  const {store}=props;
  const [edit,setEdit]=useState<Domain|"new"|null>(initial);
  const [notice,setNotice]=useState("");
  function done() {setEdit(null);setNotice("发布设置已保存");}
  return <section className="release-settings"><Feedback store={store}/>
    <h3>已连接的域名</h3>
    {store.data?.links.map(link=><div className="release-setting" key={link.prefix}>
      <DomainRow link={link} online={store.data!.online} edit={()=>{setNotice("");setEdit(link);}}/>
      <div className="release-setting-actions"><span>关联版本 V{link.version}</span>
        <button disabled={store.busy} onClick={()=>void store.save("/api/shares/"+link.prefix,"PATCH",{enabled:!link.enabled,revision:link.revision})}>{link.enabled?"停用此域名":"重新开启"}</button></div>
    </div>)}
    {edit ? <div className="release-edit"><div><h3>{edit==="new"?"添加域名":"编辑域名"}</h3><button onClick={()=>setEdit(null)}>取消</button></div>
      <DomainForm key={edit==="new"?"new":edit.prefix+":"+edit.revision} {...props} link={edit==="new"?null:edit} done={done}/></div>
      : <button className="release-secondary" onClick={()=>{setNotice("");setEdit("new");}}><Plus size={14}/> 添加域名</button>}
    <small role="status">{notice}</small>
  </section>;
}

export function PublishPanel({manage,...props}:Props & {manage:(link:Domain|null)=>void}) {
  const {store,rows,selected}=props;
  const links=store.data?.links ?? [];
  const [domain,setDomain]=useState("");
  const [version,setVersion]=useState<number|null>(null);
  const [notice,setNotice]=useState("");
  const link=links.find(item=>item.prefix===domain) ?? links[0];
  const target=version ?? suggestedVersion(rows,selected);
  return <section className="release-popover"><Feedback store={store}/>
    {!store.data ? <p>正在读取发布设置…</p> : !link ? <DomainForm {...props} link={null} done={()=>setNotice("发布成功")}/>
    : <><div className="release-field-head"><strong>网站 URL</strong><button onClick={()=>manage(null)}>管理 {links.length} 个域名</button></div>
      {links.length>1 && <WorkbenchSelect label="选择发布地址" value={link.prefix}
        options={links.map(item=>({value:item.prefix,label:item.prefix}))} onChange={value=>{setDomain(value);setNotice("");}}/>}
      <DomainRow link={link} online={store.data.online} edit={()=>manage(link)}/>
      <VersionSelect {...props} version={target} change={setVersion}/>
      <footer><span>已发布 V{link.version}</span><button className="pill primary" disabled={store.busy || !target || target===link.version}
        onClick={async()=>{if(await store.save("/api/shares/"+link.prefix,"PATCH",{version:target,revision:link.revision})) setNotice("已更新到 V"+target);}}>
        {target===link.version?(target===rows.find(row=>row.status==="built")?.id?"已是最新":"已发布此版本"):"更新发布"}</button></footer></>}
    <small role="status">{notice}</small></section>;
}
