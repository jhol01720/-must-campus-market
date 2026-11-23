import { ExchangeStamp } from "./ExchangeStamp";
import { useEffect, useRef, useState } from "react";
import { useAutoAnimate } from "@formkit/auto-animate/react";
import { ImagePlus, LoaderCircle, PencilLine, X } from "lucide-react";
import { toast } from "sonner";
import { api, post, bytes, cents, imageUrl, ApiError } from "./api";
import { acceptDraft, mergeDraft } from "./draft";
import type { Item } from "./api";
import type { Draft } from "./draft";

type Job = {
  status: string;
  draft_id: string;
  version: number;
  result: Draft | null;
  error: string | null;
};
export function Publish({
  onPublished,
  onCancel,
}: {
  onPublished: (item?: Item) => void;
  onCancel: () => void;
}) {
  const [draft, setDraft] = useState<Draft>({ title: "", description: "" });
  const [price, setPrice] = useState("");
  const [photos, setPhotos] = useState<string[]>([]);
  const [uploading, setUploading] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const [status, setStatus] = useState("选好照片后，自动帮你起草标题与描述。");
  const [recognizing, setRecognizing] = useState(false);
  const [assistVisible, setAssistVisible] = useState(true);
  const [dragging, setDragging] = useState(false);
  const [photosRef] = useAutoAnimate<HTMLDivElement>({ duration: 180 });
  const ticket = useRef({ draftId: crypto.randomUUID(), version: 0 });
  const submitted = useRef(false);
  const dirty = useRef({ title: false, description: false });
  const busy = useRef(false);
  const photoBusy = useRef(false);
  const jobId = useRef<string | null>(null);
  const mounted = useRef(true);
  useEffect(
    () => () => {
      mounted.current = false;
      ticket.current.version++;
      if (jobId.current)
        void api("/vision/" + jobId.current, { method: "DELETE" }).catch(
          () => {},
        );
    },
    [],
  );
  async function identify(refs: string[]) {
    const current = { ...ticket.current };
    setRecognizing(true);
    setStatus("正在看照片，你可以继续填写，手改的内容会保留。");
    if (jobId.current)
      void api("/vision/" + jobId.current, { method: "DELETE" }).catch(
        () => {},
      );
    try {
      const start = await post<{ job_id: string }>("/vision", {
        images: refs,
        draft_id: current.draftId,
        version: current.version,
      });
      if (
        !mounted.current ||
        !acceptDraft(ticket.current, current, submitted.current)
      ) {
        void api("/vision/" + start.job_id, { method: "DELETE" }).catch(
          () => {},
        );
        return;
      }
      jobId.current = start.job_id;
      for (let attempt = 0; attempt < 160; attempt++) {
        if (
          !mounted.current ||
          !acceptDraft(ticket.current, current, submitted.current)
        )
          return;
        const result = await api<Job>("/vision/" + start.job_id);
        if (
          !mounted.current ||
          !acceptDraft(
            ticket.current,
            { draftId: result.draft_id, version: result.version },
            submitted.current,
          )
        )
          return;
        if (result.status === "done" && result.result) {
          setDraft((old) => mergeDraft(old, result.result!, dirty.current));
          setStatus("已根据照片填写草稿。你可以直接修改，价格由你决定。");
          return;
        }
        if (["failed", "cancelled"].includes(result.status)) {
          setStatus(result.error || "识别已取消，可以直接手填。");
          return;
        }
        await new Promise((resolve) => setTimeout(resolve, 600));
      }
      setStatus("识别等待较久，可以直接手填发布。");
    } catch (error) {
      if (
        mounted.current &&
        acceptDraft(ticket.current, current, submitted.current)
      )
        setStatus(
          error instanceof Error
            ? error.message
            : "识别暂不可用，可以直接手填。",
        );
    } finally {
      if (
        mounted.current &&
        acceptDraft(ticket.current, current, submitted.current)
      )
        setRecognizing(false);
    }
  }
  async function upload(files: FileList | null) {
    if (!files?.length || photoBusy.current || busy.current) return;
    const available = 3 - photos.length;
    if (files.length > available) {
      toast.error("一件物品最多上传三张照片");
      return;
    }
    photoBusy.current = true;
    setUploading(true);
    ticket.current.version++;
    setDraft((d) => ({
      title: dirty.current.title ? d.title : "",
      description: dirty.current.description ? d.description : "",
    }));
    const next = [...photos];
    try {
      for (const file of Array.from(files)) {
        if (file.size > 5 * 1024 * 1024)
          throw new Error("每张图片不能超过 5 MB");
        const form = new FormData();
        form.append("file", file);
        const result = await api<{ ref: string }>("/images", {
          method: "POST",
          body: form,
        });
        next.push(result.ref);
      }
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "上传失败");
    } finally {
      photoBusy.current = false;
      if (mounted.current) {
        setPhotos(next);
        setUploading(false);
        if (next.length) void identify(next);
      }
    }
  }
  function changePhotos(next: string[]) {
    ticket.current.version++;
    setDraft((d) => ({
      title: dirty.current.title ? d.title : "",
      description: dirty.current.description ? d.description : "",
    }));
    setPhotos(next);
    if (next.length) void identify(next);
    else {
      if (jobId.current)
        void api("/vision/" + jobId.current, { method: "DELETE" }).catch(
          () => {},
        );
      setRecognizing(false);
      setStatus("也可以不传照片，直接填写发布。");
    }
  }
  async function publish(e: React.FormEvent) {
    e.preventDefault();
    if (busy.current || photoBusy.current || uncertain) return;
    try {
      if (!draft.title.trim()) throw new Error("给物品写一个标题吧");
      if (bytes(draft.title) > 63 || bytes(draft.description) > 255)
        throw new Error("文字超出了长度限制，请精简后再发布");
      const price_cents = cents(price);
      busy.current = true;
      setPublishing(true);
      const item = await post<Item>("/items", { ...draft, price_cents, images: photos });
      submitted.current = true;
      ticket.current.version++;
      if (jobId.current)
        void api("/vision/" + jobId.current, { method: "DELETE" }).catch(
          () => {},
        );
      toast.success("发布成功，等一位需要它的同学");
      onPublished(item);
    } catch (error) {
      if (error instanceof ApiError && error.uncertain) {
        setUncertain(true);
        ticket.current.version++;
        if (jobId.current)
          void api("/vision/" + jobId.current, { method: "DELETE" }).catch(
            () => {},
          );
      }
      toast.error(
        error instanceof Error
          ? error.message
          : "发布失败，请查询是否已发布后再操作",
      );
    } finally {
      busy.current = false;
      if (mounted.current) setPublishing(false);
    }
  }
  return (
    <div className="publish-layout">
      <button
        type="button"
        className="text-button back-to-market"
        onClick={onCancel}
        disabled={publishing || uploading}
      >
        返回集市
      </button>
      <header className="publish-heading">
        <ExchangeStamp />
        <h1>发布闲置</h1>
        <p>放上照片，写清情况，价格由你定。</p>
      </header>
      <form className="publish-form" onSubmit={publish}>
        <section
          className={"publish-photos" + (dragging ? " drag-over" : "")}
          aria-label="物品照片"
          onDragOver={(e) => {
            if (e.dataTransfer.types.includes("Files")) {
              e.preventDefault();
              e.dataTransfer.dropEffect =
                uploading || publishing ? "none" : "copy";
              setDragging(!uploading && !publishing);
            }
          }}
          onDragLeave={(e) => {
            if (!e.currentTarget.contains(e.relatedTarget as Node | null))
              setDragging(false);
          }}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            if (!uploading && !publishing) void upload(e.dataTransfer.files);
          }}
        >
          <div className="section-heading">
            <h2>物品照片</h2>
            <span className="muted">{photos.length} / 3 张 · 可选</span>
          </div>
          <div
            className={"photo-grid " + (!photos.length ? "no-photos" : "")}
            ref={photosRef}
          >
            {photos.map((ref, i) => (
              <div className="photo-tile" key={ref}>
                <img src={imageUrl(ref)} alt={"商品照片 " + (i + 1)} />
                <button
                  type="button"
                  className="photo-remove"
                  aria-label={"移除照片 " + (i + 1)}
                  disabled={uploading || publishing}
                  onClick={() => changePhotos(photos.filter((p) => p !== ref))}
                >
                  <X size={16} />
                </button>
                {i === 0 ? (
                  <span className="cover">封面</span>
                ) : (
                  <button
                    type="button"
                    className="cover"
                    disabled={uploading || publishing}
                    onClick={() =>
                      changePhotos([ref, ...photos.filter((p) => p !== ref)])
                    }
                  >
                    设为封面
                  </button>
                )}
              </div>
            ))}
            {photos.length < 3 && (
              <label
                className={
                  "upload-tile " +
                  (photos.length ? "has-photos " : "") +
                  (uploading || publishing ? "disabled" : "")
                }
              >
                <input
                  aria-label="添加商品照片"
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  multiple
                  disabled={uploading || publishing}
                  onChange={(e) => {
                    void upload(e.target.files);
                    e.target.value = "";
                  }}
                />
                {uploading ? <LoaderCircle className="spin" /> : <ImagePlus />}
                <strong>{uploading ? "正在上传" : "添加照片"}</strong>
                <span>
                  {photos.length ? "最多 3 张" : "点击选择，或将照片拖到这里"}
                </span>
              </label>
            )}
          </div>
          <p className="photo-help">
            JPG / PNG / WebP，每张不超过 5 MB。第一张作为封面。
          </p>
          {assistVisible ? (
            <div className="ai-note">
              {recognizing ? (
                <LoaderCircle className="spin" size={18} />
              ) : (
                <PencilLine size={18} />
              )}
              <div>
                <p role="status">{status}</p>
                {photos.length > 0 && !recognizing && (
                  <button
                    type="button"
                    className="text-button"
                    onClick={() => {
                      ticket.current.version++;
                      void identify(photos);
                    }}
                    disabled={publishing || uploading}
                  >
                    重新识别照片
                  </button>
                )}
              </div>
              <button
                type="button"
                className="note-dismiss"
                aria-label="收起辅助填写提示"
                onClick={() => setAssistVisible(false)}
              >
                <X size={15} />
              </button>
            </div>
          ) : (
            <button
              type="button"
              className="text-button ai-restore"
              onClick={() => setAssistVisible(true)}
            >
              <PencilLine size={16} />
              展开图片辅助填写提示
            </button>
          )}
        </section>
        <section className="publish-fields" aria-label="物品信息">
          <h2>物品信息</h2>
          <label className="field">
            物品名称
            <input
              id="item-title"
              aria-label="物品名称"
              aria-describedby="title-counter"
              aria-invalid={bytes(draft.title) > 63}
              value={draft.title}
              onChange={(e) => {
                dirty.current.title = true;
                setDraft((d) => ({ ...d, title: e.target.value }));
              }}
              placeholder="例如：宿舍阅读台灯"
              required
              disabled={publishing}
            />
            <span
              id="title-counter"
              className={bytes(draft.title) > 63 ? "counter error" : "counter"}
            >
              {bytes(draft.title) > 63 ? "名称过长，请精简 · " : ""}
              {bytes(draft.title)} / 63 字节
            </span>
          </label>
          <label className="field">
            使用情况
            <textarea
              id="item-description"
              aria-label="使用情况"
              aria-describedby="description-counter"
              aria-invalid={bytes(draft.description) > 255}
              value={draft.description}
              onChange={(e) => {
                dirty.current.description = true;
                setDraft((d) => ({
                  ...d,
                  description: e.target.value.replace(/[\r\n]/g, " "),
                }));
              }}
              placeholder="颜色、配件、使用情况……写下你确认的信息。"
              rows={4}
              disabled={publishing}
            />
            <span
              id="description-counter"
              className={
                bytes(draft.description) > 255 ? "counter error" : "counter"
              }
            >
              {bytes(draft.description) > 255 ? "描述过长，请精简 · " : ""}
              {bytes(draft.description)} / 255 字节
            </span>
          </label>
          <label className="field">
            你的价格
            <div className="money-input">
              <span>MOP</span>
              <input
                id="item-price"
                aria-label="你的价格（MOP）"
                inputMode="decimal"
                value={price}
                onChange={(e) => setPrice(e.target.value)}
                placeholder="0.00"
                required
                disabled={publishing}
              />
            </div>
          </label>
          <p className="fineprint">发布前确认名称、价格和使用情况。</p>
          {uncertain && (
            <div className="error-banner">
              发布结果暂不确定，请先去集市核对，避免重复发布。
              <button type="button" onClick={() => onPublished()}>
                去集市核对
              </button>
            </div>
          )}
          <div className="publish-submit">
            <button
              className="primary full"
              disabled={publishing || uploading || uncertain}
            >
              {publishing ? (
                <>
                  <LoaderCircle className="spin" size={18} />
                  正在发布
                </>
              ) : (
                "发布这件物品"
              )}
            </button>
            <span className="muted">发布后，同学就能向你报价。</span>
          </div>
        </section>
      </form>
    </div>
  );
}
