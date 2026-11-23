import { Handshake } from "lucide-react";

export function ExchangeStamp() {
  return (
    <span className="exchange-stamp" aria-hidden="true">
      <span className="stamp-paper">
        <Handshake strokeWidth={1.65} />
      </span>
    </span>
  );
}
