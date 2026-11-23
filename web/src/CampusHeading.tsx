import type { ReactNode } from "react";
import campusExchange from "./assets/must-campus-exchange.png";

export function CampusHeading({ className, children }: { className: string; children: ReactNode }) {
  return (
    <header className={`campus-heading ${className}`}>
      <div>{children}</div>
      <img className="campus-scene" src={campusExchange} width={196} height={73} alt="" />
    </header>
  );
}
