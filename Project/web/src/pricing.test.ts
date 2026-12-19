import { describe, expect, it } from "vitest";
import { priceLabel, publicationPrice } from "./pricing";

describe("public price preview and card", () => {
  it.each([
    ["fixed", "40", "", "MOP 40"],
    ["expected", "40", "", "期望 MOP 40"],
    ["expected", "35", "45", "期望 MOP 35–45"],
    ["expected", "40", "40", "期望 MOP 40"],
    ["unpriced", "", "", "暂未标价 · 聊聊价格"],
    ["fixed", "12.30", "", "MOP 12.30"],
  ] as const)("%s %s %s", (mode, low, high, label) => {
    expect(priceLabel(publicationPrice(mode, low, high || null))).toBe(label);
  });
  it("reports inverted and unfinished ranges", () => {
    expect(() => publicationPrice("expected", "45", "35")).toThrow(/下限.*上限/);
    expect(() => publicationPrice("expected", "35", "")).toThrow();
  });
});
