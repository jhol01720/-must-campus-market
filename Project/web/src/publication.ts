import { api, ApiError } from "./api";
import type { Item } from "./api";
import type { ItemCity } from "./marketViews";

export type StorageAccess = Pick<
  Storage,
  "getItem" | "setItem" | "removeItem" | "length" | "key"
>;
export type Publication = { id: string; body: string };
export type PublicationBody = Pick<
  Item,
  "title" | "description" | "price_cents" | "pricing_mode" | "price_max_cents" | "images"
> & { city: ItemCity; category?: import("./marketViews").ItemCategory; declarations?: import("./mediaCheckLabels").Choices };
const prefix = (user: number) => "mcm.pending-publication." + user + ".";
export function loadPublication(
  storage: StorageAccess,
  user: number,
): Publication | null {
  const ownPrefix = prefix(user);
  for (let index = 0; index < storage.length; index++) {
    const name = storage.key(index);
    if (!name?.startsWith(ownPrefix)) continue;
    const body = storage.getItem(name);
    if (body !== null) return { id: name.slice(ownPrefix.length), body };
  }
  return null;
}
export function rememberPublication(
  storage: StorageAccess,
  user: number,
  data: PublicationBody,
) {
  if (loadPublication(storage, user)) throw new Error("请先核对上一次发布结果");
  const pending = { id: crypto.randomUUID(), body: JSON.stringify(data) };
  // Separate keys keep concurrent tabs from overwriting each other's receipts.
  storage.setItem(prefix(user) + pending.id, pending.body);
  return pending;
}
export function forgetPublication(
  storage: StorageAccess,
  user: number,
  id: string,
) {
  storage.removeItem(prefix(user) + id);
}
export function definitivePublishFailure(error: unknown) {
  return (
    error instanceof ApiError &&
    !error.uncertain &&
    error.status >= 400 &&
    error.status < 500 &&
    error.status !== 401 &&
    error.status !== 408
  );
}
export function submitPublication(op: Publication) {
  return api<Item>("/items", {
    method: "POST",
    headers: { "X-Operation-Id": op.id },
    body: op.body,
  });
}
export async function recoverPublication(op: Publication) {
  try {
    return await api<Item>("/publications/" + encodeURIComponent(op.id));
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}
