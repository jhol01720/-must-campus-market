import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";

it("labels a received review as a result and a release as an ended restriction", async () => {
  const { caseEventLabels } = await import("./IncidentEvidence");
  expect(caseEventLabels.review).toBe("复查结果");
  expect(caseEventLabels.release).toBe("限制解除");
  expect(caseEventLabels.reminder).toBe("待回应提醒");
});

it("shows the frozen promise alongside each side's attributed evidence and a case-scoped media link", async () => {
  const { IncidentEvidence } = await import("./IncidentEvidence");
  const html = renderToStaticMarkup(
    createElement(IncidentEvidence, {
      record: {
        case_id: 14,
        item_id: 12,
        trade_id: 9,
        buyer_id: 23,
        seller_id: 22,
        fact_key: "capacity",
        state: "claimed",
        version: 3,
        source_count: 1,
        assigned_to: 24,
        terms: {
          item: { title: "移动硬盘", description: "承诺 512 GB" },
          price_cents: 3800,
        },
        events: [
          {
            event_id: 1,
            version: 1,
            kind: "file",
            actor_id: 23,
            note: "A-17 实测 256 GB",
            media: ["abcdef"],
            messages: [{message_id:19,sender_id:22,text:"本件实测容量512 GB",created:null}],
          },
          {
            event_id: 2,
            version: 2,
            kind: "reply",
            actor_id: 22,
            note: "确认 A-17 是售出物品",
            media: [],
          },
        ],
      },
    }),
  );
  for (const expected of [
    "查看本案媒体核查",
    "承诺 512 GB",
    "MOP 38.00",
    "买家",
    "卖家",
    "A-17 实测 256 GB",
    "确认 A-17 是售出物品",
    "case_id=14",
    "本件实测容量512 GB",
    "原消息 #19",
  ])
    expect(html).toContain(expected);
});

it("labels a single-person review and preserves the original decision and its expiry", async () => {
  const { IncidentEvidence } = await import("./IncidentEvidence");
  const html = renderToStaticMarkup(
    createElement(IncidentEvidence, {
      record: {
        case_id: 2,
        trade_id: 1,
        item_id: 4,
        fact_key: "capacity",
        buyer_id: 23,
        seller_id: 22,
        state: "reviewed",
        version: 5,
        source_count: 1,
        assigned_to: 24,
        events: [
          {
            event_id: 3,
            version: 3,
            kind: "decide",
            actor_id: 24,
            note: "容量不符",
            media: [],
            action: "ban_publish",
            until: 2000000000,
            target_id: 22,
            evidence_ids: [1],
            basis: "商品信息须真实",
          },
          {
            event_id: 5,
            version: 5,
            kind: "review",
            actor_id: 24,
            note: "新材料已核实",
            media: [],
            action: "revoke",
            single_review: true,
          },
        ],
      },
    }),
  );
  for (const expected of [
    "限期禁止新发布",
    "商品信息须真实",
    "撤销",
    "单人复核",
    "容量不符",
    "新材料已核实",
    "到期",
  ])
    expect(html).toContain(expected);
});

it("preserves an uncertain operation's id across a remount and replaces a confirmed request", async () => {
  const { submitCaseWrite } = await import("./incidentWrite");
  const values = new Map<string, string>();
  const store = {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => values.set(key, value),
    removeItem: (key: string) => {
      values.delete(key);
    },
  };
  const ids: string[] = [];
  async function transport(_path: string, opts: RequestInit) {
    ids.push(new Headers(opts.headers).get("X-Operation-Id")!);
    if (ids.length === 1) throw new Error("response lost");
    return { case_id: 2 };
  }
  await expect(
    submitCaseWrite(store, 22, "/incidents", { fact_key: "容量" }, transport),
  ).rejects.toThrow();
  await submitCaseWrite(
    store,
    22,
    "/incidents",
    { fact_key: "容量" },
    transport,
  );
  await submitCaseWrite(
    store,
    22,
    "/incidents",
    { fact_key: "容量" },
    transport,
  );
  expect(ids[1]).toBe(ids[0]);
  expect(ids[2]).not.toBe(ids[0]);
});

it("distinguishes dispatched email, unread notice and actual fulfillment in the desk", async () => {
  const { IncidentEvidence } = await import("./IncidentEvidence");
  const html = renderToStaticMarkup(
    createElement(IncidentEvidence, {
      record: {
        case_id: 3,
        item_id: 2,
        trade_id: 1,
        buyer_id: 23,
        seller_id: 22,
        assigned_to: 24,
        source_count: 1,
        state: "decided",
        version: 2,
        fact_key: "容量",
        events: [
          {
            kind: "notify",
            event_id: 2,
            version: 2,
            actor_id: 24,
            note: "请查看",
            delivery: [{ recipient: 22, read_at: null, email_state: "sent" }],
          },
        ],
        after_sale: [
          {
            actor_id: 22,
            state: 3,
            confirmations: 1,
            version: 3,
            note: "线下退款",
            created: 1700000000,
          },
        ],
      },
    }),
  );
  for (const text of ["邮件已发送", "站内未读", "买家待确认", "卖家已确认"])
    expect(html).toContain(text);
});

it("shows the cited meeting snapshot only when the case response includes it", async () => {
  const {IncidentEvidence} = await import("./IncidentEvidence");
  const record = {case_id: 2, item_id: 4, trade_id: 1, buyer_id: 23, seller_id: 22, fact_key: "安全事项",
    state: "claimed", version: 2, source_count: 1, assigned_to: 24,
    events: [{event_id: 3, version: 1, kind: "handoff", actor_id: 23, note: "申请核验"}]};
  const authorized = {...record, handoff: {version: 2, area: 1, place: "图书馆南门",
    time: "2026-12-08T16:00", buyer_confirmed: 1, seller_confirmed: 0}};
  const view = renderToStaticMarkup(createElement(IncidentEvidence, {record: authorized}));
  for (const label of ["交接安全举报", "举报时的见面约定", "第 2 版", "澳门校内", "图书馆南门",
    "2026-12-08 16:00", "买家已确认", "卖家未确认"]) expect(view).toContain(label);
  expect(renderToStaticMarkup(createElement(IncidentEvidence, {record}))).not.toContain("举报时的见面约定");
});
