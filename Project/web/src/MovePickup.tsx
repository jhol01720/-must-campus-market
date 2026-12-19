import { useEffect, useState } from "react";
import { api } from "./api";
import type { ReactNode } from "react";
import { expiredText, localTime, overlapWindows, showWindow } from "./moveOut";
import type { MoveOut, Pickup, Window } from "./moveOut";

export function PickupEditor({
  move,
  pickup,
  buyer,
  busy,
  onSave,
  confirm,
}: {
  move: MoveOut;
  pickup: Pickup;
  buyer: boolean;
  busy: boolean;
  onSave: (w: Window) => Promise<void>;
  confirm?: (disabled: boolean) => ReactNode;
}) {
  const windows = move.windows
    .map((w) => ({
      start: move.as_of && move.as_of > w.start ? move.as_of : w.start,
      end: w.end < move.deadline ? w.end : move.deadline,
    }))
    .filter((w) => w.start < w.end)
    .sort((a, b) => a.start.localeCompare(b.start));
  const presets = windows.map((w) => ({
    start: w.start.slice(0, 16),
    end: w.end.slice(0, 16),
  }));
  const saved =
    pickup.start && pickup.end
      ? { start: pickup.start, end: pickup.end }
      : null;
  const savedWindows = saved
    ? overlapWindows(windows, saved, move.deadline)
    : [];
  // Unedited defaults follow the authoritative clock when a seller window passes.
  const [edited, setDraft] = useState<Window | null>(null);
  const draft = edited ??
    (savedWindows.length ? saved : null) ??
    presets[0] ?? { start: "", end: "" };
  const index = presets.findIndex(
    (w) => w.start === draft.start && w.end === draft.end,
  );
  const proposed = overlapWindows(windows, draft, move.deadline);
  const unchanged = saved?.start === draft.start && saved?.end === draft.end;
  return (
    <section className="move-pickup" aria-label="私聊取件时段">
      <h3>双方取件范围</h3>
      {saved ? (
        <>
          <p>买家可到 · {showWindow(saved)}（澳门时间）</p>
          <p>
            {savedWindows.length
              ? "已保存的共同取件时间"
              : "已保存的取件范围已过，请买家重选时段。"}
          </p>
          <ul>
            {savedWindows.map((w, i) => (
              <li key={i}>{showWindow(w)}</li>
            ))}
          </ul>
        </>
      ) : (
        <p>等买家选择方便取件的时段。</p>
      )}
      {move.expired ? (
        <p>{expiredText}</p>
      ) : !windows.length ? (
        <p>本轮开放时段均已结束，等卖家更新。</p>
      ) : (
        <>
          {buyer && (
            <fieldset disabled={busy}>
              <label className="field">
                卖家开放时段
                <select
                  value={index}
                  onChange={(e) => {
                    const i = Number(e.target.value);
                    setDraft(presets[i]);
                  }}
                >
                  {index === -1 && (
                    <option value={-1} disabled>
                      自定义可到时间
                    </option>
                  )}
                  {windows.map((w, i) => (
                    <option key={i} value={i}>
                      {showWindow(w)}
                    </option>
                  ))}
                </select>
              </label>
              <div className="move-grid">
                {(["start", "end"] as const).map((key) => (
                  <label className="field" key={key}>
                    {key === "start"
                      ? "我能到达的最早时间"
                      : "我能到达的最晚时间"}
                    <input
                      type="datetime-local"
                      value={draft[key]}
                      onChange={(e) => {
                        setDraft({ ...draft, [key]: e.target.value });
                      }}
                    />
                  </label>
                ))}
              </div>
              <p className="muted">
                填上你能到的时间，就能看到双方都方便的时段。
              </p>
              {!unchanged && proposed.length > 0 && (
                <>
                  <p>拟取件时间</p>
                  <ul>
                    {proposed.map((w, i) => (
                      <li key={i}>{showWindow(w)}</li>
                    ))}
                  </ul>
                </>
              )}
              {!proposed.length && (
                <p role="alert">与卖家的开放时段没有交集，请调整可到时间。</p>
              )}
              <button
                className="secondary"
                disabled={!proposed.length || unchanged}
                onClick={() => void onSave(draft)}
              >
                保存取件时段
              </button>
            </fieldset>
          )}
          {confirm?.(
            (!!saved && !savedWindows.length) ||
              (buyer && (!saved || !unchanged)),
          )}
        </>
      )}
    </section>
  );
}

export function PublicSchedule({
  move,
  state,
}: {
  move: MoveOut;
  state: number;
}) {
  return (
    <section className="move-detail">
      <h3>开放取件时段</h3>
      {move.expired && state === 1 && <strong>{expiredText}</strong>}
      <ul>
        {move.windows.map((w, i) => (
          <li key={i}>{showWindow(w)}</li>
        ))}
      </ul>
      <p>最晚取件 · {localTime(move.deadline)}（澳门时间）</p>
    </section>
  );
}

export function MoveInquiryButton({
  expired,
  existing,
  busy,
  onOpen,
}: {
  expired: boolean;
  existing: boolean;
  busy: boolean;
  onOpen: () => void;
}) {
  const closed = expired && !existing;
  return (
    <button className="white-button" disabled={busy || closed} onClick={onOpen}>
      {closed ? "等卖家更新取件时段" : existing ? "继续与卖家聊天" : "联系卖家"}
    </button>
  );
}

export type OrderPickup = Window & { batch_id: number; windows?: Window[] };
export function FrozenPickup({ pickup }: { pickup: OrderPickup }) {
  return (
    <div>
      <strong>成交取件范围（澳门时间）</strong>
      <ul>
        {(pickup.windows?.length ? pickup.windows : [pickup]).map((w, i) => (
          <li key={i}>{showWindow(w)}</li>
        ))}
      </ul>
    </div>
  );
}
export function ChatOrderPickup({ tradeId }: { tradeId: number }) {
  const [pickup, setPickup] = useState<OrderPickup | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    api<{ pickup: OrderPickup }>("/trades/" + tradeId + "/terms")
      .then((result) => {
        if (active) {
          setPickup(result.pickup);
          setError("");
        }
      })
      .catch((e) => {
        if (active)
          setError(e instanceof Error ? e.message : "无法读取成交取件范围");
      });
    return () => {
      active = false;
    };
  }, [tradeId, attempt]);
  if (pickup) return <FrozenPickup pickup={pickup} />;
  return (
    <p role="status">
      {error || "正在读取成交取件范围…"}
      {error && (
        <button
          className="text-button"
          onClick={() => setAttempt((i) => i + 1)}
        >
          重新读取取件范围
        </button>
      )}
    </p>
  );
}
