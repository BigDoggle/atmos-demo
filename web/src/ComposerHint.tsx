import { useEffect, useState } from "react";

const examples = ["帮我做一个能按标签筛选的读书清单", "把我的旅行照片做成一本在线相册", "做一个可以和朋友分享的小游戏"];
const characterDelay = 75;

export function ComposerHint({initial}:{initial:string}) {
  const [index,setIndex] = useState(0);
  const [mounted,setMounted] = useState(false);
  useEffect(()=>setMounted(true),[]);
  const phrases = [initial,...examples];
  const letters = Array.from(phrases[index]);

  // 逐字显现由 CSS 完成，整句停留后只更新这个提示，不重绘输入框或打断输入法。
  return <span key={index} className="composer-hint" aria-hidden="true" data-cycling={mounted}
    style={{animationDelay:(letters.length * characterDelay + 2300)+"ms"}}
    onAnimationEnd={event=>{
      if (event.target===event.currentTarget) setIndex(i=>(i+1)%phrases.length);
    }}>
    {letters.map((letter,i)=><span key={i} style={{animationDelay:i*characterDelay+"ms"}}>{letter}</span>)}
  </span>;
}
