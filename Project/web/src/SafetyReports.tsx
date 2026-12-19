import { useRef, useState } from "react";
import { api, ApiError, bytes } from "./api";

type Receipt = {
  report_id: number;
  trade_id: number;
  version: number;
  reason: string;
  status: "queued" | "assigned" | "answered";
  decision: string | null;
};
const labels = { queued: "待受理", assigned: "已认领", answered: "已回复" };
type ReportDraft = {
  version: number;
  evidence: string;
  reason: string;
};
type PendingReport = ReportDraft & {
  nonce: string;
  userId: number;
  tradeId: number;
};

function readPending(
  key: string,
  userId: number,
  tradeId: number,
): PendingReport | null {
  const raw = sessionStorage.getItem(key);
  if (!raw) return null;
  let saved;
  try {
    saved = JSON.parse(raw);
  } catch {
    return null;
  }
  if (
    !saved ||
    saved.userId !== userId ||
    saved.tradeId !== tradeId ||
    !Number.isInteger(saved.version) ||
    saved.version < 0 ||
    saved.version > 0xffffffff ||
    typeof saved.nonce !== "string" ||
    !/^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(saved.nonce) ||
    typeof saved.reason !== "string" ||
    !saved.reason ||
    saved.reason !== saved.reason.trim() ||
    bytes(saved.reason) > 255 ||
    typeof saved.evidence !== "string" ||
    !saved.evidence.trim() ||
    bytes(saved.evidence) > 1024
  )
    return null;
  return saved;
}

function matchesReport(receipt: Receipt, operation: PendingReport) {
  return (
    receipt?.trade_id === operation.tradeId &&
    receipt.version === operation.version &&
    receipt.reason === operation.reason &&
    Number.isInteger(receipt.report_id) &&
    receipt.report_id > 0
  );
}

function mergeReceipts(current: Receipt[] | null, updates: Receipt[]) {
  const byId = new Map(
    (current ?? []).map((receipt) => [receipt.report_id, receipt]),
  );
  for (const receipt of updates) byId.set(receipt.report_id, receipt);
  return Array.from(byId.values()).sort((a, b) => b.report_id - a.report_id);
}

export function SafetyReports({
  userId,
  tradeId,
  version,
  evidence,
  closed,
  refreshMeeting,
}: {
  userId: number;
  tradeId: number;
  version?: number;
  evidence: string;
  closed: boolean;
  refreshMeeting: () => Promise<void>;
}) {
  const path = "/trades/" + tradeId + "/safety-reports";
  const key = `mcm.pending-safety-report.${userId}.${tradeId}`;
  const [pending, setPending] = useState<PendingReport | null>(() => {
    try {
      return readPending(key, userId, tradeId);
    } catch {
      return null;
    }
  });
  const [editing, setDraft] = useState<ReportDraft | null>(null);
  const draft = pending ?? editing;
  const [receipts, setReceipts] = useState<Receipt[] | null>(null);
  const [cursor, setCursor] = useState(0);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const working = useRef(false);
  function forget(operation: PendingReport) {
    try {
      if (readPending(key, userId, tradeId)?.nonce === operation.nonce)
        sessionStorage.removeItem(key);
    } catch {
      setMessage("浏览器无法清除已核对的举报记录，请恢复标签页存储后重试。");
      return;
    }
    setPending(null);
  }
  async function run(action: "send" | "read" | "more") {
    if (working.current) return;
    working.current = true;
    setBusy(true);
    setMessage("");
    let operation = pending;
    try {
      if (action === "send") {
        if (!operation) {
          if (!editing || closed || editing.version !== version) return;
          const reason = editing.reason.trim();
          if (!reason || bytes(reason) > 255) return;
          // Write before dispatch so a reload during fetch can replay the exact intent.
          try {
            const existing = readPending(key, userId, tradeId);
            if (existing) {
              setPending(existing);
              setDraft(null);
              return;
            }
            operation = {
              ...editing,
              reason,
              userId,
              tradeId,
              nonce: crypto.randomUUID(),
            };
            sessionStorage.setItem(key, JSON.stringify(operation));
          } catch {
            setMessage("浏览器没能保存这次举报。请允许网站保存数据后再提交。");
            return;
          }
          setPending(operation);
          setDraft(null);
        }
        const receipt = await api<Receipt>(path, {
          method: "POST",
          headers: { "X-Operation-Id": operation.nonce },
          body: JSON.stringify({
            version: operation.version,
            reason: operation.reason,
          }),
        });
        if (!matchesReport(receipt, operation))
          throw new Error("查到的举报记录与本次内容不符，请稍后再查看。");
        setReceipts((old) => mergeReceipts(old, [receipt]));
        forget(operation);
      } else {
        const result = await api<{ reports: Receipt[]; next_before: number }>(
          path + (action === "more" ? "?before=" + cursor : ""),
        );
        setReceipts((old) =>
          action === "more"
            ? mergeReceipts(old, result.reports)
            : result.reports,
        );
        setCursor(result.next_before);
        // The server stores one fact per (actor, trade, version, reason).
        if (pending && result.reports.some((r) => matchesReport(r, pending)))
          forget(pending);
      }
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "举报操作未确认");
      if (
        action === "send" &&
        operation &&
        e instanceof ApiError &&
        !e.uncertain &&
        e.status >= 400 &&
        e.status < 500 &&
        ![401, 408, 429].includes(e.status)
      ) {
        forget(operation);
        if (!closed) setDraft(operation);
        if (e.code === 2005 && !closed) {
          await refreshMeeting();
          setMessage("约定已更新，请核对最新约定后再提交举报。");
        }
      }
    } finally {
      working.current = false;
      setBusy(false);
    }
  }
  return (
    <div className="meeting-reports">
      <div className="actions">
        {!closed && !draft && (
          <button
            className="text-button"
            disabled={busy || version === undefined}
            onClick={() => {
              setDraft({
                version: version!,
                evidence,
                reason: "",
              });
              setMessage("");
            }}
          >
            举报
          </button>
        )}
        <button
          className="text-button"
          disabled={busy}
          onClick={() => void run("read")}
        >
          查看举报进度
        </button>
      </div>
      {pending && (
        <p role="status">还不能确定举报是否提交成功。先查看举报进度，没查到时可以重试。</p>
      )}
      {draft && (
        <form
          className="meeting-form"
          onSubmit={(e) => {
            e.preventDefault();
            void run("send");
          }}
        >
          <strong>引用本单约定</strong>
          <p className="description">{draft.evidence}</p>
          <p>系统会同时记录提交时双方各自的确认状态。</p>
          <label className="field">
            具体原因
            <input
              required
              value={draft.reason}
              disabled={busy || !!pending}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  reason: e.target.value,
                })
              }
            />
          </label>
          {!closed && <p>提交后由维护者受理。你仍可继续交接或另行取消。</p>}
          {bytes(draft.reason.trim()) > 255 && (
            <p role="alert">原因太长了，请简要说明发生了什么。</p>
          )}
          <div className="actions">
            {draft.version !== version && !pending ? (
              <button
                className="secondary"
                type="button"
                disabled={busy || version === undefined}
                onClick={() =>
                  setDraft({
                    ...draft,
                    version: version!,
                    evidence,
                  })
                }
              >
                引用最新约定
              </button>
            ) : (
              <button
                className="secondary"
                disabled={
                  busy ||
                  !draft.reason.trim() ||
                  bytes(draft.reason.trim()) > 255
                }
              >
                {pending ? "重新提交举报" : "提交举报"}
              </button>
            )}
            {!pending && (
              <button
                className="text-button"
                type="button"
                disabled={busy}
                onClick={() => setDraft(null)}
              >
                收起举报
              </button>
            )}
          </div>
        </form>
      )}
      {receipts && (
        <div aria-live="polite">
          {receipts.length === 0 && <p>你还没有举报过这笔交易</p>}
          {receipts.map((r) => (
            <div key={r.report_id}>
              <strong>
                举报 #{r.report_id} · {labels[r.status]}
              </strong>
              <p>
                {r.version ? "约定第 " + r.version + " 版" : "提交时尚未约定"} ·{" "}
                {r.reason}
              </p>
              {r.decision && <p>{r.decision}</p>}
            </div>
          ))}
          {cursor > 0 && (
            <button
              className="text-button"
              disabled={busy}
              onClick={() => void run("more")}
            >
              更早的举报
            </button>
          )}
        </div>
      )}
      {message && (
        <p className="error" role="alert">
          {message}
        </p>
      )}
    </div>
  );
}
