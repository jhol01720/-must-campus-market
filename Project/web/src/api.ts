import type { PublicPrice } from "./pricing";
import type { MoveOut } from "./moveOut";
export type User = { user_id: number; username: string; can_review?: boolean };
export type Item = PublicPrice & {
  move_out?: MoveOut | null;
  city?: string | null;
  category?: import("./marketViews").ItemCategory;
  item_id: number;
  seller_id: number;
  manually_unlisted?: boolean;
  declarations?: import("./mediaCheckLabels").Choices;
  state: number;
  title: string;
  description: string;
  images: string[];
};
export type Offer = {
  offer_id: number;
  item_id: number;
  buyer_id: number;
  price_cents: number;
  trade_id: number;
  state: number;
};
export type Trade = {
  trade_id: number;
  item_id: number;
  offer_id: number;
  seller_id: number;
  buyer_id: number;
  price_cents: number;
  state: number;
  seller_confirmed: number;
  buyer_confirmed: number;
};
export type Wish = {
  rule_id: number;
  keywords: string;
  max_price: number;
  enabled: boolean;
};
export type Notice = {
  notification_id: number;
  item_id: number;
  closed: boolean;
  rules: number[];
};
export type Market = {
  items: Item[];
  incoming: Offer[];
  outgoing: Offer[];
  trades: Trade[];
  wishes: Wish[];
  notices: Notice[];
};
export const EMPTY: Market = {
  items: [],
  incoming: [],
  outgoing: [],
  trades: [],
  wishes: [],
  notices: [],
};
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public uncertain = false,
    public code?: number,
    public retryAfter?: number,
  ) {
    super(message);
  }
}
export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const headers = new Headers(options.headers);
  headers.set("X-MCM-Client", "web");
  if (options.body && !(options.body instanceof FormData))
    headers.set("Content-Type", "application/json");
  if (options.method && !["GET", "HEAD"].includes(options.method))
    headers.set(
      "X-Operation-Id",
      headers.get("X-Operation-Id") || crypto.randomUUID(),
    );
  let response: Response;
  try {
    response = await fetch("/api" + path, {
      ...options,
      headers,
      credentials: "same-origin",
    });
  } catch {
    throw new ApiError(
      "网络中断，请先查询最新状态再操作",
      503,
      !!options.method && options.method !== "GET",
    );
  }
  let body;
  try {
    body = await response.json();
  } catch {
    throw new ApiError(
      "还没收到完整结果，请先刷新查看，避免重复提交。",
      503,
      !!options.method && options.method !== "GET",
    );
  }
  if (!response.ok) {
    const detail =
      typeof body.detail === "string" ? body.detail : "请检查填写内容和长度";
    throw new ApiError(detail, response.status, body.uncertain, body.code, Number(response.headers.get("Retry-After")) || undefined);
  }
  return body;
}
export const post = <T>(path: string, data: unknown = {}) =>
  api<T>(path, { method: "POST", body: JSON.stringify(data) });
export function money(cents: number) {
  return (cents / 100).toFixed(2);
}
export function cents(value: string, optional = false) {
  if (!value.trim() && optional) return 0;
  if (!/^\d{1,5}(\.\d{1,2})?$/.test(value.trim()))
    throw new Error("价格请填写最多两位小数的金额");
  const [whole, part = ""] = value.trim().split(".");
  const amount = Number(whole) * 100 + Number(part.padEnd(2, "0"));
  if (amount < 1 || amount > 9999999)
    throw new Error("价格应在 MOP 0.01 至 99,999.99 之间");
  return amount;
}
export const bytes = (text: string) => new TextEncoder().encode(text).length;
export const imageUrl = (ref: string) => "/api/images/" + ref;
