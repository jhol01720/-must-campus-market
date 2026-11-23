import { useEffect, useRef } from "react";
import { annotate } from "rough-notation";

// Thin React lifecycle wrapper around Rough Notation (MIT, Preet Shihn).
// The library owns drawing and resize handling; do not reimplement its SVGs.
export function HandMarked({ children }: { children: string }) {
  const element = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!element.current) return;
    const mark = annotate(element.current, {
      type: "underline",
      color: getComputedStyle(element.current)
        .getPropertyValue("--accent")
        .trim(),
      strokeWidth: 3,
      padding: 3,
      iterations: 2,
      animate: false,
    });
    mark.show();
    return () => mark.remove();
  }, [children]);
  return (
    <span className="hand-marked">
      <span ref={element}>{children}</span>
    </span>
  );
}
