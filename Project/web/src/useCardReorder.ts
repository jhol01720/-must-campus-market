import { useLayoutEffect, useRef } from "react";

// Keep the document positions of keyed cards between renders, including on a scrolled page.
export function useCardReorder() {
  const container=useRef<HTMLDivElement>(null);
  const previous=useRef(new Map<string,{x:number;y:number}>());
  useLayoutEffect(()=>{
    const positions=new Map<string,{x:number;y:number}>();
    const reduced=window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    for(const card of container.current?.querySelectorAll<HTMLElement>("[data-key]")??[]){
      const key=card.dataset.key!;
      const x=card.offsetLeft, y=card.offsetTop, old=previous.current.get(key);
      positions.set(key,{x,y});
      if(!reduced && old && (x!==old.x || y!==old.y)){
        card.getAnimations().filter(a=>a.id==="card-reorder").forEach(a=>a.cancel());
        card.animate([{transform:`translate(${old.x-x}px,${old.y-y}px)`},{transform:"none"}],
          {duration:185,easing:"ease-out",id:"card-reorder"});
      }
    }
    previous.current=positions;
  });
  return container;
}
