export type Attachment = {id:string; path:string; size:number};
export const filePath = (file:File) => file.webkitRelativePath || file.name;

export function validateSelection(files:File[]) {
  if (files.length > 100) return "每条消息最多可附上 100 个文件";
  if (new Set(files.map(filePath)).size !== files.length) return "已有同路径文件，请先移除再替换";
  if (files.some(file => filePath(file).length > 512)) return "文件路径最多 512 个字符";
  if (files.some(file => file.size > 8 * 1024 * 1024)) return "单个文件不能超过 8 MiB";
  if (files.reduce((sum,file) => sum + file.size,0) > 16 * 1024 * 1024) return "每条消息的文件合计不能超过 16 MiB";
  return "";
}

export async function encodeFiles(files:File[]) {
  return Promise.all(files.map(file => new Promise<{path:string;content:string}>((resolve,reject)=>{
    const reader = new FileReader();
    reader.onerror = () => reject(Error("文件读取失败，请重新选择"));
    reader.onload = () => resolve({path:filePath(file), content:String(reader.result).split(",")[1]});
    reader.readAsDataURL(file);
  })));
}
