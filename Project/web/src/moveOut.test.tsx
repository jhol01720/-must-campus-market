import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProductCard } from "./ProductCard";
import { catalogPath } from "./marketViews";
import {
  batchItems,
  blankItem,
  saveMove,
  loadPendingMove,
  recoverMove,
  retryMove,
  renewalItems,
} from "./moveOut";
import { PickupEditor } from "./MovePickup";
import type { Item } from "./api";

const window = { start: "2030-02-01T08:00", end: "2030-02-01T12:00" };
const move = {
  scene: "zhuhai" as const,
  windows: [window],
  deadline: window.end,
  batch_id: 5,
  expired: true,
};
const item: Item = {
  state: 1,
  item_id: 1,
  title: "灯",
  description: "",
  price_cents: 2000,
  seller_id: 3,
  city: "zhuhai",
  images: [],
  move_out: move,
};
afterEach(() => vi.unstubAllGlobals());

describe("搬离出清", () => {
  it("rejects an otherwise complete listing without media", () => {
    expect(() => batchItems([{...blankItem(), title:"灯", amount:"20"}], "zhuhai")).toThrow(/照片或视频/);
  });
  it("retains per-item cities, all pricing modes and identifies each invalid row", () => {
    const lamp = { ...blankItem(), title: "灯", amount: "20", images:["lamp"],declarations:{lamp:"actual" as const} };
    const book = {
      ...blankItem(),
      title: "书",
      images:["book"],declarations:{book:"actual" as const},
      city: "macau_campus" as const,
      mode: "expected" as const,
      amount: "10",
      upper: "9",
      range: true,
    };
    expect(() => batchItems([lamp, book, blankItem()], "zhuhai")).toThrow(
      /第 2 件.*书.*金额[\s\S]*第 3 件.*名称/,
    );
    expect(
      batchItems([lamp, { ...book, upper: "15" }], "zhuhai"),
    ).toMatchObject([
      { city: "zhuhai", price_cents: 2000 },
      { city: "macau_campus", price_cents: 1000, price_max_cents: 1500 },
    ]);
  });
  it("filters by local date before pagination and keeps expired cards readable", () => {
    expect(
      catalogPath({
        scope: "public",
        city: "macau",
        before: 11,
        query: "",
        maxPrice: 0,
        pickupDate: "2030-02-01",
      }),
    ).toContain("pickup_date=2030-02-01");
    const html = renderToStaticMarkup(
      <ProductCard item={item} price="MOP 20" showCity />,
    );
    expect(html).toContain("取件时段已过，等卖家更新");
    expect(html).toContain("2030-02-01 08:00");
  });
  it("loads all seller pages and excludes unavailable or superseded rows from renewal", async () => {
    const read = vi
      .fn()
      .mockResolvedValueOnce({ items: [{ ...item, state: 2 }], next_before: 8 })
      .mockResolvedValueOnce({
        items: [
          item,
          { ...item, item_id: 2, move_out: { ...move, batch_id: 6 } },
        ],
        next_before: 0,
      });
    expect(await renewalItems(5, read)).toEqual([item]);
    expect(read.mock.calls).toEqual([[0], [8]]);
  });
  it("shows other participants the saved range and gives only buyers the editor", () => {
    const props = {
      move: { ...move, expired: false },
      pickup: { ...window, version: 2, batch_id: 5 },
      busy: false,
      onSave: async () => {},
    };
    const seller = renderToStaticMarkup(
      <PickupEditor {...props} buyer={false} />,
    );
    expect(seller).toContain("双方取件范围");
    expect(seller).toContain("已保存的共同取件时间");
    expect(seller).not.toContain("保存取件时段");
    expect(renderToStaticMarkup(<PickupEditor {...props} buyer />)).toContain(
      "保存取件时段",
    );
  });
  it("recovers uncertain writes by owner and reuses the exact saved payload only after a missing receipt", async () => {
    const map = new Map<string, string>();
    const storage = {
      get length() {
        return map.size;
      },
      key: (i: number) => Array.from(map.keys())[i] ?? null,
      getItem: (k: string) => map.get(k) ?? null,
      setItem: (k: string, v: string) => void map.set(k, v),
      removeItem: (k: string) => void map.delete(k),
    };
    const path = "/offers/9/move-agree";
    const payload = { batch_id: 5, version: 2 };
    const op = saveMove(storage, 4, path, payload);
    expect(loadPendingMove(storage, 5)).toBeNull();
    expect(loadPendingMove(storage, 4)).toEqual(op);
    expect(() => saveMove(storage, 4, path, { version: 3 })).toThrow();
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json({}, { status: 404 }))
      .mockResolvedValueOnce(Response.json({ trade_id: 22 }));
    vi.stubGlobal("fetch", fetch);
    expect(await recoverMove(op)).toBeNull();
    expect(await retryMove(op)).toMatchObject({ trade_id: 22 });
    expect(fetch.mock.calls[0][0]).toBe("/api/move-operations/" + op.id);
    expect(fetch.mock.calls[1][1].headers.get("X-Operation-Id")).toBe(op.id);
    expect(fetch.mock.calls[1][1].body).toBe(JSON.stringify(payload));
  });
});

import { BatchForm, RenewalPreview } from "./MoveBatch";
it("opens with one per-item editor and separately labeled schedule inputs", () => {
  const html = renderToStaticMarkup(
    <BatchForm userId={4} onCancel={() => {}} onSuccess={() => {}} />,
  );
  for (const label of [
    "取件地区",
    "单独设置取件截止时间",
    "时段 1 开始",
    "第 1 件物品",
    "再加一件",
    "发布整批",
    "物品所在地",
    "定价方式",
  ])
    expect(html).toContain(label);
  expect(html.indexOf("取件地区")).toBeLessThan(html.indexOf("第 1 件物品"));
  expect(html.match(/type="datetime-local"/g)).toHaveLength(2);
});
it("previews selected renewal rows with their actual item cities and shared deadline", () => {
  const html = renderToStaticMarkup(
    <RenewalPreview
      items={[item, { ...item, item_id: 2, title: "书", city: "macau_campus" }]}
      schedule={move}
    />,
  );
  for (const label of ["灯", "书", "珠海", "澳门校内", "2030-02-01 12:00"])
    expect(html).toContain(label);
});

import { overlapWindows, validateSchedule } from "./moveOut";
it("clips buyer availability to all seller windows and requires positive overlap", () => {
  const second = { start: "2030-02-01T14:00", end: "2030-02-01T16:00" };
  const range = { start: "2030-02-01T10:00", end: "2030-02-01T17:00" };
  expect(overlapWindows([window, second], range, second.end)).toEqual([
    { start: range.start, end: window.end },
    second,
  ]);
  expect(
    overlapWindows([window], { start: window.end, end: range.end }, range.end),
  ).toEqual([]);
  expect(() =>
    validateSchedule({ deadline: window.end, windows: [second] }),
  ).toThrow(/最晚取件时间/);
});
it("allows sellers to express first consent before the buyer saves a range", () => {
  const markup = renderToStaticMarkup(
    <PickupEditor
      move={{ ...move, expired: false }}
      pickup={{ batch_id: 5, start: null, end: null, version: 0 }}
      buyer={false}
      busy={false}
      onSave={async () => {}}
      confirm={(disabled) => <button disabled={disabled}>同意</button>}
    />,
  );
  expect(markup).toContain("<button>同意</button>");
});

import { FrozenPickup } from "./MovePickup";
it("shows private order terms with every frozen interval, and the public reservation after the cutoff", () => {
  const later = { start: "2030-02-02T11:00", end: "2030-02-02T14:00" };
  const html = renderToStaticMarkup(
    <FrozenPickup
      pickup={{ batch_id: 5, ...window, windows: [window, later] }}
    />,
  );
  expect(html).toContain("成交取件范围");
  expect(html).toContain("2030-02-02 14:00");
  const card = renderToStaticMarkup(
    <ProductCard item={{ ...item, state: 2 }} price="MOP 20" showCity />,
  );
  expect(card).toContain("已预留");
  expect(card).not.toContain("等卖家更新");
});

import { MoveInquiryButton } from "./MovePickup";
it("keeps an expired item's existing inquiry accessible and closes new inquiries until renewal", () => {
  const render = (expired: boolean, existing: boolean) =>
    renderToStaticMarkup(
      <MoveInquiryButton
        expired={expired}
        existing={existing}
        busy={false}
        onOpen={() => {}}
      />,
    );
  expect(render(true, false)).toContain("disabled");
  expect(render(true, true)).not.toContain("disabled");
  expect(render(false, false)).not.toContain("disabled");
});

it("picks the next usable interval, showing server seconds while keeping buyer input at minute precision", () => {
  const active = { start: "2030-02-01T14:00", end: "2030-02-01T18:00" };
  const html = renderToStaticMarkup(
    <PickupEditor
      move={{
        ...move,
        windows: [window, active],
        deadline: active.end,
        expired: false,
        as_of: "2030-02-01T17:59:59",
      }}
      pickup={{ batch_id: 5, start: null, end: null, version: 1 }}
      buyer
      busy={false}
      onSave={async () => {}}
    />,
  );
  expect(html).toContain("<p>拟取件时间</p>");
  expect(html).not.toContain("2030-02-01 08:00");
  expect(html).toContain("2030-02-01 17:59:59 至 2030-02-01 18:00");
  expect(html).toContain('value="2030-02-01T17:59"');
});
import { linkedItem } from "./marketViews";
it("accepts a durable item link by ID, rejects invalid or duplicate IDs and preserves unrelated parameters", () => {
  expect(linkedItem("?item=35&q=book")).toBe(35);
  for (const value of [
    "?item=0",
    "?item=hello",
    "?item=35&item=12",
    "?item=4294967296",
    "",
  ])
    expect(linkedItem(value)).toBeNull();
});
