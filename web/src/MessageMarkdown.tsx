import { memo } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { WebSource } from "./useSharedProject";
import "./MessageMarkdown.css";

const plugins = [remarkGfm];
const noSources: WebSource[] = [];
export type MarkdownProps = { text: string; sources?: WebSource[] };

export default memo(function MessageMarkdown({ text, sources = noSources }: MarkdownProps) {
  return <div className="markdown-body"><Markdown remarkPlugins={plugins} skipHtml components={{
    a({ href, children }) {
      if (!href) return <>{children}</>;
      if (/^(?:\/(?![\/\\])|#)/.test(href)) return <a href={href}>{children}</a>;
      if (!/^https?:\/\//i.test(href)) return <>{children}</>;
      // GFM 会把紧跟裸网址的中文标点也读入链接。本轮的真实来源给出了准确的结束位置。
      const bare = typeof children === "string" && /^https?:\/\//i.test(children) ? children : "";
      const source = sources.find(s => s.url === href || (bare.startsWith(s.url) &&
        /^[，。；、！？）]/u.test(bare.slice(s.url.length))));
      if (sources.length && !source) return <>{children}</>;
      return <><a href={source?.url || href} target="_blank" rel="noreferrer">
        {source && bare ? source.title : children}
      </a>{source && bare ? bare.slice(source.url.length) : ""}</>;
    },
    table({ children }) {
      return <div className="markdown-table"><table>{children}</table></div>;
    },
    img({ src, alt, title }) {
      return typeof src === "string" && /^(?:https?:\/\/|\/(?![\/\\]))/i.test(src)
        ? <img src={src} alt={alt ?? ""} title={title} loading="lazy" decoding="async" referrerPolicy="no-referrer"/> : <>{alt}</>;
    },
  }}>{text}</Markdown></div>;
});
