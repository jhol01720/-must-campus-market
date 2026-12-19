import type { ReactNode } from "react";
import school from "./assets/campus-masthead.webp";

export function CampusHeading({ children }: {className?: string; masthead?: boolean; children: ReactNode}) {
  return <div className="page-head"><div>{children}</div><img src={school} alt=""/></div>;
}
