import { useEffect, useRef, useState } from "react";
import { api, bytes } from "./api";
import { uploadMedia, mediaTypes, MediaPreview } from "./MediaPreview";
import { MediaVerification } from "./MediaVerification";

const labels = {
  request: "请求补拍",
  response: "提交补拍",
  explain: "来源说明",
  dispute: "提出异议",
};
type Kind = keyof typeof labels;
type Event = {
  id: number;
  kind: Kind;
  ref: string;
  attachment_ref?: string;
  seconds?: number | null;
  note: string;
  request_id?: number;
};
type Thread = { events: Event[]; images?: string[] };

export function MediaConversation({
  offerId,
  images,
  buyer,
  canSend,
}: {
  offerId: number;
  images: string[];
  buyer: boolean;
  canSend: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [thread, setThread] = useState<Thread>({ events: [] });
  const [ref, choose] = useState("");
  const [kind, setKind] = useState<Kind>(buyer ? "request" : "response");
  const [request, setRequest] = useState(0);
  const [note, setNote] = useState("");
  const [seconds, setSeconds] = useState("");
  const [clip, setClip] = useState<{ ref: string; duration: number } | null>(
    null,
  );
  const [attachment, setAttachment] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [version, refresh] = useState(0);
  const operation = useRef({ body: "", key: "" });
  const base = "/offers/" + offerId + "/media-events";
  useEffect(() => {
    if (!open) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const read = async () => {
      try {
        const result = await api<Thread>(base);
        if (active) setThread(result);
      } catch (e) {
        if (active)
          setError(e instanceof Error ? e.message : "读取补拍记录失败");
      }
      if (active) timer = setTimeout(read, 4000);
    };
    void read();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [open, base, version]);
  const refs = images.length ? images : thread.images || [];
  const requests = thread.events.filter((e) => e.kind === "request");
  const answering = kind === "response";
  const parent = requests.find((e) => e.id === request);
  const selected = answering ? parent?.ref : ref || refs[0];
  useEffect(() => {
    setSeconds("");
    setClip(null);
    if (!open || !buyer || !selected) return;
    let active = true;
    void api<{ kind: string; duration?: number }>(
      "/media/" + selected + "/checks",
    )
      .then((result) => {
        if (active && result.kind === "video" && result.duration)
          setClip({ ref: selected, duration: result.duration });
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [open, buyer, selected]);
  async function send() {
    if (!selected) return;
    setBusy(true);
    setError("");
    const body = JSON.stringify({
      kind,
      ref: selected,
      request_id: answering ? request : undefined,
      note: note.trim(),
      seconds:
        kind === "request" && seconds !== "" ? Number(seconds) : undefined,
      attachment_ref: answering ? attachment : undefined,
    });
    if (operation.current.body !== body)
      operation.current = { body, key: crypto.randomUUID() };
    try {
      await api(base, {
        method: "POST",
        headers: { "X-Operation-Id": operation.current.key },
        body,
      });
      setNote("");
      setAttachment("");
      setSeconds("");
      operation.current.body = "";
      refresh((n) => n + 1);
    } catch (e) {
      setError(e instanceof Error ? e.message : "没能确认是否提交成功，请再试一次。");
    } finally {
      setBusy(false);
    }
  }
  return (
    <details
      className="media-conversation"
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary>查看照片、视频和补拍</summary>
      {open && (
        <>
          {thread.events.map((e) => (
            <article key={e.id} className="retake-record">
              <strong>
                {labels[e.kind]} #{e.id}
              </strong>
              {e.request_id ? " · 对应请求 #" + e.request_id : ""}
              <p>
                {refs.includes(e.ref) ? "原图或视频 "+(refs.indexOf(e.ref)+1) : "修改前的照片或视频"}{" "}
                {e.seconds != null && " · " + e.seconds + " 秒"}
              </p>
              {e.note && <p>{e.note}</p>}
              <details>
                <summary>查看当时的照片或视频</summary>
                <MediaPreview mediaRef={e.ref} alt="申请补拍时的照片或视频" />
              </details>
              {e.attachment_ref && (
                <MediaPreview mediaRef={e.attachment_ref} alt="卖家补拍材料" />
              )}
            </article>
          ))}
          <fieldset disabled={busy || !canSend}>
            {!buyer && (
              <label className="field">
                操作
                <select
                  value={kind}
                  onChange={(e) => setKind(e.target.value as Kind)}
                >
                  <option value="response">回应补拍请求</option>
                  <option value="explain">提交来源说明</option>
                  <option value="dispute">提出异议</option>
                </select>
              </label>
            )}
            {answering ? (
              <label className="field">
                对应补拍请求
                <select
                  value={request}
                  onChange={(e) => setRequest(Number(e.target.value))}
                >
                  <option value={0}>选择要回复的补拍请求</option>
                  {requests.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.note || "补拍请求 #" + r.id}
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <label className="field">
                选择要补拍的照片或视频
                <select
                  value={selected || ""}
                  onChange={(e) => choose(e.target.value)}
                >
                  {refs.map((r, i) => (
                    <option key={r} value={r}>
                      照片或视频 {i + 1}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {selected && (
              <>
                <MediaPreview mediaRef={selected} alt="需要补拍的照片或视频" />
                <MediaVerification
                  key={selected}
                  mediaRef={selected}
                  owner={!buyer}
                />
              </>
            )}
            {buyer && clip?.ref === selected && clip && (
              <label className="field">
                视频疑点秒数（选填）
                <input
                  type="number"
                  min="0"
                  max={clip.duration}
                  step="0.001"
                  value={seconds}
                  onChange={(e) => setSeconds(e.target.value)}
                />
              </label>
            )}
            <label className="field">
              {buyer ? "希望卖家补拍什么" : "补拍或来源说明"}
              <textarea
                placeholder={buyer ? "想看看背面的划痕，能拍张近照吗？" : undefined}
                value={note}
                onChange={(e) => setNote(e.target.value)}
              />
            </label>
            {answering && (
              <label className="field">
                补拍照片或视频
                <input
                  type="file"
                  accept={mediaTypes}
                  onChange={async (e) => {
                    const f = e.currentTarget.files?.[0];
                    if (!f) return;
                    setBusy(true);
                    setError("");
                    try {
                      setAttachment((await uploadMedia(f)).ref);
                    } catch (err) {
                      setError(err instanceof Error ? err.message : "上传失败");
                    } finally {
                      setBusy(false);
                    }
                  }}
                />
              </label>
            )}
            {answering && attachment && (
              <MediaPreview mediaRef={attachment} alt="待回应的新材料" />
            )}
            <button
              type="button"
              disabled={
                !selected ||
                bytes(note.trim()) > 255 ||
                (answering ? !attachment : !note.trim())
              }
              onClick={() => void send()}
            >
              {labels[kind]}
            </button>
          </fieldset>
          {error && <p role="alert">{error}</p>}
        </>
      )}
    </details>
  );
}
