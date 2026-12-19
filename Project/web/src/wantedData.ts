import { api, ApiError, bytes, cents } from "./api";
import type { Wish } from "./api";
import type { StorageAccess } from "./publication";

export type WantedArea = "macau" | "zhuhai" | "both";
export type WantedFilter = "all" | "macau_campus" | "macau_offcampus" | Exclude<WantedArea, "both">;
export type WishCard = {
  rule_id:number; post_id:number; title:string; note:string; city:string|null;
  private_budget:number; public_budget:number; public:boolean; done:boolean; enabled:boolean;
};
export type WishSource = Pick<Wish, "rule_id" | "keywords">;
type PublicFields = {
  title: string;
  condition?: string;
  area?: WantedArea;
  deadline?: string;
  budget_cents?: number;
};
export type WantedBody = PublicFields & { rule_id: number };
export type WantedPost = PublicFields & {
  id: number;
  own: boolean;
  city?: string;
  status: "open" | "found" | "withdrawn" | "expired";
};
export type WantedResponse = {
  id: number;
  seller_id: number;
  item_id: number;
  title: string;
  offer_id: number;
};
export type Receipt = {
  post_id: number;
  response_id: number;
  item_id: number;
  offer_id: number;
};
type Draft = {
  rule_id: number;
  title: string;
  condition: string;
  area: WantedArea | "";
  deadline: string;
  budget: string;
};

export function newWantedDraft(wish: WishSource): Draft {
  return {
    rule_id: wish.rule_id,
    title: wish.keywords,
    condition: "",
    area: "",
    deadline: "",
    budget: "",
  };
}
export function publicFields(draft: Draft): WantedBody {
  const title = draft.title.trim();
  const condition = draft.condition.trim();
  if (!title || bytes(title) > 63)
    throw new Error("请填写简短的物品名称");
  if (bytes(condition) > 63) throw new Error("成色要求太长了，请精简一些");
  return {
    rule_id: draft.rule_id,
    title,
    ...(condition && { condition }),
    ...(draft.area && { area: draft.area }),
    ...(draft.deadline && { deadline: draft.deadline }),
    ...(draft.budget.trim() && { budget_cents: cents(draft.budget) }),
  };
}
export const wantedPath = (area: WantedFilter, mine: boolean, before: number) =>
  "/wanted?" +
  new URLSearchParams({ area, mine: String(mine), before: String(before) });

export type WantedOperation = { id: string; path: string; body: string };
const prefix = (user: number) => "mcm.pending-wanted." + user + ".";
export function loadWantedOperation(
  storage: StorageAccess,
  user: number,
): WantedOperation | null {
  for (let i = 0; i < storage.length; i++) {
    const key = storage.key(i);
    if (!key?.startsWith(prefix(user))) continue;
    const record = storage.getItem(key);
    if (record !== null) {
      const { path, body } = JSON.parse(record);
      if (
        (path !== "/wish-cards" && !/^\/wanted(?:\/\d+\/(?:close|notes|responses(?:\/\d+\/chat)?))?$/.test(
          path,
        )) ||
        typeof body !== "string"
      )
        throw new Error("无法读取本设备的求购操作记录");
      return { id: key.slice(prefix(user).length), path, body };
    }
  }
  return null;
}
export function rememberWantedOperation(
  storage: StorageAccess,
  user: number,
  path: string,
  payload: unknown,
): WantedOperation {
  if (loadWantedOperation(storage, user))
    throw new Error("请先核对上一次求购操作");
  const op = { id: crypto.randomUUID(), path, body: JSON.stringify(payload) };
  storage.setItem(
    prefix(user) + op.id,
    JSON.stringify({ path, body: op.body }),
  );
  return op;
}
export const forgetWantedOperation = (
  storage: StorageAccess,
  user: number,
  id: string,
) => storage.removeItem(prefix(user) + id);
function cardReceipt(card: WishCard): Receipt {
  return { post_id: card.post_id, response_id: 0, item_id: 0, offer_id: 0 };
}
export async function submitWantedOperation(op: WantedOperation): Promise<Receipt> {
  const request = {method: "POST", headers: { "X-Operation-Id": op.id }, body: op.body};
  if (op.path !== "/wish-cards") return api<Receipt>(op.path, request);
  const { rule_id } = await api<{rule_id:number}>(op.path, request);
  // The write receipt identifies the owner's card. Its public post has a separate ID.
  const {cards} = await api<{cards:WishCard[]}>("/wish-cards").catch(error=>{
    if (error instanceof ApiError && error.status === 401) throw error;
    throw new ApiError("心愿已保存，求购是否公开还没确认。请刷新查看。",503,true);
  });
  const card = cards.find(c => c.rule_id === rule_id && c.public && c.post_id);
  if (!card) throw new ApiError("心愿已保存，尚未读到对应的公开求购。", 503, true);
  return cardReceipt(card);
}
export async function recoverWantedOperation(op: WantedOperation) {
  if (op.path === "/wish-cards") {
    const original: WishCard = JSON.parse(op.body);
    const {cards} = await api<{cards:WishCard[]}>("/wish-cards");
    // A converted private card already had a unique rule ID before submission.
    // Direct publication has no such ID. Never claim a match just from its title.
    const card = original.rule_id && !original.post_id && cards.find(c =>
      c.rule_id === original.rule_id && c.public && c.post_id &&
      c.title === original.title.trim() && c.note === original.note.trim() &&
      c.city === original.city && c.public_budget === original.public_budget &&
      c.private_budget === original.private_budget && c.done === original.done);
    return card ? cardReceipt(card) : null;
  }
  try {
    return await api<Receipt>(
      "/wanted-operations/" + encodeURIComponent(op.id),
    );
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}
