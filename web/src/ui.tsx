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
    <span aria-hidden="true" className={"avatar face-" + index}>
      <span className="face">
        <i />
        <b />
      </span>
    </span>
  );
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
      onCancel={close}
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
    return localStorage.getItem("atmos:" + key);
  } catch {
    return null;
  }
}

export function writePreference(key: string, value: string) {
  try {
    localStorage.setItem("atmos:" + key, value);
  } catch {
    /* 隐私模式下仍保留当前页面状态。 */
  }
}
