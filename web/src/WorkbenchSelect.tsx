import { useCallback, useState, type ReactNode } from "react";
import * as Select from "@radix-ui/react-select";
import { Check, ChevronDown, ChevronUp } from "lucide-react";

type Props = {
  id?:string; label:string; value:string; options:{value:string; label:string}[];
  onChange:(value:string)=>void; disabled?:boolean; placeholder?:string; badge?:ReactNode;
};

export function WorkbenchSelect({id,label,value,options,onChange,disabled,placeholder,badge}:Props) {
  const [container,setContainer] = useState<HTMLElement|null>(null);
  // 原生 dialog 位于顶层，菜单必须挂在当前弹窗内，才能接收焦点并继承工作台主题。
  const attach = useCallback((node:HTMLButtonElement|null)=>{
    if (node) setContainer(node.closest<HTMLElement>("dialog, .workbench"));
  },[]);
  return <Select.Root value={value} onValueChange={onChange} disabled={disabled}>
    <Select.Trigger ref={attach} id={id} aria-label={label} className={"select-trigger"+(badge?" compact":"")}>
      <Select.Value placeholder={placeholder}>{badge}</Select.Value>
      <Select.Icon asChild><ChevronDown size={14}/></Select.Icon>
    </Select.Trigger>
    {container && <Select.Portal container={container}>
      <Select.Content className="select-menu" position="popper" align={badge?"end":"start"} sideOffset={5}
        collisionPadding={8} aria-label={label}>
        <Select.ScrollUpButton className="select-scroll"><ChevronUp size={14}/></Select.ScrollUpButton>
        <Select.Viewport className="select-options">{options.map(option=>
          <Select.Item className="select-option" key={option.value} value={option.value} textValue={option.label}>
            <Select.ItemText>{option.label}</Select.ItemText>
            <Select.ItemIndicator><Check size={14}/></Select.ItemIndicator>
          </Select.Item>)}</Select.Viewport>
        <Select.ScrollDownButton className="select-scroll"><ChevronDown size={14}/></Select.ScrollDownButton>
      </Select.Content>
    </Select.Portal>}
  </Select.Root>;
}
