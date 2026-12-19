import { MessageReferences, type OriginalMessage } from "./MessageReferences";
import { useCallback, useEffect, useState } from "react";
import { api, bytes } from "./api";
import { IncidentEvidence, caseEventLabels, outcomes, states } from "./IncidentEvidence";
import type { Incident, IncidentRow } from "./IncidentEvidence";
import { submitCaseWrite } from "./incidentWrite";
import { discardMedia, mediaTypes, uploadMedia } from "./MediaPreview";

type Attachment = { ref: string; kind: string };
type Scope = { trade_id: number } | { item_id: number };
const errorText = (e: unknown) =>
  e instanceof Error ? e.message : "案件操作未确认";
export const actionLabels: Record<string, string> = {
  reply: "回应争议",
  evidence: "补充证据",
  appeal: "提出申诉",
  request_evidence: "要求补证",
  notify: "发送案件通知",
  decide: "作出决定",
  review: "复查申诉",
  file: "提交争议",
};
function EvidencePicker({
  thread,
  refs,
  messages,
  setMessages,
  onChange,
  busy,
}: {
  thread: number;
  refs: string[];
  messages:number[];
  setMessages:(ids:number[])=>void;
  onChange: (s: string[]) => void;
  busy: boolean;
}) {
  const [originals,setOriginals]=useState<OriginalMessage[]>([]);
  const [files, setFiles] = useState<Attachment[]>([]);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    let after = 0;
    const collected: Attachment[] = [];
    const lines:OriginalMessage[]=[];
    for (;;) {
      const page = await api<{
        messages: (OriginalMessage & {attachment?:Attachment})[];
        more: boolean;
      }>("/offers/" + thread + "/conversation?after=" + after);
      for (const msg of page.messages)
        if (msg.attachment) collected.push(msg.attachment);
        else lines.push(msg);
      if (!page.more) break;
      const last = page.messages.at(-1);
      if (!last || last.id <= after) throw new Error("对话分页中断，请重试");
      after = last.id;
    }
    setOriginals(lines);
    setFiles(collected);
    setError("");
  }, [thread]);
  useEffect(() => {
    void load().catch((e) => setError(errorText(e)));
  }, [load]);
  return (
    <>
    <MessageReferences messages={originals} selected={messages} onChange={setMessages}/>
    <fieldset disabled={busy}>
      <legend>引用原对话附件</legend>
      {files.map((f, i) => (
        <label className="case-pick" key={f.ref}>
          <input
            type="checkbox"
            checked={refs.includes(f.ref)}
            disabled={!refs.includes(f.ref) && refs.length >= 3}
            onChange={(e) =>
              onChange(
                e.target.checked
                  ? [...refs, f.ref]
                  : refs.filter((ref) => ref !== f.ref),
              )
            }
          />
          {f.kind === "video" ? "视频" : "照片"} {i + 1}
          <img src={"/api/media/" + f.ref + "/poster"} alt="附件预览" />
        </label>
      ))}
      <button
        className="text-button"
        type="button"
        onClick={() => void load().catch((e) => setError(errorText(e)))}
      >
        刷新可引用附件
      </button>
      {error && <p role="alert">{error}</p>}
    </fieldset></>
  );
}

function ActionForm({
  userId,
  scope,
  record,
  staff,
  thread,
  onSaved,
}: {
  userId: number;
  scope?: Scope;
  record?: Incident;
  staff?: boolean;
  thread?: number;
  onSaved: (id: number) => Promise<void>;
}) {
  const available = !record
    ? ["file"]
    : staff
      ? record.state === "appealed"
        ? ["review", "request_evidence", "notify"]
        : ["decided", "reviewed"].includes(record.state)
          ? ["notify"]
          : ["request_evidence", "notify", "decide"]
      : [
          "reply",
          "evidence",
          ...(["decided", "reviewed"].includes(record.state) ? ["appeal"] : []),
        ];
  const [messageIds,setMessageIds]=useState<number[]>([]);
  const [newFiles, setNewFiles] = useState<{ ref: string; name: string }[]>([]);
  const [action, setAction] = useState(available[0]);
  const [fact, setFact] = useState(""),
    [note, setNote] = useState(""),
    [refs, setRefs] = useState<string[]>([]);
  const [selected, setSelected] = useState<number[]>([]),
    [basis, setBasis] = useState("");
  const [outcome, setOutcome] = useState(available[0] === "review" ? "uphold" : "none"),
    [replacement, setReplacement] = useState("correct");
  const [hours, setHours] = useState("24"),
    [target, setTarget] = useState(record?.seller_id ?? 0);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const decision = action === "decide" || action === "review";
  const effective =
    action === "review" && outcome === "change" ? replacement : outcome;
  const timed =
    decision && ["correct", "unlist", "ban_publish"].includes(effective);
  const changeAction = (a: string) => {
    setAction(a);
    if (record && a !== "request_evidence" && a !== "notify" &&
        target !== record.seller_id && target !== record.buyer_id) {
      setTarget(record.seller_id);
    }
    setOutcome(a === "review" ? "uphold" : "none");
    setError("");
  };
  async function submit() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      if (
        bytes(note.trim()) > 512 ||
        bytes(basis.trim()) > 512 ||
        bytes(fact.trim()) > 96
      )
        throw new Error("请缩短事实标题、陈述或依据后再提交");
      const body = record
        ? {
            action,
            version: record.version,
            note: note.trim(),
            media: refs,
            ...(messageIds.length ? {message_ids:messageIds} : {}),
            ...(decision
              ? { outcome, basis: basis.trim(), evidence_ids: selected }
              : {}),
            ...(outcome === "change" ? { replacement } : {}),
            ...(["request_evidence", "notify"].includes(action) || decision
              ? { target_id: target }
              : {}),
            ...(timed ? { duration_seconds: Number(hours) * 3600 } : {}),
          }
        : { ...scope, fact_key: fact.trim() || Array.from(note.trim()).slice(0,24).join(""), note: note.trim(), media: refs, ...(messageIds.length ? {message_ids:messageIds} : {}) };
      const result = await submitCaseWrite(
        sessionStorage,
        userId,
        record ? "/incidents/" + record.case_id + "/actions" : "/incidents",
        body,
      );
      await onSaved(result.case_id);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <form
      className="incident-form"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      {record && (
        <label className="field">
          案件操作
          <select value={action} onChange={(e) => changeAction(e.target.value)}>
            {available.map((a) => (
              <option key={a} value={a}>
                {actionLabels[a]}
              </option>
            ))}
          </select>
        </label>
      )}
      <label className="field">
        {!record?"具体情况":decision?"处理理由":"陈述与回应"}
        <textarea
          required
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
      </label>
      <details className="report-evidence" open={record?true:undefined}><summary>补充举证</summary>
      {!record && <label className="field">简单说说发生了什么（选填）<input value={fact} onChange={e=>setFact(e.target.value)}/></label>}
      {thread && !staff && (
        <EvidencePicker thread={thread} refs={refs} onChange={setRefs} messages={messageIds} setMessages={setMessageIds} busy={busy} />
      )}
      {!staff && (
        <>
          <label className="field">
            附上新材料
            <input
              type="file"
              accept={mediaTypes}
              disabled={busy || refs.length >= 3}
              onChange={async (e) => {
                const file = e.currentTarget.files?.[0];
                if (!file) return;
                e.currentTarget.value = "";
                setBusy(true);
                try {
                  const uploaded = await uploadMedia(file);
                  setRefs((old) => [...old, uploaded.ref]);
                  setNewFiles((old) => [...old, { ref: uploaded.ref, name: file.name }]);
                  setError("");
                } catch (reason) {
                  setError(errorText(reason));
                } finally {
                  setBusy(false);
                }
              }}
            />
          </label>
          {newFiles.map(file => <div key={file.ref}>
            {file.name} <button type="button" className="text-button" disabled={busy}
              aria-label={"移除 " + file.name} onClick={() => {
                setRefs(old => old.filter(ref => ref !== file.ref));
                setNewFiles(old => old.filter(item => item.ref !== file.ref));
                void discardMedia(file.ref);
              }}>移除</button>
          </div>)}
          {refs.length > 0 && <span>已选 {refs.length} 项材料</span>}
        </>
      )}
      </details>
      {staff && record && (
        <label className="field">
          处理或通知对象
          <select
            value={target}
            onChange={(e) => setTarget(Number(e.target.value))}
          >
            <option value={record.seller_id}>卖家 #{record.seller_id}</option>
            {!!record.buyer_id && (
              <option value={record.buyer_id}>买家 #{record.buyer_id}</option>
            )}
            {(action === "request_evidence" || action === "notify") &&
              record.contact_source_ids?.map(id => (
                <option key={id} value={id}>举报来源 #{id}</option>
              ))}
          </select>
        </label>
      )}
      {decision && record && (
        <>
          <label className="field">
            处理范围
            <select
              value={outcome}
              onChange={(e) => setOutcome(e.target.value)}
            >
              {(action === "review"
                ? ["uphold", "change", "revoke"]
                : ["none", "correct", "unlist", "ban_publish"]
              ).map((o) => (
                <option key={o} value={o}>
                  {outcomes[o]}
                </option>
              ))}
            </select>
          </label>
          {action === "review" && outcome === "change" && (
            <label className="field">
              新的范围
              <select
                value={replacement}
                onChange={(e) => setReplacement(e.target.value)}
              >
                {["none", "correct", "unlist", "ban_publish"].map((o) => (
                  <option key={o} value={o}>
                    {outcomes[o]}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label className="field">
            规则依据
            <input
              required
              value={basis}
              onChange={(e) => setBasis(e.target.value)}
            />
          </label>
          {timed && (
            <label className="field">
              有效时长（小时）
              <input
                required
                type="number"
                min="1"
                step="1"
                value={hours}
                onChange={(e) => setHours(e.target.value)}
              />
            </label>
          )}
          <fieldset>
            <legend>采信的证据记录</legend>
            {record.events
              .filter((ev) => ev.note || ev.media?.length)
              .map((ev) => (
                <label key={ev.event_id} className="case-pick">
                  <input
                    type="checkbox"
                    checked={selected.includes(ev.event_id)}
                    onChange={(e) =>
                      setSelected(
                        e.target.checked
                          ? [...selected, ev.event_id]
                          : selected.filter((id) => id !== ev.event_id),
                      )
                    }
                  />
                  #{ev.event_id} {ev.note}
                </label>
              ))}
          </fieldset>
        </>
      )}
      <button className="white-button" disabled={busy}>
        {record?actionLabels[action]:"提交举报"}
      </button>
      {error && <p role="alert">{error}</p>}
    </form>
  );
}

export function IncidentDetail({
  id,
  userId,
  staff = false,
  thread,
  onChange,
}: {
  id: number;
  userId: number;
  staff?: boolean;
  thread?: number;
  onChange?: () => void;
}) {
  const [record, setRecord] = useState<Incident | null>(null),
    [error, setError] = useState("");
  const read = useCallback(async () => {
    const current = await api<Incident>("/incidents/" + id);
    setRecord(current);
    setError("");
  }, [id]);
  useEffect(() => {
    void read().catch((e) => setError(errorText(e)));
  }, [read]);
  return (
    <section className="incident-detail">
      {record && (
        <>
          <IncidentEvidence record={record} staff={staff} />
          <ActionForm
            key={id + "-" + record.version}
            userId={userId}
            record={record}
            staff={staff}
            thread={thread || (staff ? undefined : record.conversation_id)}
            onSaved={async () => {
              await read();
              onChange?.();
            }}
          />
          {!staff && !!record.trade_id && (
            <a download href={"/api/incidents/" + id + "/export.zip"}>
              导出本单证据
            </a>
          )}
        </>
      )}
      <button
        className="text-button"
        onClick={() => void read().catch((e) => setError(errorText(e)))}
      >
        刷新案件记录
      </button>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}

export function IncidentPanel({
  userId,
  scope,
  thread,
  initialFiling=false,
}: {
  userId: number;
  scope: Scope;
  thread?: number;
  initialFiling?:boolean;
}) {
  const [rows, setRows] = useState<IncidentRow[]>([]),
    [open, setOpen] = useState<number | null>(null);
  const [filing, setFiling] = useState(initialFiling),
    [error, setError] = useState("");
  const query = new URLSearchParams(
    Object.entries(scope).map(([k, v]) => [k, String(v)]),
  ).toString();
  const load = useCallback(async () => {
    setRows((await api<{ cases: IncidentRow[] }>("/incidents?" + query)).cases);
    setError("");
  }, [query]);
  useEffect(() => {
    void load().catch((e) => setError(errorText(e)));
  }, [load]);
  return (
    <section className="incident-panel">
      {initialFiling ? <p className="meta">举报对象　{"trade_id" in scope?"订单 #"+scope.trade_id:"商品 #"+scope.item_id}</p> : <h3>{"trade_id" in scope ? "争议与举证" : "公开商品举报"}</h3>}
      {rows.map((row) => (
        <button
          key={row.case_id}
          className="text-button"
          onClick={() => {
            setFiling(false);
            setOpen(row.case_id);
          }}
        >
          案件 #{row.case_id} · {states[row.state] ?? row.state}
        </button>
      ))}
      {(!initialFiling || !filing) && <>
      <button
        className="secondary"
        onClick={() => {
          setOpen(null);
          setFiling(!filing);
        }}
      >
        {filing
          ? "收起表单"
          : "trade_id" in scope
            ? "提出具体争议"
            : "举报这件商品"}
      </button>
      <button
        className="text-button"
        onClick={() => void load().catch((e) => setError(errorText(e)))}
      >
        刷新案件列表
      </button>
      </>}
      {filing && (
        <ActionForm
          userId={userId}
          scope={scope}
          thread={thread}
          onSaved={async (id) => {
            await load();
            setFiling(false);
            setOpen(id);
          }}
        />
      )}
      {open && (
        <IncidentDetail
          key={open}
          id={open}
          userId={userId}
          thread={thread}
          onChange={() => void load().catch((e) => setError(errorText(e)))}
        />
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}

export type CaseNotice = {
  event_id:number;case_id:number;kind:string;created:number;read_at:number|null;
};
