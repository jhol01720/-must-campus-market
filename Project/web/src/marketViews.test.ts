import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  suggestedCategory,
  catalogPath,
  cityLabel,
  readCatalog,
  studentLoginMode,
  conversationAccess,
} from "./marketViews";
import { ApiError } from "./api";
import {
  definitivePublishFailure,
  loadPublication,
  rememberPublication,
  forgetPublication,
  submitPublication,
  recoverPublication,
} from "./publication";

const request = {
  city: "zhuhai" as const,
  scope: "available" as const,
  before: 45,
  query: "灯 书",
  maxPrice: 1999,
};
const item = {
  item_id: 42,
  seller_id: 2,
  price_cents: 1200,
  title: "书灯",
  description: "",
  images: [],
  state: 1,
  city: "zhuhai",
};
const fetchMock = vi.fn();
beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock.mockReset());
});

describe("catalog requests", () => {
  it("sends search, budget and city before applying the cursor", () => {
    const params = new URL(catalogPath(request), "https://local").searchParams;
    expect(Object.fromEntries(params)).toEqual({
      city: "zhuhai",
      scope: "available",
      before: "45",
      limit: "8",
      q: "灯 书",
      max_price: "1999",
    });
  });
  it("only uses the combined course endpoint in explicit course mode", async () => {
    fetchMock.mockResolvedValueOnce(
      Response.json({ detail: "missing" }, { status: 404 }),
    );
    await expect(readCatalog(request, 2, true)).rejects.toThrow();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    fetchMock.mockResolvedValueOnce(
      Response.json({
        items: [
          item,
          { ...item, item_id: 46 },
          { ...item, item_id: 41, city: "macau" },
        ],
      }),
    );
    expect((await readCatalog(request, 2, false)).items).toEqual([item]);
    expect(fetchMock.mock.calls.at(-1)?.[0]).toBe("/api/market?pricing=all");
  });
  it("includes only available and reserved items in the public course catalog", async () => {
    const reserved = { ...item, item_id: 43, state: 2 };
    fetchMock.mockResolvedValueOnce(Response.json({
      items: [item, reserved, { ...item, state: 3 }, { ...item, state: 4 }],
    }));
    const page = await readCatalog({ ...request, scope: "public" }, 3, false);
    expect(page.items).toEqual([reserved, item]);
  });
  it("labels public locations including old and missing locations", () => {
    expect([undefined, null, "unspecified", "macau", "macau_campus", "macau_offcampus", "zhuhai"]
      .map(cityLabel)).toEqual(["地点待补", "地点待补", "地点待补", "澳门", "澳门校内", "澳门校外", "珠海"]);
  });
  it("requires an explicit authentication mode", () => {
    expect(studentLoginMode({ student_login: true })).toBe(true);
    expect(studentLoginMode({ student_login: false })).toBe(false);
    expect(() => studentLoginMode({})).toThrow();
  });
});

describe("private deal access", () => {
  it("keeps the completed conversation open and freezes negotiation", () => {
    expect(conversationAccess(2, 3)).toEqual({
      canSend: true,
      canNegotiate: false,
    });
    expect(conversationAccess(2, 4)).toEqual({
      canSend: false,
      canNegotiate: false,
    });
    expect(conversationAccess(1, 0)).toEqual({
      canSend: true,
      canNegotiate: true,
    });
  });
});

describe("publication receipts", () => {
  it("unlocks the draft after a business rejection and preserves an uncertain intent", () => {
    for (const status of [400, 403, 404, 409, 413, 422, 429])
      expect(definitivePublishFailure(new ApiError("已拒绝", status))).toBe(
        true,
      );
    for (const e of [
      new ApiError("连接已结束", 401),
      new ApiError("连接中断", 503, true),
      new ApiError("结果未确认", 409, true),
    ])
      expect(definitivePublishFailure(e)).toBe(false);
  });
  it("recovers one exact body and operation across logins of the same account", async () => {
    const values = new Map<string, string>();
    const store = {
      get length() {
        return values.size;
      },
      key: (index: number) => Array.from(values.keys())[index] ?? null,
      getItem: (k: string) => values.get(k) ?? null,
      setItem: (k: string, v: string) => void values.set(k, v),
      removeItem: (k: string) => void values.delete(k),
    };
    const op = rememberPublication(store, 2, {
      title: "书",
      description: "第3版",
      price_cents: 2900,
      images: [],
      city: "macau",
    });
    expect(loadPublication(store, 3)).toBeNull();
    expect(loadPublication(store, 2)).toEqual(op);
    fetchMock.mockResolvedValueOnce(
      Response.json({ detail: "unknown" }, { status: 404 }),
    );
    expect(await recoverPublication(op)).toBeNull();
    expect(fetchMock.mock.calls[0][0]).toBe("/api/publications/" + op.id);
    fetchMock.mockResolvedValueOnce(Response.json(item));
    await submitPublication(loadPublication(store, 2)!);
    expect(fetchMock.mock.calls[1][1].headers.get("X-Operation-Id")).toBe(
      op.id,
    );
    expect(fetchMock.mock.calls[1][1].body).toBe(op.body);
    forgetPublication(store, 2, op.id);
    expect(loadPublication(store, 2)).toBeNull();
  });
});

it("只对含义明确的物品名称建议分类", () => {
  expect(suggestedCategory("宿舍台灯")).toBe("electric");
  expect(suggestedCategory("二手耳机")).toBe("digital");
  expect(suggestedCategory("书包和课本")).toBeUndefined();
  expect(suggestedCategory("便宜出")).toBeUndefined();
});
