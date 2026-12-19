import { MessageReferences, type OriginalMessage } from "./MessageReferences";
import { useState } from "react";
import { api, bytes, post } from "./api";

export type Agreement = {
  version: number;
  return_24h: boolean;
  promised_specs: string;
  defects: string;
};
export type Contact = {
  blocked_by_me: boolean;
  blocked_by_other: boolean;
  retry_after: number;
};

export function AgreementText({ value }: { value: Agreement }) {
  return (
    <dl>
      <dt>承诺规格与功能</dt>
      <dd>{value.promised_specs || "未另行约定"}</dd>
      <dt>已披露瑕疵</dt>
      <dd>{value.defects || "见原商品说明"}</dd>
      <dt>退货约定</dt>
      <dd>
        {value.return_24h
          ? "买家确认交接后 24 小时内可申请约定退货"
          : "双方未选定限时退货承诺"}
      </dd>
    </dl>
  );
}

export function AgreementEditor({
  base,
  value,
  editable,
  editing,
  onEditing,
  onRefresh,
}: {
  base: string;
  value: Agreement;
  editable: boolean;
  editing: boolean;
  onEditing: (state: boolean) => void;
  onRefresh: () => Promise<void>;
}) {
  const [expanded, setExpanded] = useState(false);
  const [draft, setDraft] = useState(value);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  function start() {
    setDraft(value);
    onEditing(true);
    setError("");
  }
  async function save() {
    if (busy) return;
    setBusy(true);
    try {
      await post(base + "/promise", {
        version: draft.version,
        promised_specs: draft.promised_specs,
        defects: draft.defects,
        return_24h: draft.return_24h,
      });
      await onRefresh();
      onEditing(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : "约定未保存");
      await onRefresh();
    } finally {
      setBusy(false);
    }
  }
  const stale = draft.version !== value.version;
  return (
    <section aria-label="成交约定" className="deal-price sheet-terms">
      <strong>成交约定</strong>
      <dl>
        <dt>功能</dt><dd>{value.promised_specs || "未另行约定"}</dd>
        <dt>瑕疵</dt><dd>{value.defects || "见原商品说明"}</dd>
        {value.return_24h && <><dt>退货</dt><dd>确认交接后 24 小时内可申请</dd></>}
      </dl>
      <button className="text-button terms-toggle" aria-expanded={expanded} disabled={editing}
        onClick={() => setExpanded(!expanded)}>{expanded ? "收起完整约定" : "查看完整约定"}<span aria-hidden="true">›</span></button>
      {expanded && <div className="terms-full"><strong>第 {value.version} 版</strong>
      <AgreementText value={value} />
      {editable &&
        (editing ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void save();
            }}
          >
            <label className="field">
              承诺规格与功能
              <input
                value={draft.promised_specs}
                onChange={(e) =>
                  setDraft({ ...draft, promised_specs: e.target.value })
                }
              />
            </label>
            <label className="field">
              已披露瑕疵
              <input
                value={draft.defects}
                onChange={(e) =>
                  setDraft({ ...draft, defects: e.target.value })
                }
              />
            </label>
            <label>
              <input
                type="checkbox"
                checked={draft.return_24h}
                onChange={(e) =>
                  setDraft({ ...draft, return_24h: e.target.checked })
                }
              />{" "}
              约定交接后 24 小时内可申请退货
            </label>
            <p>改过约定后，你和对方都要重新确认。</p>
            {stale && (
              <button type="button" onClick={start}>
                查看最新约定
              </button>
            )}
            <button
              className="secondary"
              disabled={
                busy ||
                stale ||
                bytes(draft.defects) > 255 ||
                bytes(draft.promised_specs) > 255
              }
            >
              保存成交约定
            </button>
            <button
              type="button"
              className="text-button"
              onClick={() => onEditing(false)}
            >
              收起
            </button>
          </form>
        ) : (
          <button className="text-button" onClick={start}>
            编辑成交约定
          </button>
        ))}</div>}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}

const stockNames: Record<number, string> = {
  1: "可出售",
  2: "已预留",
  3: "已售出",
  4: "已下架",
};
export function ContactControls({
  expanded,
  base,
  oid,
  originals,
  value,
  onRefresh,
}: {
  base: string;
  expanded: boolean;
  oid: number;
  originals: OriginalMessage[];
  value: Contact;
  onRefresh: () => Promise<void>;
}) {
  const [messageIds, setMessageIds] = useState<number[]>([]);
  const [fact, setFact] = useState("私聊骚扰");
  const [report, setReport] = useState(false);
  const [note, setNote] = useState("");
  const [block, setBlock] = useState(true);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [key, setKey] = useState(() => crypto.randomUUID());
  async function handle(action: "block" | "report" | "stock") {
    if (busy) return;
    setBusy(true);
    setMessage("");
    try {
      if (action === "block") {
        await post(base + "/contact", { blocked: !value.blocked_by_me });
      } else if (action === "report") {
        const receipt = await api<{ case_id: number }>("/incidents", {
          method: "POST",
          headers: { "X-Operation-Id": key },
          body: JSON.stringify({
            conversation_id: oid,
            fact_key: fact.trim(),
            message_ids: messageIds,
            note: note.trim(),
            block,
          }),
        });
        setMessage(
          "已收到举报 #" +
            receipt.case_id +
            "。管理员会核对聊天记录和材料。",
        );
        setReport(false);
        setNote("");
        setMessageIds([]);
        setKey(crypto.randomUUID());
      } else {
        const stock = await api<{ item_state: number }>(base + "/stock-check");
        setMessage("商品状态 · " + stockNames[stock.item_state]);
      }
      await onRefresh();
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "操作失败");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section aria-label="联系设置">
      {(value.blocked_by_me || value.blocked_by_other) && (
        <p role="status">已屏蔽双方的普通消息，可继续办理订单和售后。</p>
      )}
      {value.retry_after > 0 && (
        <p role="status">
          发送较频繁，再过 {value.retry_after} 秒可联系该同学。
        </p>
      )}
      <div hidden={!expanded}>
      <button
        className="text-button"
        disabled={busy}
        onClick={() => void handle("block")}
      >
        {value.blocked_by_me ? "解除屏蔽" : "屏蔽对方"}
      </button>
      <button className="text-button" onClick={() => setReport(!report)}>
        {report ? "收起举报" : "举报私聊骚扰"}
      </button>
      <button
        className="text-button"
        disabled={busy}
        onClick={() => void handle("stock")}
      >
        查看商品状态
      </button>
      {report && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void handle("report");
          }}
        >
          <MessageReferences
            messages={originals}
            selected={messageIds}
            onChange={(ids) => {
              setMessageIds(ids);
              setKey(crypto.randomUUID());
            }}
          />
          <label className="field">
            举报事项
            <input
              value={fact}
              onChange={(e) => {
                setFact(e.target.value);
                setKey(crypto.randomUUID());
              }}
            />
          </label>
          <label className="field">
            举报原话或事实
            <textarea
              value={note}
              onChange={(e) => {
                setNote(e.target.value);
                setKey(crypto.randomUUID());
              }}
            />
          </label>
          <label>
            <input
              type="checkbox"
              checked={block}
              onChange={(e) => {
                setBlock(e.target.checked);
                setKey(crypto.randomUUID());
              }}
            />{" "}
            同时屏蔽普通联系
          </label>
          <button
            disabled={
              busy ||
              !fact.trim() ||
              bytes(fact.trim()) > 96 ||
              !note.trim() ||
              bytes(note.trim()) > 512
            }
          >
            提交私聊举报
          </button>
        </form>
      )}
      {message && <p role="status">{message}</p>}
    </div>
    </section>
  );
}
