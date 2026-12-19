import { useRef } from "react";
import { imageUrl } from "./api";

export function DetailPhoto({mediaRef,title,label,onOpen}:{mediaRef:string;title:string;label:string;onOpen:()=>void}) {
  const lens=useRef<HTMLSpanElement>(null);
  const src=imageUrl(mediaRef);
  return <button className="photo-button" aria-label={label} onClick={onOpen}
    onPointerMove={e=>{
      const optic=lens.current;
      if(!optic || e.pointerType!=="mouse")return;
      const bounds=e.currentTarget.getBoundingClientRect();
      const dx=e.clientX-bounds.left,dy=e.clientY-bounds.top;
      optic.hidden=false;
      const radius=optic.offsetWidth/2;
      const x=Math.min(bounds.width-radius,Math.max(radius,dx)),y=Math.min(bounds.height-radius,Math.max(radius,dy));
      Object.assign(optic.style,{left:x+"px",top:y+"px",backgroundImage:'url("'+src+'")',
        backgroundSize:bounds.width*2+"px "+bounds.height*2+"px",backgroundPosition:(radius-2*dx)+"px "+(radius-2*dy)+"px"});
    }} onPointerLeave={()=>{if(lens.current)lens.current.hidden=true;}}>
    <img className="full-photo" src={src} alt={title}/><span ref={lens} aria-hidden="true" className="optic" hidden/>
  </button>;
}
