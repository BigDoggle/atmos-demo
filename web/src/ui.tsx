import {
  useEffect,
  useRef,
  type ButtonHTMLAttributes,
  type ReactNode,
} from "react";
import { X, type LucideIcon } from "lucide-react";

export function IconButton({
  icon: Icon,
  label,
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  icon: LucideIcon;
  label: string;
}) {
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      className={"icon-button " + className}
      {...props}
    >
      <Icon size={16} />
    </button>
  );
}

export const members = [
  ["Mike", "团队负责人"],
  ["Emma", "产品经理"],
  ["Bob", "架构师"],
  ["Alex", "工程师"],
  ["David", "数据分析师"],
  ["Iris", "深度研究员"],
  ["Sarah", "SEO 专员"],
  ["Adrian", "广告专员"],
];

export function Mark() {
  return (
    <span aria-hidden="true" className="brand-mark">
      <i />
      <i />
      <i />
    </span>
  );
}

export function Avatar({ index }: { index: number }) {
  return (
    <span aria-hidden="true" className="avatar" data-member={members[index][0]}
      style={{ backgroundPosition: `${(index % 4) * 100 / 3}% ${Math.floor(index / 4) * 100}%` }} />
  );
}

// 与服务端点名使用相同的词边界，允许中文紧邻名字，同时避开邮箱和较长的英文单词。
const memberToken = new RegExp(
  `(?<![A-Za-z0-9_@])(@(?:${members.map(([name]) => name).join("|")}))(?![A-Za-z0-9_])`, "gi",
);

export type DraftComposition = { value: string; start: number; end: number };

export function MentionText({ text, editing = false, composition }: {
  text: string; editing?: boolean; composition?: DraftComposition | null;
}) {
  // 拼音可能紧挨一个已有名字。只对已确认的文字识别成员，由原生输入框绘制正在组的词。
  const committed = composition?.value ?? text;
  const parts: ReactNode[] = [];
  let cursor = 0;
  for (const match of committed.matchAll(memberToken)) {
    const name = match[0];
    let start = match.index;
    if (composition) {
      if (start >= composition.end) start += text.length - committed.length;
      else if (start + name.length > composition.start) continue;
    }
    if (start < cursor || !text.startsWith(name, start)) continue;
    const badge = <span key={start} className="member-mention">{name}</span>;
    // 标签保留原文宽度，让相邻正文与原生光标对齐。
    parts.push(text.slice(cursor, start), editing
      ? <span key={start} className="mention-slot" data-token={name}>{badge}</span>
      : badge);
    cursor = start + name.length;
  }
  return <>{parts}{text.slice(cursor)}</>;
}

export function Dialog({
  title,
  children,
  close,
}: {
  title: string;
  children: ReactNode;
  close: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = dialog.current!;
    node.showModal();
    return () => node.close();
  }, []);
  return (
    <dialog
      ref={dialog}
      className="dialog"
        onCancel={e=>{e.preventDefault();close();}}
      aria-label={title}
      onClick={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <div className="dialog-body">
        <header>
          <h2>{title}</h2>
          <IconButton icon={X} label="关闭" onClick={close} />
        </header>
        {children}
      </div>
    </dialog>
  );
}

export function readPreference(key: string) {
  try {
    return localStorage.getItem("atoms:" + key);
  } catch {
    return null;
  }
}

export function writePreference(key: string, value: string) {
  try {
    localStorage.setItem("atoms:" + key, value);
  } catch {
    /* 隐私模式下仍保留当前页面状态。 */
  }
}
