import marketMap from "./assets/market-map.webp";
import handover from "./assets/handover-mark.webp";

export function MarketMark() {
  return <img className="market-mark" src={marketMap} alt="" />;
}

export function HandoverMark() {
  return <img className="handover-mark" src={handover} alt="" />;
}
