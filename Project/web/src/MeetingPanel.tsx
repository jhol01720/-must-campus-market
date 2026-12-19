import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { api, ApiError, bytes, post } from "./api";
import { SafetyReports } from "./SafetyReports";

const areas = {
  macau_campus: "澳门校内",
  macau_offcampus: "澳门校外",
  zhuhai: "珠海",
};
type Area = keyof typeof areas;
type Draft = { area: Area; place: string; time: string; version: number };
type Meeting = {
  version: number;
  area: Area | null;
  place: string;
  time: string;
  buyer_confirmed: boolean;
  seller_confirmed: boolean;
  changed_place: boolean;
  changed_time: boolean;
};
const campusPoint = "图书馆服务台";
const warning = "约在人多或有人值守的公共场所，先验货再付款。";
const localTime = (value: string) => value.replace("T", " ");

function agreementStatus(m: Meeting) {
  if (!m.version) return "尚未约定";
  if (m.buyer_confirmed && m.seller_confirmed) return "见面已约定";
  if (m.buyer_confirmed) return "等待卖家确认";
  if (m.seller_confirmed) return "等待买家确认";
  return "等待买家和卖家确认";
}

export function MeetingPanel({
  userId,
  tradeId,
  buyer,
  closed,
  children,
}: {
  userId: number;
  tradeId: number;
  buyer: boolean;
  closed?: "cancelled" | "completed";
  children?: ReactNode;
}) {
  const path = "/trades/" + tradeId + "/meeting";
  const [record, setRecord] = useState<Meeting | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [feedback, setFeedback] = useState("");
  const [loadError, setLoadError] = useState("");
  const [busy, setBusy] = useState(false);
  const sequence = useRef(0);
  const writing = useRef(false);
  const load = useCallback(async () => {
    const request = ++sequence.current;
    try {
      const result = await api<Meeting>(path);
      if (request === sequence.current) {
        setRecord(result);
        setLoadError("");
      }
    } catch (e) {
      if (request === sequence.current)
        setLoadError(e instanceof Error ? e.message : "读取约定失败");
    }
  }, [path]);
  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      if (!writing.current) await load();
      if (live && !closed) timer = setTimeout(poll, 2200);
    }
    void poll();
    return () => {
      live = false;
      ++sequence.current;
      clearTimeout(timer);
    };
  }, [load, closed]);

  function edit(onCampus = false) {
    if (!record) return;
    setPreview(null);
    setFeedback("");
    if (onCampus && draft) {
      setDraft({ ...draft, area: "macau_campus", place: campusPoint });
      return;
    }
    setDraft({
      version: record.version,
      area: onCampus ? "macau_campus" : (record.area ?? "macau_campus"),
      place: onCampus || !record.version ? campusPoint : record.place,
      time: record.time,
    });
  }
  async function submit(action: "set" | "confirm") {
    if (!record || writing.current || (action === "set" && !draft)) return;
    writing.current = true;
    ++sequence.current;
    setBusy(true);
    setFeedback("");
    try {
      const input =
        action === "set"
          ? { ...draft!, place: draft!.place.trim(), action }
          : { action, version: record.version };
      const current = await post<Meeting>(path, input);
      setRecord(current);
      setDraft(null);
      setPreview(null);
      setLoadError("");
    } catch (e) {
      if (e instanceof ApiError && e.code === 2005) {
        setDraft(null);
        setPreview(null);
        setFeedback("约定已更新，请核对最新地点和时间后再操作。");
      } else
        setFeedback(e instanceof Error ? e.message : "操作未确认，请刷新约定");
      await load();
    } finally {
      writing.current = false;
      setBusy(false);
    }
  }

  const changed =
    record &&
    [record.changed_place && "地点", record.changed_time && "时间"]
      .filter(Boolean)
      .join("、");
  const offCampus =
    (record?.area && record.area !== "macau_campus") ||
    (draft && draft.area !== "macau_campus");
  const termsText = record?.area
    ? [
        `订单 #${tradeId} · 见面约定第 ${record.version} 版`,
        areas[record.area] + " · " + record.place,
        localTime(record.time) + "（珠澳当地时间）",
      ].join("\n")
    : "";
  const shareText =
    record && termsText ? termsText + "\n" + agreementStatus(record) : "";
  const mine = buyer ? record?.buyer_confirmed : record?.seller_confirmed;
  const showingPreview = preview !== null && preview === shareText;
  function displayedStatus(m: Meeting) {
    if (!closed || !m.version) return agreementStatus(m);
    if (closed === "cancelled") return "交接已取消";
    return (
      "交接结束时：买家" +
      (m.buyer_confirmed ? "已确认" : "未确认") +
      "，卖家" +
      (m.seller_confirmed ? "已确认" : "未确认")
    );
  }
  return (
    <section className="meeting-panel" aria-label="见面交接">
      <h3>见面交接</h3>
      {loadError && (
        <p role="alert">
          {loadError}{" "}
          <button className="text-button" onClick={() => void load()}>
            刷新约定
          </button>
        </p>
      )}
      {record ? (
        <>
          <span className="mint-tag" role="status">{displayedStatus(record)}</span>
          {record.version>0 && <dl className="details"><dt>时间</dt><dd>{record.time?localTime(record.time):"待约定"}</dd>
            <dt>地点</dt><dd>{record.place||"待约定"}</dd><dt>取件方式</dt><dd>当面交接</dd></dl>}
          {record.version>1 && <p className="meta">已更新{changed || "见面约定"}，请核对时间和地点</p>}
          {!closed && (
            <>
              {offCampus && <p className="meeting-warning">{warning}</p>}
              {draft ? (
                <form
                  className="meeting-form"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void submit("set");
                  }}
                >
                  <label className="field">
                    交接区域
                    <select
                      value={draft.area}
                      onChange={(e) => {
                        const area = e.target.value as Area;
                        setDraft({
                          ...draft,
                          area,
                          place: area === "macau_campus" ? campusPoint : "",
                        });
                      }}
                    >
                      {Object.entries(areas).map(([key, label]) => (
                        <option key={key} value={key}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field">
                    具体地点
                    <input
                      required
                      value={draft.place}
                      onChange={(e) =>
                        setDraft({ ...draft, place: e.target.value })
                      }
                    />
                  </label>
                  <label className="field">
                    见面时间
                    <input
                      type="datetime-local"
                      required
                      value={draft.time}
                      onChange={(e) =>
                        setDraft({ ...draft, time: e.target.value })
                      }
                    />
                  </label>
                  {bytes(draft.place.trim()) > 255 && (
                    <p role="alert">地点太长了，请保留门牌或明显的地标。</p>
                  )}
                  {draft.version !== record.version && (
                    <p role="status">对方已改约，请重新核对后编辑。</p>
                  )}
                  <div className="actions">
                    {draft.version !== record.version ? (
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => edit()}
                      >
                        按最新约定编辑
                      </button>
                    ) : (
                      <button
                        className="primary"
                        disabled={
                          busy ||
                          !draft.place.trim() ||
                          bytes(draft.place.trim()) > 255 ||
                          !draft.time
                        }
                      >
                        提交约定
                      </button>
                    )}
                    <button
                      type="button"
                      className="text-button"
                      disabled={busy}
                      onClick={() => setDraft(null)}
                    >
                      放弃修改
                    </button>
                  </div>
                </form>
              ) : (
                <div className="actions">
                  {!!record.version &&
                    (mine ? (
                      <span>你已确认</span>
                    ) : (
                      <button key={"confirm-" + record.version} className="primary" disabled={busy}
                        onClick={() => void submit("confirm")}>确认时间和地点</button>
                    ))}
                  <button
                    className="secondary"
                    disabled={busy}
                    onClick={() => edit()}
                  >
                    {record.version ? "更换时间地点" : "提出见面约定"}
                  </button>
                </div>
              )}
              {offCampus && (
                <button
                  className="text-button"
                  disabled={busy}
                  onClick={() => edit(true)}
                >
                  改约校内
                </button>
              )}
              {!!record.version && (
                <button
                  className="text-button"
                  onClick={() => {
                    setPreview(showingPreview ? null : shareText);
                    setFeedback("");
                  }}
                >
                  复制约定
                </button>
              )}
              {preview !== null && !showingPreview && (
                <p role="status">约定已更新，请重新预览要复制的内容。</p>
              )}
              {showingPreview && (
                <div className="meeting-form">
                  <label className="field">
                    将复制的内容
                    <textarea rows={4} readOnly value={preview} />
                  </label>
                  <p>核对后复制，由你选择可信联系人。</p>
                  <button
                    className="secondary"
                    onClick={async () => {
                      try {
                        await navigator.clipboard.writeText(preview);
                        setFeedback("约定已复制");
                        setPreview(null);
                      } catch {
                        setFeedback("请选中上方内容并手动复制");
                      }
                    }}
                  >
                    确认复制
                  </button>
                </div>
              )}
            </>
          )}
        </>
      ) : (
        !loadError && <p role="status">正在读取见面约定…</p>
      )}
      {feedback && <p role="status">{feedback}</p>}
      <SafetyReports
        key={userId + "-" + tradeId}
        userId={userId}
        tradeId={tradeId}
        version={record?.version}
        evidence={termsText || "尚未约定"}
        closed={!!closed}
        refreshMeeting={load}
      />
      {children}
    </section>
  );
}
