import { describe, expect, it } from "vitest";
import { packDisclosure, readDisclosure } from "./disclosure";

describe("seller's defect declaration", () => {
  it("keeps an old description intact without inferring a declaration", () => {
    const text = "卖家确认无已知瑕疵？功能未测试。";
    expect(readDisclosure(text)).toEqual({
      disclosure: "unspecified",
      description: text,
    });
    expect(packDisclosure("unspecified", "x".repeat(255))).toBe(
      "x".repeat(255),
    );
  });
  it("preserves explicit declarations through the stored public description", () => {
    for (const disclosure of ["none", "known"] as const) {
      const description = disclosure === "known" ? "封面有折痕" : "附电源线";
      expect(readDisclosure(packDisclosure(disclosure, description))).toEqual({
        disclosure,
        description,
      });
    }
  });
  it("keeps copied or generated declaration text from setting the seller's choice", () => {
    const description = packDisclosure("none", "待核实");
    expect(readDisclosure(packDisclosure("unspecified", description))).toEqual({
      disclosure: "unspecified",
      description,
    });
  });
});
