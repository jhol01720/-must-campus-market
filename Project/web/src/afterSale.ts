export type CaseRecord = {
  state: "none" | "open" | "proposed" | "agreed" | "resolved" | "review";
  version: number;
  requester_id: number;
  actor_id: number;
  note: string;
  decision?: string | null;
  confirmations: number;
  return_route?: "arrange_return" | "negotiate";
  return_request_id?: number;
  return_deadline?: number;
};
export type CaseAction =
  | "open"
  | "propose"
  | "agree"
  | "resolve"
  | "escalate"
  | "return";
export const caseLabels = {
  none: "尚无反馈",
  open: "待协商",
  proposed: "方案待对方同意",
  agreed: "双方已同意，接下来按方案处理",
  resolved: "已解决",
  review: "已申请介入",
};
export function allowedCaseActions(
  s: CaseRecord,
  userId: number,
  buyer: boolean,
): CaseAction[] {
  if (s.state === "none") return buyer ? ["open", "return"] : ["open"];
  const mayReturn = buyer && !s.return_request_id;
  if (s.state === "resolved") return mayReturn ? ["return"] : [];
  if (s.state === "review")
    return mayReturn ? ["propose", "return"] : ["propose"];
  const actions: CaseAction[] = [];
  if (s.state === "open" || s.state === "proposed") actions.push("propose");
  if (s.state === "proposed" && s.actor_id !== userId) actions.push("agree");
  if (
    ((s.state === "open" || s.state === "proposed") &&
      s.requester_id === userId) ||
    (s.state === "agreed" && !(s.confirmations & (buyer ? 2 : 1)))
  )
    actions.push("resolve");
  actions.push("escalate");
  if (mayReturn) actions.push("return");
  return actions;
}
