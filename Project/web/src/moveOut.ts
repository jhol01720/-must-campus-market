import { api, ApiError, bytes } from "./api";
import type { Item } from "./api";
import { publicationPrice } from "./pricing";
import type { PricingMode } from "./pricing";
import type { PublicationBody, StorageAccess } from "./publication";
import { definitivePublishFailure } from "./publication";

import { declarationPayload, type Choices } from "./mediaCheckLabels";

export const scenes = {
  zhuhai: "珠海退租",
  macau_offcampus: "澳门校外退租",
  macau_campus: "校内退宿",
};
export type Scene = keyof typeof scenes;
export type Window = { start: string; end: string };
export type Schedule = { deadline: string; windows: Window[] };
export type MoveOut = Schedule & {
  batch_id: number;
  scene: Scene;
  expired: boolean;
  as_of?: string;
};
export type Pickup = {
  batch_id: number;
  start: string | null;
  end: string | null;
  version: number;
};
export const localTime = (s: string) => s.replace("T", " ");
export const showWindow = (w: Window) =>
  localTime(w.start) + " 至 " + localTime(w.end);
export const expiredText = "取件时段已过，等卖家更新";

export function blankItem() {
  return {
    id: crypto.randomUUID(),
    title: "",
    description: "",
    images: [] as string[], declarations: {} as Choices,
    city: "" as "" | Scene,
    mode: "fixed" as PricingMode,
    amount: "",
    upper: "",
    range: false,
  };
}
export type DraftItem = ReturnType<typeof blankItem>;
export function batchItems(
  drafts: DraftItem[],
  scene: Scene,
): PublicationBody[] {
  const errors: string[] = [];
  const result: PublicationBody[] = [];
  drafts.forEach((draft, index) => {
    const title = draft.title.trim();
    const description = draft.description.trim();
    const row = "第 " + (index + 1) + " 件（" + (title || "未命名") + "）";
    if (!title || bytes(title) > 63)
      errors.push(row + " · 请填写简短的物品名称");
    if (!draft.images.length || draft.images.length > 3) errors.push(row + " · 请添加 1 至 3 张照片或视频");
    if (bytes(description) > 255) errors.push(row + " · 使用情况太长了，请精简一些");
    let declarations: Choices = {};
    try { declarations = declarationPayload(draft.images,draft.declarations); }
    catch (error) { errors.push(row + " · " + (error instanceof Error ? error.message : "请选择照片或视频来源")); }
    try {
      const price = publicationPrice(
        draft.mode,
        draft.amount,
        draft.range ? draft.upper : null,
      );
      result.push({
        title,
        description,
        ...price,
        city: draft.city || scene,
        images: draft.images, declarations,
      });
    } catch (e) {
      errors.push(
        row + " · 金额 · " + (e instanceof Error ? e.message : "请检查"),
      );
    }
  });
  if (errors.length) throw new Error(errors.join("\n"));
  return result;
}
export function overlapWindows(
  windows: Window[],
  buyer: Window,
  deadline: string,
): Window[] {
  if (!buyer.start || !buyer.end || buyer.start >= buyer.end) return [];
  return windows
    .map((w) => {
      const start = w.start > buyer.start ? w.start : buyer.start;
      const end = w.end < buyer.end ? w.end : buyer.end;
      return { start, end: end < deadline ? end : deadline };
    })
    .filter((w) => w.start < w.end);
}
export function validateSchedule(schedule: Schedule) {
  if (!schedule.deadline) throw new Error("请选择最晚取件时间");
  schedule.windows.forEach((w, i) => {
    if (!w.start || !w.end || w.start >= w.end)
      throw new Error("时段 " + (i + 1) + " 的开始必须早于结束");
    if (w.end > schedule.deadline)
      throw new Error("时段 " + (i + 1) + " 须在最晚取件时间内结束");
  });
}
type Page = { items: Item[]; next_before: number };
export async function renewalItems(
  batch: number,
  read: (before: number) => Promise<Page>,
) {
  let before = 0;
  const result: Item[] = [];
  do {
    const page = await read(before);
    result.push(
      ...page.items.filter(
        (i) =>
          i.state === 1 && i.move_out?.batch_id === batch && i.move_out.expired,
      ),
    );
    before = page.next_before;
  } while (before);
  return result;
}

export type MoveReceipt = {
  batch_id: number;
  offer_id: number;
  trade_id: number;
  item_ids: number[];
};
type MoveOp = { id: string; path: string; body: string };
const prefix = (user: number) => "mcm.pending-move." + user + ".";
export function loadPendingMove(
  storage: StorageAccess,
  user: number,
): MoveOp | null {
  const start = prefix(user);
  for (let i = 0; i < storage.length; i++) {
    const key = storage.key(i);
    if (!key?.startsWith(start)) continue;
    const { path, body } = JSON.parse(storage.getItem(key) ?? "{}");
    if (
      typeof body !== "string" ||
      !/^\/(?:move-batches(?:\/\d+\/renew)?|offers\/\d+\/(?:pickup|move-agree))$/.test(
        path,
      )
    )
      throw new Error("无法读取待核对的出清操作");
    return { id: key.slice(start.length), path, body };
  }
  return null;
}
export function saveMove(
  storage: StorageAccess,
  user: number,
  path: string,
  payload: unknown,
): MoveOp {
  if (loadPendingMove(storage, user)) throw new Error("请先核对上一项出清操作");
  const op = { id: crypto.randomUUID(), path, body: JSON.stringify(payload) };
  storage.setItem(
    prefix(user) + op.id,
    JSON.stringify({ path, body: op.body }),
  );
  return op;
}
export const forgetMove = (storage: StorageAccess, user: number, id: string) =>
  storage.removeItem(prefix(user) + id);
export const retryMove = (op: MoveOp) =>
  api<MoveReceipt>(op.path, {
    method: "POST",
    body: op.body,
    headers: { "X-Operation-Id": op.id },
  });
export async function recoverMove(op: MoveOp) {
  try {
    return await api<MoveReceipt>(
      "/move-operations/" + encodeURIComponent(op.id),
    );
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  }
}
export async function performMove(
  user: number,
  path: string,
  payload: unknown,
) {
  let op: MoveOp | null = null;
  try {
    op = saveMove(localStorage, user, path, payload);
    const receipt = await retryMove(op);
    forgetMove(localStorage, user, op.id);
    return receipt;
  } catch (e) {
    if (op && definitivePublishFailure(e))
      forgetMove(localStorage, user, op.id);
    else window.dispatchEvent(new Event("mcm.move-recovery"));
    throw e;
  }
}
