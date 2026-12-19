import { cents, money } from "./api";

export type PricingMode = "fixed" | "expected" | "unpriced";
export type PublicPrice = {
  pricing_mode?: PricingMode;
  price_cents: number | null;
  price_max_cents?: number | null;
};

export const amountText = (value: number) => money(value).replace(/\.00$/, "");

export function priceLabel(item: PublicPrice) {
  if (item.price_cents === null) return "暂未标价 · 聊聊价格";
  const low = amountText(item.price_cents);
  if (item.pricing_mode !== "expected") return "MOP " + low;
  const high = item.price_max_cents;
  return "期望 MOP " + low + (high && high !== item.price_cents ? "–" + amountText(high) : "");
}

export function publicationPrice(mode: PricingMode, value: string, upper: string | null): PublicPrice {
  const low = mode === "unpriced" ? null : cents(value);
  const high = mode === "expected" && upper !== null ? cents(upper) : null;
  if (low !== null && high !== null && low > high) throw new Error("期望区间的下限不能高于上限");
  return { pricing_mode: mode, price_cents: low, price_max_cents: high };
}
