import { useMemo } from "react";
import CodeMirror, { EditorView } from "@uiw/react-codemirror";
import { css } from "@codemirror/lang-css";
import { html } from "@codemirror/lang-html";
import { javascript } from "@codemirror/lang-javascript";

export default function SourceEditor({
  file,
  value,
  theme,
  change,
}: {
  file: string;
  value: string;
  theme: "dark" | "light";
  change: (text: string) => void;
}) {
  // 扩展仅随文件类型切换，输入过程中保留光标、选区和撤销栈。
  const extensions = useMemo(
    () => [
      file.endsWith(".css")
        ? css()
        : file.endsWith(".html")
          ? html()
          : javascript({ jsx: true, typescript: true }),
      EditorView.contentAttributes.of({ "aria-label": "编辑 " + file }),
    ],
    [file],
  );
  return (
    <CodeMirror
      className="source-editor"
      value={value}
      theme={theme}
      extensions={extensions}
      height="100%"
      onChange={change}
    />
  );
}
