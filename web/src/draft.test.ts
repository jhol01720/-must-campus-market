import { describe, it, expect } from "vitest";
import { acceptDraft, mergeDraft } from "./draft";
import { bytes, cents } from "./api";
describe("photo draft races", () => {
  it("keeps manually edited and manually cleared fields", () => {
    expect(
      mergeDraft(
        { title: "我的名字", description: "" },
        { title: "AI", description: "AI描述" },
        { title: true, description: true },
      ),
    ).toEqual({ title: "我的名字", description: "" });
  });
  it("fills only untouched fields", () => {
    expect(
      mergeDraft(
        { title: "自己写的", description: "" },
        { title: "AI", description: "照片可见内容" },
        { title: true, description: false },
      ).description,
    ).toBe("照片可见内容");
  });
  it("rejects changed photo sets, switched drafts, and published drafts", () => {
    const current = { draftId: "A", version: 2 };
    expect(acceptDraft(current, { draftId: "A", version: 1 }, false)).toBe(
      false,
    );
    expect(acceptDraft(current, { draftId: "B", version: 2 }, false)).toBe(
      false,
    );
    expect(acceptDraft(current, current, true)).toBe(false);
    expect(acceptDraft(current, current, false)).toBe(true);
  });
  it("counts UTF-8 bytes and parses money without floating rounding", () => {
    expect(bytes("灯".repeat(21))).toBe(63);
    expect(cents("0.29")).toBe(29);
    expect(cents("99999.99")).toBe(9999999);
    expect(() => cents("1.001")).toThrow();
    expect(() => cents("0")).toThrow();
  });
});
