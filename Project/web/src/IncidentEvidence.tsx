import { useState } from "react";
import {MediaVerification,type FrozenCheck} from "./MediaVerification";
import {MediaPreview} from "./MediaPreview";
import { money } from "./api";

function CaseMediaCheck({mediaRef,caseId,frozen,staff}:{staff?:boolean;mediaRef:string;caseId:number;frozen?:FrozenCheck}) {
  const [open,setOpen] = useState(false);
  return <details onToggle={e=>setOpen(e.currentTarget.open)}>
    <summary>查看本案媒体核查</summary>
    {open && <MediaVerification staff={staff} mediaRef={mediaRef} caseId={caseId} frozen={frozen}/>}
  </details>;
}

export type IncidentRow = {
  case_id: number;
  conversation_id?:number;
  trade_id: number;
  item_id: number;
  buyer_id: number;
  seller_id: number;
  fact_key: string;
  state: string;
  version: number;
  source_count: number;
  assigned_to: number | null;
};
export type CaseEvent = {
  event_id: number;
  version: number;
  kind: string;
  actor_id: number;
  note: string;
  media?: string[];
  messages?: {message_id:number;sender_id:number;text:string;created:number|null}[];
  action?: string;
  until?: number;
  target_id?: number;
  evidence_ids?: number[];
  basis?: string;
  delivery?: {
    recipient: number;
    read_at: number | null;
    email_state: string | null;
  }[];
  replacement?: string;
  created?: number;
  single_review?: boolean;
};
export type Incident = IncidentRow & {
  contact_source_ids?: number[];
  handoff?: {
    version: number;
    area: number | null;
    place: string | null;
    time: string | null;
    buyer_confirmed: number | null;
    seller_confirmed: number | null;
  };
  waiting_for?: number;
  waiting?: number;
  terms?: {
    media_checks?:(FrozenCheck & {ref:string})[];
    agreement?: {
      version: number;
      promised_specs: string;
      defects: string;
      return_24h: boolean;
    } | null;
    item: { title: string; description: string; images?: string[] };
    price_cents: number;
    version?: number;
  };
  after_sale?: {
    version: number;
    state: number;
    confirmations: number;
    actor_id: number;
    note: string;
    created: number;
  }[];
  events: CaseEvent[];
};
export const states: Record<string, string> = {
  negotiating: "双方协商中",
  archived: "未达成一致，已归档",
  resolved: "协商已结束",
  queued: "排队待受理",
  claimed: "已认领",
  awaiting_evidence: "待补证",
  decided: "已作决定",
  appealed: "申诉中",
  reviewed: "复查完成",
};
export const outcomes: Record<string, string> = {
  none: "证据不足，维持现状",
  correct: "限期改正",
  unlist: "下架本条刊登",
  ban_publish: "限期禁止新发布",
  uphold: "维持决定",
  change: "变更决定",
  revoke: "撤销决定",
};
export const caseEventLabels: Record<string, string> = {
  open: "反馈问题", propose: "提出方案", agree: "同意方案", fulfill: "确认履行", return: "申请退货", resolve: "协商解决",
  file: "争议陈述",
  source: "新增来源",
  handoff: "交接安全举报",
  reply: "回应",
  evidence: "补充证据",
  request_evidence: "请求补证",
  claim: "认领",
  decide: "处理决定",
  appeal: "申诉",
  review: "复查结果",
  notify: "站内联系",
  release: "限制解除",
  expired: "限制到期",
  reminder: "待回应提醒",
  archive: "未达成一致，已归档",
  escalate: "已申请维护者介入",
};
const meetingAreas = ["", "澳门校内", "澳门校外", "珠海"];
const deliveryLabels: Record<string, string> = {
  queued: "邮件待发送",
  sending: "邮件发送中",
  sent: "邮件已发送",
  failed: "邮件失败，等待重试",
  unconfirmed: "邮件投递结果待核实",
};
export function caseDate(seconds: number) {
  return new Date(seconds * 1000).toLocaleString("zh-CN", {
    timeZone: "Asia/Macau",
    hour12: false,
  });
}
export function IncidentEvidence({ record,staff }: { record: Incident; staff?:boolean }) {
  const role = (id: number) =>
    id === record.seller_id
      ? "卖家"
      : id === record.buyer_id && id > 0
        ? "买家"
        : id === record.assigned_to
          ? "维护者"
          : "提交方";
  return (
    <section aria-label="案件核对">
      <h3>
        案件 #{record.case_id} · {states[record.state] ?? record.state}
      </h3>
      <p>
        {record.fact_key} · {record.source_count} 个独立来源
      </p>
      {record.state === "awaiting_evidence" && (
        <p>
          等待
          {role(
            record.waiting_for ||
              record.waiting ||
              record.events.filter((e) => e.kind === "request_evidence").at(-1)
                ?.target_id ||
              0,
          )}
          补证
        </p>
      )}
      {record.handoff && (
        <section>
          <h4>举报时的见面约定</h4>
          {record.handoff.area ? (
            <>
              <p>第 {record.handoff.version} 版 · {meetingAreas[record.handoff.area]} · {record.handoff.place}</p>
              <p>{record.handoff.time?.replace("T", " ")}（珠澳当地时间）</p>
              <p>买家{record.handoff.buyer_confirmed ? "已确认" : "未确认"} · 卖家{record.handoff.seller_confirmed ? "已确认" : "未确认"}</p>
            </>
          ) : <p>提交时尚未约定时间和地点。</p>}
        </section>
      )}
      <div className="incident-comparison">
        {record.terms?.item && (
          <section>
            <h4>成交时的承诺</h4>
            <strong>
              {record.terms.item.title} · MOP {money(record.terms.price_cents)}
            </strong>
            <p>{record.terms.item.description}</p>
            {record.terms.agreement && (
              <p>
                成交约定第 {record.terms.agreement.version} 版 · 规格{" "}
                {record.terms.agreement.promised_specs || "当时未另行填写"} ·
                已披露瑕疵 {record.terms.agreement.defects || "当时未另行填写"}
              </p>
            )}
            {record.terms.version != null && (
              <p>成交条款第 {record.terms.version} 版</p>
            )}
            {record.terms.item.images?.map((ref, i) => (
              <div key={ref} className="case-attachment">
                <MediaPreview mediaRef={ref} alt={"成交媒体 "+(i+1)} caseId={record.case_id}/>
                {record.terms?.media_checks?.find(r=>r.ref===ref) && <CaseMediaCheck staff={staff} mediaRef={ref} caseId={record.case_id} frozen={record.terms.media_checks.find(r=>r.ref===ref)}/>}
                <a href={"/api/media/"+ref+"/play?case_id="+record.case_id} target="_blank" rel="noreferrer">成交媒体 {i+1}</a>
              </div>
            ))}
          </section>
        )}
        <section>
          <h4>双方材料与处理记录</h4>
          <ol className="incident-events">
            {record.events.map((event) => (
              <li key={event.event_id}>
                <strong>
                  #{event.event_id} ·{" "}
                  {event.actor_id === 0 ? "系统" : role(event.actor_id)} ·{" "}
                  {caseEventLabels[event.kind] ?? event.kind}
                </strong>
                <p>{event.note}</p>
                {event.messages?.map(msg=><blockquote key={msg.message_id}>
                  <p>{msg.text}</p>
                  <small>原消息 #{msg.message_id} · {role(msg.sender_id)} #{msg.sender_id} · {msg.created===null ? "原记录未保存发送时间" : caseDate(msg.created)}</small>
                </blockquote>)}
                {event.action && outcomes[event.action] && (
                  <p>{outcomes[event.action]}</p>
                )}
                {event.basis && <p>依据 · {event.basis}</p>}
                {Boolean(event.target_id) && (
                  <p>
                    对象 · {role(event.target_id!)} #{event.target_id}
                  </p>
                )}
                {!!event.evidence_ids?.length && (
                  <p>采信记录 · {event.evidence_ids.join("、")}</p>
                )}
                {!!event.created && (
                  <small>记录时间 {caseDate(event.created)}</small>
                )}
                {!!event.until && (
                  <p>到期 {caseDate(event.until)}（珠澳时间）</p>
                )}
                {event.replacement && (
                  <p>变更后范围 · {outcomes[event.replacement]}</p>
                )}
                {event.delivery?.map((d) => (
                  <p key={d.recipient}>
                    <small>
                      {role(d.recipient)} #{d.recipient} ·{" "}
                      {deliveryLabels[d.email_state || "queued"]} ·{" "}
                      {d.read_at ? "站内已读" : "站内未读"}
                    </small>
                  </p>
                ))}
                {event.single_review && <p>单人复核</p>}
                {event.media?.map((ref, i) => (
                  <div className="case-attachment" key={ref}>
                    <MediaPreview mediaRef={ref} alt={"证据 "+(i+1)} caseId={record.case_id}/>
                    <CaseMediaCheck staff={staff} mediaRef={ref} caseId={record.case_id}/>
                    <a href={"/api/media/"+ref+"/play?case_id="+record.case_id} target="_blank" rel="noreferrer">
                      查看证据 {i+1}
                    </a>
                  </div>
                ))}
              </li>
            ))}
          </ol>
        </section>
      </div>
      {!!record.after_sale?.length && (
        <section>
          <h4>协商与实际履行</h4>
          <ol>
            {record.after_sale.map((r) => (
              <li key={r.version}>
                第 {r.version} 版 · {role(r.actor_id)} · {r.note}
                {r.state === 3 || r.confirmations > 0 ? (
                  <p>
                    卖家{r.confirmations & 1 ? "已确认" : "待确认"} · 买家
                    {r.confirmations & 2 ? "已确认" : "待确认"}
                  </p>
                ) : null}
              </li>
            ))}
          </ol>
        </section>
      )}
    </section>
  );
}
