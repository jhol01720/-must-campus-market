import { expect, it } from "vitest";
import { allowedCaseActions, type CaseRecord } from "./afterSale";
const proposed: CaseRecord = {
  state: "proposed",
  version: 2,
  actor_id: 4,
  requester_id: 7,
  note: "退回物品",
  confirmations: 0,
};
it("allows the other participant to agree and records each actual handover once", () => {
  expect(allowedCaseActions(proposed, 4, false)).not.toContain("agree");
  expect(allowedCaseActions(proposed, 7, true)).toContain("agree");
  const agreed = { ...proposed, state: "agreed" as const, confirmations: 1 };
  expect(allowedCaseActions(agreed, 4, false)).not.toContain("resolve");
  expect(allowedCaseActions(agreed, 7, true)).toContain("resolve");
  expect(
    allowedCaseActions({ ...proposed, state: "review" }, 4, false),
  ).toEqual(["propose"]);
  expect(allowedCaseActions(proposed, 7, true)).toContain("resolve");
  expect(
    allowedCaseActions(
      { ...agreed, state: "resolved", return_request_id: 1 },
      7,
      true,
    ),
  ).toEqual([]);
});

it("exposes the return request to the buyer when opening a case", () => {
  const fresh = { ...proposed, state: "none" as const };
  expect(allowedCaseActions(fresh, 7, true)).toContain("return");
  expect(allowedCaseActions(fresh, 4, false)).not.toContain("return");
});
