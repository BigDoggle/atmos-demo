import { useCallback, useEffect, useState } from "react";
import { Ellipsis, Globe, Menu, Star } from "lucide-react";
import { Mark } from "./ui";
import { projectRoot, type ProjectEntry } from "./projectPaths";

export function useProjectCatalog(visible:boolean, needsTitle:boolean) {
  const [rows,setRows] = useState<ProjectEntry[]>([]);
  const [state,setState] = useState<"loading"|"ready"|"error">("loading");
  const [revision,update] = useState(0);
  const refresh = useCallback(()=>update(i=>i+1),[]);
  useEffect(()=>{
    if (!visible && !needsTitle) return;
    const controller = new AbortController();
    let timer:number|undefined;
    async function read() {
      try {
        const response=await fetch("/api/projects",{signal:controller.signal,cache:"no-store"});
        if (!response.ok) throw Error();
        const entries=await response.json();
        if (!controller.signal.aborted) {setRows(entries);setState("ready");}
      } catch {if (!controller.signal.aborted) setState("error");}
      finally {if (visible && !controller.signal.aborted) timer=window.setTimeout(read,5000);}
    }
    void read();
    // 目录只在可见时轮询，共享工作台里的进度继续使用各项目独立的 SSE。
    return ()=>{controller.abort();clearTimeout(timer);};
  },[visible,needsTitle,refresh,revision]);
  return {rows,state,refresh};
}

function Cover({project}:{project:ProjectEntry}) {
  const [failed,setFailed] = useState(false);
  if (!project.previewVersion || failed) return <Mark/>;
  return <><Mark/><img loading="lazy" alt="" onError={()=>setFailed(true)}
    src={projectRoot(project.id)+"/api/versions/"+project.previewVersion+"/thumbnail"}/></>;
}

export function ProjectGallery({catalog,openNav,nav}:{catalog:ReturnType<typeof useProjectCatalog>;openNav:()=>void;nav:boolean}) {
  const [favorites,setFavorites]=useState(false);
  const [menu,setMenu]=useState<string|null>(null);
  const [error,setError]=useState("");
  useEffect(()=>{
    if (!menu) return;
    function outside(event:PointerEvent) {
      if (event.target instanceof Element && !event.target.closest(".gallery-options")) setMenu(null);
    }
    function escape(event:KeyboardEvent) {if (event.key==="Escape") setMenu(null);}
    document.addEventListener("pointerdown",outside);
    document.addEventListener("keydown",escape);
    return ()=>{document.removeEventListener("pointerdown",outside);document.removeEventListener("keydown",escape);};
  },[menu]);
  const rows=catalog.rows.filter(entry=>!favorites || entry.favorite);
  async function toggleFavorite(entry:ProjectEntry) {
    try {
      const response=await fetch("/api/projects/"+entry.id+"/favorite",{method:"PUT",
        headers:{"Content-Type":"application/json"},body:JSON.stringify({favorite:!entry.favorite})});
      if (!response.ok) throw Error();
      setMenu(null);setError("");catalog.refresh();
    } catch {setError("收藏状态保存失败，请重试");}
  }
  return <section className="project-gallery" aria-label="项目列表">
    <header>{!nav && <button aria-label="打开导航" aria-controls="project-navigation" aria-expanded={nav} onClick={openNav}><Menu size={19}/></button>}<h1>项目</h1></header>
    <div className="gallery-tabs" aria-label="筛选项目">{["全部","已收藏"].map((text,i)=>
      <button key={text} aria-pressed={favorites===Boolean(i)} onClick={()=>setFavorites(Boolean(i))}>{text}</button>)}</div>
    {error && <p role="alert">{error}</p>}
    {catalog.state==="error" && <button onClick={catalog.refresh}>项目读取失败 · 重试</button>}
    {catalog.state==="ready" && !rows.length && <p className="hint">{favorites?"还没有收藏的项目":"还没有项目"}</p>}
    <div className="gallery-grid">{rows.map(entry=><article key={entry.id} className="gallery-card">
      <a href={projectRoot(entry.id)+"/"} aria-label={"打开项目 "+entry.title}>
        <div className="gallery-cover"><Cover key={entry.previewVersion} project={entry}/>
          {entry.published && <small><Globe size={13}/> 已发布</small>}</div>
        <div className="gallery-info"><strong>{entry.title}</strong>
          <time dateTime={entry.updated}>{new Date(entry.updated).toLocaleDateString("zh-CN")}</time></div>
      </a>
      <div className="gallery-options">
        <button className="gallery-more" aria-label={"项目操作 "+entry.title} aria-expanded={menu===entry.id}
          onClick={()=>setMenu(menu===entry.id?null:entry.id)}><Ellipsis size={17}/></button>
        {menu===entry.id && <button className="gallery-favorite" onClick={()=>toggleFavorite(entry)}>
          <Star size={14}/>{entry.favorite?"取消收藏":"收藏项目"}</button>}
      </div>
    </article>)}</div>
  </section>;
}
