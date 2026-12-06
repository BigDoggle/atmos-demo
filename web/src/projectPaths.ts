// 每个工作台有独立的页面地址。页面内的请求和编辑器草稿始终绑定打开时的项目。
export const projectId = typeof location === "undefined" ? "default" :
  /^\/p\/([0-9a-f]{32})(?:\/|$)/.exec(location.pathname)?.[1] ?? "default";
export const projectRoot = (id:string)=>id==="default" ? "" : "/p/"+id;
export const currentRoot = projectRoot(projectId);
export const projectFetch = (path:string, options?:RequestInit)=>fetch(currentRoot+path,options);

export type ProjectEntry = {
  id:string; title:string; updated:string; favorite:boolean; published:boolean; previewVersion:number;
};
