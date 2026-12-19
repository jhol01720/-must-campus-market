import { MediaPreview, mediaTypes, discardMedia, uploadMedia } from "./MediaPreview";
import { DeclarationField, MediaVerification } from "./MediaVerification";
import { declarationPayload, type Choices } from "./mediaCheckLabels";
import { MarketTileContent } from "./MarketLanding";
import { cityLabel, publicationAreas, categoryLabels, suggestedCategory, type ItemCategory } from "./marketViews";
import { disclosureLabels, packDisclosure, readDisclosure } from "./disclosure";
import type { Disclosure } from "./disclosure";
import { priceLabel, publicationPrice, amountText } from "./pricing";
import type { PricingMode } from "./pricing";
import { CampusHeading } from "./CampusHeading";
import { createContext, useContext, useEffect, useRef, useState } from "react";
import { ImagePlus, LoaderCircle, X } from "lucide-react";
import { toast } from "sonner";
import { api, post, bytes, ApiError } from "./api";
import { acceptDraft, mergeDraft } from "./draft";
import type { Item } from "./api";
import type { Draft } from "./draft";
import { definitivePublishFailure, loadPublication, rememberPublication, forgetPublication, recoverPublication, submitPublication } from "./publication";
import type { Publication, PublicationBody } from "./publication";

export type EditableListing = Item & PublicationBody & { version: number; is_resale: boolean };

export const PhotoDraftAvailable = createContext(false);

type Job = {
  status: string;
  draft_id: string;
  version: number;
  result: Draft | null;
  error: string | null;
};
export function Publish({
  durable, userId, onExpired, onPublished, editing, testMode=false,
  onCancel, onWantedResponse, onOpenMove, onOpenRental, resale, parentLabel="首页",
}: {
  testMode?: boolean;
  editing?: EditableListing; durable: boolean; userId: number; onExpired: () => void;
  resale?: {
    item: Item;
    specs?: string;
    defects?: string;
    submit: (body: PublicationBody) => Promise<void>;
  };
  parentLabel?: string; onCancel: () => void; onOpenMove?: () => void; onOpenRental?: () => void;
} & (
  {onPublished: (item?: Item) => void; onWantedResponse?: never} |
  {onWantedResponse: (body: PublicationBody) => Promise<void>; onPublished?: never}
)) {
  const [possession, setPossession] = useState(false);
  const [reviewed, setReviewed] = useState("");
  const [demoUncertain,setDemoUncertain] = useState(false);
  const [pending, setPending] = useState(() => {
    try { return durable && !editing && !onWantedResponse && !resale ? loadPublication(localStorage,userId) : null; } catch { return null; }
  });
  const [saved] = useState<PublicationBody | null>(() => pending ? JSON.parse(pending.body) : editing ?? null);
  const [initialCondition] = useState(() => readDisclosure(saved?.description ?? ""));
  const [disclosure, setDisclosure] = useState<Disclosure>(initialCondition.disclosure);
  const [draft, setDraft] = useState<Draft>({ title: saved?.title ?? resale?.item.title ?? "", description: resale?.specs && bytes(resale.specs) <= 170 ? resale.specs + "\n" : initialCondition.description });
  const [city,setCity] = useState<"" | PublicationBody["city"]>(saved?.city ?? "");
  const [mode, setMode] = useState<PricingMode>(saved?.pricing_mode ?? "fixed");
  const [price, setPrice] = useState(saved?.price_cents ? amountText(saved.price_cents) : "");
  const [range, setRange] = useState(Boolean(saved?.price_max_cents && saved.price_max_cents!==saved.price_cents));
  const [upper, setUpper] = useState(saved?.price_max_cents ? amountText(saved.price_max_cents) : "");
  const [category, setCategory] = useState<ItemCategory | "">(saved?.category ?? resale?.item.category ?? "");
  const [untested, setUntested] = useState(false);
  const suggestion = !category && !editing ? suggestedCategory(draft.title) : undefined;
  const details = [draft.description, category === "electric" && untested ? "功能未测试。" : ""].filter(Boolean).join(" ");
  const description = packDisclosure(disclosure, details);
  function prices() { return publicationPrice(mode, price, range ? upper : null); }
  let preview: string;
  try { preview = priceLabel(prices()); }
  catch (error) { preview = !price.trim() ? "待填写价格" : error instanceof Error ? error.message : "请填写金额"; }
  const [photos, setPhotos] = useState<string[]>(saved?.images ?? []);
  const [choices,setChoices] = useState<Choices>(saved?.declarations || {});
  const [uploading, setUploading] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [formError,setFormError]=useState("");
  const [receiptMissing,setReceiptMissing] = useState(false);
  const [receiptMessage,setReceiptMessage] = useState("正在核对上一次发布，草稿已保留。");
  const locked = publishing || pending !== null || demoUncertain;
  const canAssist = useContext(PhotoDraftAvailable) && !editing && !resale && !pending;
  // Only the current form owns this choice. Never include it in a saved publication.
  const [assist, setAssist] = useState(false);
  const [assistStatus, setAssistStatus] = useState<"idle" | "working" | "filled" | "manual" | "failed">("idle");
  const [dragging, setDragging] = useState(false);
  const ticket = useRef({ draftId: crypto.randomUUID(), version: 0 });
  const submitted = useRef(false);
  const dirty = useRef({ title: !!saved, description: !!saved });
  const busy = useRef(false);
  const photoBusy = useRef(false);
  const jobId = useRef<string | null>(null);
  const mounted = useRef(true);
  const videoRefs = useRef(new Set<string>());
  function cancelJob() {
    ticket.current.version++;
    const id = jobId.current;
    jobId.current = null;
    if (id) void api("/vision/" + id, { method: "DELETE" }).catch(() => {});
  }
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; cancelJob(); };
  }, []);

  async function identify(refs: string[], enabled: boolean) {
    cancelJob();
    const images = refs.filter(ref => !videoRefs.current.has(ref));
    if (!canAssist || !enabled || !images.length) {
      setAssistStatus("idle");
      return;
    }
    if (dirty.current.title && dirty.current.description) {
      setAssistStatus("manual");
      return;
    }
    const current = { ...ticket.current };
    const active = () => mounted.current && acceptDraft(ticket.current, current, submitted.current);
    setAssistStatus("working");
    try {
      const start = await post<{ job_id: string }>("/vision", {
        images,
        draft_id: current.draftId,
        version: current.version,
      });
      if (!active()) {
        void api("/vision/" + start.job_id, { method: "DELETE" }).catch(() => {});
        return;
      }
      jobId.current = start.job_id;
      for (let attempt = 0; attempt < 160 && active(); attempt++) {
        const result = await api<Job>("/vision/" + start.job_id + "?wait=true");
        if (!active()) return;
        if (result.draft_id !== current.draftId || result.version !== current.version) break;
        if (result.status === "done" && result.result) {
          jobId.current = null;
          setDraft(old => mergeDraft(old, result.result!, dirty.current));
          setAssistStatus(dirty.current.title && dirty.current.description ? "manual" : "filled");
          return;
        }
        if (["failed", "cancelled"].includes(result.status)) {
          jobId.current = null;
          break;
        }
        await new Promise(resolve => setTimeout(resolve, 80));
      }
    } catch {
      // Suggestions are optional. The form stays editable on every failure.
    }
    if (active()) {
      cancelJob();
      setAssistStatus("failed");
    }
  }
  async function upload(files: FileList | null, sample?: string) {
    if ((!files?.length && !sample) || photoBusy.current || busy.current) return;
    const available = 3 - photos.length;
    if ((files?.length ?? 1) > available) {
      toast.error("每件最多添加 3 张照片或视频");
      return;
    }
    photoBusy.current = true;
    setUploading(true);
    const next = [...photos];
    try {
      const inputs=Array.from(files??[]);
      if(sample && testMode) {
        const response=await fetch("/api/classroom/photos/"+sample);
        if(!response.ok) throw new Error("没有取到样品照片，请重新选择");
        const photo=await response.blob();
        if(!mounted.current) return;
        inputs.push(new File([photo],sample+".jpg",{type:photo.type}));
      }
      for (const file of inputs) {
        const result = await uploadMedia(file,durable ? "/media" : "/images");
        if(sample) setChoices(old=>({...old,[result.ref]:"illustration"}));
        if(result.kind==="video") videoRefs.current.add(result.ref);
        next.push(result.ref);
      }
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "上传失败");
    } finally {
      photoBusy.current = false;
      if (mounted.current) {
        setUploading(false);
        if (next.length > photos.length) changePhotos(next);
      }
    }
  }
  function changePhotos(next: string[]) {
    if (resale) setReviewed("");
    photos.filter(ref=>!next.includes(ref) && !editing?.images.includes(ref)).forEach(discardMedia);
    setPhotos(next);
    const images = (refs: string[]) => refs.filter(ref => !videoRefs.current.has(ref)).join(",");
    if (images(next) !== images(photos)) void identify(next, assist);
  }
  function stopAssist() {
    cancelJob();
    setAssist(false);
    setAssistStatus("idle");
  }
  function finish(op: Publication,item: Item) {
    forgetPublication(localStorage,userId,op.id);
    if (!mounted.current) return;
    setPending(null); toast.success("已发布，可在这里修改商品",{id:"item-saved"}); onPublished?.(item);
  }
  async function checkReceipt() {
    if (!pending || busy.current) return;
    busy.current = true; setPublishing(true); setReceiptMissing(false);
    try {
      const item = await recoverPublication(pending);
      if (item) finish(pending,item);
      else if (mounted.current) {
        setReceiptMissing(true);
        setReceiptMessage("暂未查到这件商品。草稿已保留，可以安全重试。");
      }
    } catch (error) {
      if (mounted.current) {
        setReceiptMessage("暂时无法核对。草稿已保留，恢复连接后会自动查询。");
        if (error instanceof ApiError && error.status === 401) onExpired();
      }
    } finally {
      busy.current = false; if (mounted.current) setPublishing(false);
    }
  }
  useEffect(()=>{
    if (!pending) return;
    const check=()=>{if (!busy.current && mounted.current) void checkReceipt();};
    // A fresh send already reconciles in its error handler. Only replay on remount or reconnect.
    const timer=submitted.current ? undefined : window.setTimeout(check,600);
    window.addEventListener("online",check);
    return ()=>{window.clearTimeout(timer);window.removeEventListener("online",check);};
  },[pending]);
  async function sendSaved(op: Publication) {
    busy.current = true; setPublishing(true); setReceiptMissing(false);
    setReceiptMessage("正在发布，请稍候…");
    submitted.current = true; stopAssist();
    try {
      finish(op,await submitPublication(op));
    } catch (error) {
      const message = error instanceof Error ? error.message : "服务暂时无法确认发布结果";
      if (definitivePublishFailure(error)) {
        forgetPublication(localStorage,userId,op.id);
        if (mounted.current) { setPending(null); submitted.current = false; }
      }
      if (mounted.current) {
        if (definitivePublishFailure(error)) setFormError(message);
        else {
          setReceiptMessage("草稿已保存，正在查看是否发布成功。");
          if (!(error instanceof ApiError && error.status===401)) {
            try {
              const item=await recoverPublication(op);
              if(item) finish(op,item);
              else if(mounted.current) {setReceiptMissing(true);setReceiptMessage("暂未查到这件商品。草稿已保留，可以安全重试。");}
            } catch {if(mounted.current)setReceiptMessage("暂时连不上集市，草稿已保留。恢复连接后会自动核对。");}
          }
        }
        if (error instanceof ApiError && error.status === 401) onExpired();
      }
    } finally {
      busy.current = false; if (mounted.current) setPublishing(false);
    }
  }
  async function publish(e: React.FormEvent) {
    e.preventDefault();
    if (busy.current || photoBusy.current || pending || demoUncertain) return;
    setFormError("");
    try {
      if (!draft.title.trim()) throw new Error("给物品写一个标题吧");
      if (durable && !photos.length) throw new Error("请添加至少一张照片或一段视频");
      if (durable && !city) throw new Error("请选择物品所在地");
      if (disclosure === "known" && !draft.description.trim()) throw new Error("请在使用情况中写明已知瑕疵");
      if (bytes(draft.title) > 63 || bytes(description) > 255)
        throw new Error("文字超出了长度限制，请精简后再发布");
      if (!durable) {
        const body = {...draft,description, ...prices(),images:photos};
        busy.current = true; setPublishing(true); stopAssist();
        try {
          const item = await post<Item>("/items",body);
          if (mounted.current) { toast.success("发布成功"); onPublished?.(item); }
        } catch (error) {
          if (mounted.current && error instanceof ApiError && error.uncertain) setDemoUncertain(true);
          throw error;
        } finally {
          busy.current = false; if (mounted.current) setPublishing(false);
        }
        return;
      }
      if (!city) return;
      const body = {...draft, description, ...prices(), images:photos, city, ...(category && !onWantedResponse ? {category} : {}), declarations:declarationPayload(photos,choices)};
      if(editing?.is_resale) {
        if(disclosure==="unspecified" || !draft.description.trim()) throw new Error("转卖商品需要填写当前使用情况并说明有无瑕疵");
        if(!Object.values(body.declarations).includes("actual")) throw new Error("转卖商品请保留至少一张实拍照片或一段实拍视频");
      }
      if (resale) {
        if (!possession) throw new Error("请确认物品仍在你手上");
        if (disclosure === "unspecified") throw new Error("请选择当前瑕疵声明");
        if (!draft.description.trim() || draft.description.trim() === resale.specs?.trim())
          throw new Error("请补充物品当前的使用情况");
        if (!Object.values(body.declarations).includes("actual"))
          throw new Error("请至少将一份当前实拍标记为本件实拍");
        if (reviewed !== JSON.stringify(body)) {
          setReviewed(JSON.stringify(body));
          return;
        }
        busy.current = true; setPublishing(true);
        try { await resale.submit(body); }
        finally { busy.current = false; if (mounted.current) setPublishing(false); }
        return;
      }
      if (onWantedResponse) {
        if (!draft.description.trim()) throw new Error("请在使用情况中补充商品的简短描述");
        if (!photos.length) throw new Error("请添加要回应的商品照片");
        busy.current = true; setPublishing(true); stopAssist();
        try { await onWantedResponse(body); }
        finally { busy.current = false; if (mounted.current) setPublishing(false); }
        return;
      }
      if (editing) {
        busy.current=true;setPublishing(true);
        try {
          const item=await post<Item>("/items/"+editing.item_id+"/edit",{...body,version:editing.version});
          if(mounted.current){ toast.success("修改已保存",{id:"item-saved"});onPublished?.(item); }
        } finally {busy.current=false;if(mounted.current)setPublishing(false);}
        return;
      }
      const op = rememberPublication(localStorage,userId,body);
      setPending(op); await sendSaved(op);
    } catch (error) { setFormError(error instanceof Error ? error.message : "暂时无法保存，请重试"); }
  }
  const declarationField = <div>
    <label className="field">{resale ? "当前瑕疵声明" : "瑕疵声明"}
      <select value={resale && disclosure === "unspecified" ? "" : disclosure} disabled={locked} required={!!resale}
        onChange={e => setDisclosure((e.target.value || "unspecified") as Disclosure)}>
        <option value={resale ? "" : "unspecified"}>{resale ? "请选择" : disclosureLabels.unspecified}</option>
        <option value="known">{disclosureLabels.known}</option>
        <option value="none">{disclosureLabels.none}</option>
      </select>
    </label>
    {disclosure === "known" && <p className="fineprint">请在使用情况中写明具体瑕疵。</p>}
  </div>;
  return (
    <>

        <button
          type="button"
          className="back-btn"
          onClick={() => { if(!pending) photos.filter(ref=>!editing?.images.includes(ref)).forEach(discardMedia); onCancel(); }}
          disabled={publishing || uploading}
        >
          ‹ {onWantedResponse ? "返回求购" : "返回"+parentLabel}
        </button>
      <CampusHeading><h1>{editing ? "编辑商品" : resale ? "转卖这件" : onWantedResponse ? "补拍并回应" : "发布闲置"}</h1>
      </CampusHeading>
      <form className="pair publish-pair" onSubmit={publish}
        onChange={()=>{setFormError("");if(resale)setReviewed("");}}>
        <div className="pane publish-media">
          {resale && <details>
            <summary>查看原单资料</summary>
            <p>{readDisclosure(resale.item.description).description}</p>
            {resale.specs && <p>成交规格 · {resale.specs}</p>}
            {resale.defects && <p>旧单瑕疵 · {resale.defects}</p>}
            <p>请核对旧单说明与物品现状，并填写本次使用情况。</p>
          </details>}
          {photos.length>0 && <details className="publish-preview" open={resale && !!reviewed ? true : undefined}>
            <summary>预览买家看到的商品</summary>
            <div className="good" role="region" aria-label="买家商品卡预览"><MarketTileContent preview price={preview} item={{title:draft.title||"物品名称",description,city,images:photos,state:1}}/></div>
          </details>}
          <div className="manage-photos">
          <section
            className={"publish-photos" + (dragging ? " drag-over" : "")}
            aria-label="物品照片"
            onDragOver={(e) => {
              if (e.dataTransfer.types.includes("Files")) {
                e.preventDefault();
                e.dataTransfer.dropEffect =
                  uploading || locked ? "none" : "copy";
                setDragging(!uploading && !locked);
              }
            }}
            onDragLeave={(e) => {
              if (!e.currentTarget.contains(e.relatedTarget as Node | null))
                setDragging(false);
            }}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              if (!uploading && !locked) void upload(e.dataTransfer.files);
            }}
          >
            <div className="bar">
              <span>照片或视频</span>
              <span className="muted">{photos.length} / 3 · {durable ? "至少一份" : "可选"}</span>
            </div>
            <div className={"photo-grid " + (!photos.length ? "no-photos" : "")}>
              {photos.map((ref, i) => (
                <div className="photo-tile" key={ref}>
                  <MediaPreview mediaRef={ref} alt={"商品媒体 " + (i + 1)} />
                  <button
                    type="button"
                    className="photo-remove"
                    aria-label={"移除照片 " + (i + 1)}
                    disabled={uploading || locked}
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
                      disabled={uploading || locked}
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
                    (uploading || locked ? "disabled" : "")
                  }
                >
                  <input
                    aria-label={durable ? "添加商品媒体" : "添加商品照片"}
                    type="file"
                    accept={durable ? mediaTypes : "image/jpeg,image/png,image/webp"}
                    multiple
                    disabled={uploading || locked}
                    onChange={(e) => {
                      void upload(e.target.files);
                      e.target.value = "";
                    }}
                  />
                  {uploading ? <LoaderCircle className="spin" /> : <ImagePlus />}
                  <strong>{uploading ? "正在上传" : durable ? "添加照片或视频" : "添加照片"}</strong>
                  <span>
                    {photos.length ? "最多 3 份" : "点击选择，或拖到这里"}
                  </span>
                </label>
              )}
            </div>

            {testMode && !editing && !photos.length && !pending && <div className="sample-photos">
              <span>试用实物照</span>
              {([["lamp","台灯"],["book","教材"],["mug","咖啡杯"]] as const).map(([key,label])=>
                <button key={key} type="button" aria-label={"使用"+label+"实物照"} disabled={locked || uploading} onClick={()=>void upload(null,key)}>
                  <img alt="" src={"/api/classroom/photos/"+key}/>{label}
                </button>)}
            </div>}
            <p className="photo-help">
              {durable ? "照片最多 5 MB，视频最多 30 MB、30 秒。" : "JPG / PNG / WebP，每张不超过 5 MB。"}
            </p>
          </section></div>
          {durable && photos.map((ref,index)=><div key={ref}>
            <DeclarationField index={index} value={choices[ref]} disabled={locked} onChange={v=>setChoices(old=>({...old,[ref]:v}))}/>
            <MediaVerification mediaRef={ref} owner editing selection={choices[ref]}/>
          </div>)}
        </div>
        <section className="pane item-entry" aria-label="物品信息">
          <div className="bar entry-title">
            <h2>物品信息</h2>
            {canAssist && <label className="assist-toggle">
              <input type="checkbox" checked={assist} disabled={locked || uploading}
                onChange={e => {
                  setAssist(e.target.checked);
                  void identify(photos, e.target.checked);
                }}/>
              看图生成名称和简介
            </label>}
          </div>
          {canAssist && assist && <div role="status" className="assist-feedback">
            {assistStatus === "idle" && (photos.length ? "视频不能生成简介，请添加照片或手填。" : "添加照片后自动填写，仅限这件物品。")}
            {assistStatus === "working" && <><LoaderCircle className="spin" size={15}/>正在生成，不会改动你填好的内容。</>}
            {assistStatus === "filled" && "已填写，发布前请核对。"}
            {assistStatus === "manual" && "已保留你手写的名称和简介。"}
            {assistStatus === "failed" && <>暂时没能生成，可以手填。<button type="button" className="small-link"
              disabled={locked || uploading} onClick={()=>void identify(photos, assist)}>重试</button></>}
          </div>}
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
                disabled={locked}
              />
              <span
                id="title-counter"
                className={bytes(draft.title) > 63 ? "counter error" : "counter"}
              >
                {bytes(draft.title) > 63 ? "名称太长，请缩短一些" : bytes(draft.title) > 48 ? "还可输入约 "+Math.floor((63-bytes(draft.title))/3)+" 个汉字" : ""}
              </span>
            </label>
          <div className="listing-fields">
            <label className="field">定价方式
              <select value={mode} disabled={locked} onChange={e => setMode(e.target.value as PricingMode)}>
                <option value="fixed">标价出售</option><option value="expected">填写期望价</option><option value="unpriced">暂不标价</option>
              </select>
            </label>
            {mode === "expected" && <label className="field">期望价形式
              <select value={range ? "range" : "single"} disabled={locked} onChange={e => setRange(e.target.value === "range")}>
                <option value="single">单个金额</option><option value="range">价格区间</option>
              </select>
            </label>}
            {mode !== "unpriced" && <label className="field">
              {mode === "expected" && range ? "区间下限（MOP）" : "价格（MOP）"}
                <input
                  id="item-price"
                  aria-label="你的价格（MOP）"
                  inputMode="decimal"
                  value={price}
                  onChange={(e) => setPrice(e.target.value)}
                  placeholder="0.00"
                  required
                  disabled={locked}
                />
            </label>}
            {mode === "expected" && range && <label className="field">区间上限（MOP）
              <input inputMode="decimal" required disabled={locked} value={upper} onChange={e => setUpper(e.target.value)} />
            </label>}
          </div>
          <div className="listing-fields">
            {durable && <label className="field">交接地区
              <select aria-label="物品所在地" required value={city} disabled={locked || !!editing?.move_out} onChange={e => setCity(e.target.value as typeof city)}>
                <option value="">请选择物品所在地</option>
                {saved?.city === "macau" && <option value="macau">澳门</option>}
                {publicationAreas.map(area => <option key={area} value={area}>{cityLabel(area)}</option>)}
              </select>
            </label>}
            {durable && !onWantedResponse && <label className="field">品类（选填）
              <select aria-label="品类" disabled={locked} value={category} onChange={e => setCategory(e.target.value as ItemCategory | "")}>
                <option value="">{suggestion ? "建议选"+categoryLabels[suggestion] : "未选择"}</option>
                {Object.entries(categoryLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>}
          </div>
          <label className="field">
            使用情况
            <textarea
              id="item-description"
              aria-label="使用情况"
              aria-describedby="description-counter"
              aria-invalid={bytes(description) > 255}
              value={draft.description}
              onChange={(e) => {
                dirty.current.description = true;
                setDraft((d) => ({
                  ...d,
                  description: e.target.value.replace(/[\r\n]/g, " "),
                }));
              }}
              placeholder="例如：教材第 3 版，前两章有笔记，无缺页；台灯三档亮度已测试，充电功能未测试。"
              rows={2}
              required={!!onWantedResponse || !!resale}
              disabled={locked}
            />
            <span
              id="description-counter"
              className={
                bytes(description) > 255 ? "counter error" : "counter"
              }
            >
              {bytes(description) > 255 ? "描述太长，请缩短一些" : bytes(description)>225 ? "还可输入约 "+Math.floor((255-bytes(description))/3)+" 个汉字" : ""}
            </span>
          </label>
          {declarationField}
            <div>
              {category === "book" && <p className="fineprint">请说明课程、版次、笔迹和缺页情况。</p>}
              {category === "electric" && <>
                <p className="fineprint">请说明型号、功能、已知故障、配件和搬运要求。</p>
                <label><input type="checkbox" checked={untested} disabled={locked} onChange={e => setUntested(e.target.checked)} /> 未测试</label>
              </>}
            </div>
          {formError && <p className="error" role="alert">{formError}</p>}
          {editing && <p className="fineprint">修改价格、描述、图片或地点后，已有报价需要双方重新确认。聊天会保留。</p>}
          {demoUncertain && <div className="error-banner" role="alert">
            课程模式的发布结果暂未确认。请到我的发布核对。
            <button type="button" onClick={() => onPublished?.()}>查看我的发布</button>
          </div>}
          {pending && (
            <div className="publication-status" role="status">
              <p>{receiptMessage}</p>
              {!publishing && !receiptMissing && <button type="button" className="white-button" onClick={() => void checkReceipt()}>核对发布结果</button>}
              {receiptMissing && <button className="white-button" type="button" disabled={publishing}
                onClick={() => void sendSaved(pending)}>重新发布</button>}
            </div>
          )}
          {resale && <label className="field">
            <span><input type="checkbox" checked={possession} disabled={locked}
              onChange={(e) => setPossession(e.target.checked)} /> 物品仍在我手上</span>
          </label>}
          {resale && reviewed && <p role="status">请核对商品预览，再确认发布。修改后请重新预览。</p>}
          <div className="actions entry-actions" hidden={!!pending}>
            <button
              className="white-button"
              disabled={locked || uploading}
            >
              {publishing ? (
                <>
                  <LoaderCircle className="spin" size={18} />
                  {editing?"正在保存":"正在发布"}
                </>
              ) : (
                editing ? "保存修改" : resale ? (reviewed ? "确认发布" : "预览转卖") : onWantedResponse ? "发布商品并回应" : "发布这件物品"
              )}
            </button>
            {onOpenRental && <button type="button" className="small-link" disabled={locked || uploading} onClick={onOpenRental}>借出／出租</button>}
            {onOpenMove && <button type="button" className="small-link" disabled={locked || uploading} onClick={onOpenMove}>搬离出清</button>}
            {onWantedResponse && <span className="muted">商品发布后会出现在这条求购的回应中。</span>}
          </div>
        </section>
      </form>
    </>
  );
}
