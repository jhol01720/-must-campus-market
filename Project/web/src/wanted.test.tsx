import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, it, expect, vi } from "vitest";
import { WantedPreview, WantedResponseRow } from "./Wanted";
import {
  newWantedDraft,
  publicFields,
  wantedPath,
  loadWantedOperation,
  rememberWantedOperation,
  submitWantedOperation,
  recoverWantedOperation,
  forgetWantedOperation,
} from "./wantedData";

const wish = {
  rule_id: 3,
  keywords: "网络教材",
  max_price: 999900,
  enabled: true,
};
afterEach(() => vi.unstubAllGlobals());

describe("公开求购", () => {
  it("previews only the chosen fields and exposes an enabled confirmation button", () => {
    const draft = newWantedDraft(wish);
    expect(draft.budget).toBe("");
    const body = publicFields(draft);
    expect(body).toEqual({ rule_id: 3, title: "网络教材" });
    const html = renderToStaticMarkup(
      <WantedPreview body={body} onBack={() => {}} onConfirm={() => {}} />,
    );
    expect(html).toContain("网络教材");
    expect(html).toContain("确认发布");
    expect(html).not.toMatch(/disabled|预算|9999/);
    const explicit = publicFields({
      ...draft,
      budget: "28.50",
      area: "both",
      condition: "无缺页",
    });
    expect(explicit).toEqual({
      ...body,
      budget_cents: 2850,
      area: "both",
      condition: "无缺页",
    });
    expect(
      renderToStaticMarkup(
        <WantedPreview
          body={explicit}
          onBack={() => {}}
          onConfirm={() => {}}
        />,
      ),
    ).toContain("28.50");
  });
  it("queries area and ownership before paging", () => {
    expect(wantedPath("macau", true, 15)).toBe(
      "/wanted?area=macau&mine=true&before=15",
    );
  });
  it("allows selection only by the owner of an open post and re-entry after closing", () => {
    const row = {
      id: 1,
      seller_id: 7,
      item_id: 8,
      title: "教材 A",
      offer_id: 0,
    };
    const render = (own: boolean, open: boolean, offer: number) =>
      renderToStaticMarkup(
        <WantedResponseRow
          response={{ ...row, offer_id: offer }}
          own={own}
          open={open}
          onChat={() => {}}
          onViewItem={() => {}}
        />,
      );
    expect(render(true, true, 0)).toContain("商品 #8");
    expect(render(true, true, 0)).toContain("查看商品");
    expect(render(true, true, 0)).toContain("继续聊");
    expect(render(false, true, 0)).not.toContain("继续聊");
    expect(render(true, false, 0)).not.toContain("继续聊");
    expect(render(false, false, 12)).toContain("继续聊");
  });
  it("stores one account's exact atomic item response and retries only with its original key", async () => {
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
    const payload = {
      item: { title: "网络教材", images: ["photo.jpg"], city: "zhuhai" },
    };
    const op = rememberWantedOperation(
      storage,
      7,
      "/wanted/10/responses",
      payload,
    );
    expect(loadWantedOperation(storage, 8)).toBeNull();
    expect(loadWantedOperation(storage, 7)).toEqual(op);
    expect(() =>
      rememberWantedOperation(storage, 7, "/wanted/10/close", {}),
    ).toThrow();
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json({}, { status: 404 }))
      .mockResolvedValueOnce(
        Response.json({ post_id: 10, response_id: 5, item_id: 8, offer_id: 0 }),
      );
    vi.stubGlobal("fetch", fetch);
    expect(await recoverWantedOperation(op)).toBeNull();
    await submitWantedOperation(loadWantedOperation(storage, 7)!);
    expect(fetch.mock.calls[0][0]).toBe("/api/wanted-operations/" + op.id);
    expect(fetch.mock.calls[1][0]).toBe("/api/wanted/10/responses");
    expect(fetch.mock.calls[1][1].headers.get("X-Operation-Id")).toBe(op.id);
    expect(fetch.mock.calls[1][1].body).toBe(JSON.stringify(payload));
    forgetWantedOperation(storage, 7, op.id);
    expect(loadWantedOperation(storage, 7)).toBeNull();
  });
});
