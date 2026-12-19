import { useEffect, useRef, useState } from "react";
import { DeclarationField, MediaVerification } from "./MediaVerification";
import { CampusHeading } from "./CampusHeading";
import { api } from "./api";
import { loadPendingMove } from "./moveOut";
import { MediaPreview, discardMedia, mediaTypes, uploadMedia } from "./MediaPreview";
import type { Item } from "./api";
import { cityLabel, publicationAreas } from "./marketViews";
import { priceLabel } from "./pricing";
import {
  batchItems,
  blankItem,
  localTime,
  performMove,
  scenes,
  showWindow,
  validateSchedule,
} from "./moveOut";
import type { DraftItem, MoveReceipt, Scene, Schedule } from "./moveOut";

const newSchedule = (): Schedule => ({
  deadline: "",
  windows: [{ start: "", end: "" }],
});
const formError = (e: unknown) =>
  e instanceof Error ? e.message : "操作未确认，请核对后再试";
const areaOptions = publicationAreas.map((area) => (
  <option key={area} value={area}>
    {cityLabel(area)}
  </option>
));
function ScheduleFields({
  schedule,
  change,
}: {
  schedule: Schedule;
  change: (value: Schedule) => void;
}) {
  const lastEnd=(windows:Schedule["windows"])=>windows.reduce((latest,w)=>w.end>latest?w.end:latest,"");
  const [custom,setCustom]=useState(!!schedule.deadline && schedule.deadline!==lastEnd(schedule.windows));
  const update=(windows:Schedule["windows"])=>change({windows,deadline:custom?schedule.deadline:lastEnd(windows)});
  return (
    <fieldset className="move-section">
      <legend>取件时段</legend>
      <p className="muted">所有物品共用，按澳门当地时间填写。</p>
      {schedule.windows.map((w, i) => (
        <div className="move-grid" key={i}>
          {(["start", "end"] as const).map((key) => (
            <label className="field" key={key}>
              {"时段 " + (i + 1) + (key === "start" ? " 开始" : " 结束")}
              <input
                type="datetime-local"
                value={w[key]}
                onChange={(e) =>
                  update(schedule.windows.map((v,j)=>i===j?{...v,[key]:e.target.value}:v))
                }
              />
            </label>
          ))}
          {schedule.windows.length > 1 && (
            <button
              type="button"
              className="text-button"
              aria-label={"移除时段 " + (i + 1)}
              onClick={() =>
                update(schedule.windows.filter((_,j)=>i!==j))
              }
            >
              移除时段
            </button>
          )}
        </div>
      ))}
      {schedule.windows.length < 8 && (
        <button
          className="secondary"
          type="button"
          onClick={() =>
            update([...schedule.windows,{start:"",end:""}])
          }
        >
          再加一个时段
        </button>
      )}
      <label className="custom-deadline"><input type="checkbox" checked={custom} onChange={e=>{
        setCustom(e.target.checked);
        if(!e.target.checked)change({...schedule,deadline:lastEnd(schedule.windows)});
      }}/>单独设置取件截止时间</label>
      {custom && <label className="field">最晚取件时间
        <input type="datetime-local" value={schedule.deadline} onChange={e=>change({...schedule,deadline:e.target.value})}/>
      </label>}
    </fieldset>
  );
}

function ItemFields({
  item,
  index,
  city,
  update,
  remove,
  onUpload,
}: {
  item: DraftItem;
  index: number;
  city: Scene;
  update: (values: Partial<DraftItem>) => void;
  remove?: () => void;
  onUpload: (busy: boolean) => void;
}) {
  const [uploading, setUploading] = useState(false);
  const uploadLock = useRef(false);
  const [error, setError] = useState("");
  async function upload(files: File[]) {
    if (!files.length || uploadLock.current) return;
    setError("");
    if (item.images.length + files.length > 3) {
      setError("每件最多 3 张照片或视频");
      return;
    }
    uploadLock.current = true;
    onUpload(true);
    setUploading(true);
    const refs = [...item.images];
    try {
      for (const file of files) {
        const result = await uploadMedia(file);
        refs.push(result.ref);
      }
    } catch (e) {
      setError(formError(e));
    } finally {
      update({ images: refs });
      uploadLock.current = false;
      onUpload(false);
      setUploading(false);
    }
  }
  return (
    <fieldset className="move-section">
      <legend>{"第 " + (index + 1) + " 件物品"}</legend>
      <div className="move-grid">
        <label className="field">
          物品名称
          <input
            value={item.title}
            onChange={(e) => update({ title: e.target.value })}
          />
        </label>
        <label className="field">
          物品所在地
          <select
            value={item.city}
            onChange={(e) =>
              update({ city: e.target.value as DraftItem["city"] })
            }
          >
            <option value="">{"沿用默认 · " + cityLabel(city)}</option>
            {areaOptions}
          </select>
        </label>
      </div>
      <label className="field">
        使用情况
        <textarea
          rows={2}
          value={item.description}
          onChange={(e) =>
            update({ description: e.target.value.replace(/[\r\n]/g, " ") })
          }
        />
      </label>
      <div className="move-grid">
        <label className="field">
          定价方式
          <select
            value={item.mode === "expected" && item.range ? "range" : item.mode}
            onChange={(e) =>
              update({
                mode:
                  e.target.value === "range"
                    ? "expected"
                    : (e.target.value as DraftItem["mode"]),
                range: e.target.value === "range",
              })
            }
          >
            <option value="fixed">标价出售</option>
            <option value="expected">期望单价</option>
            <option value="range">期望区间</option>
            <option value="unpriced">暂不标价</option>
          </select>
        </label>
        {item.mode !== "unpriced" && (
          <label className="field">
            {item.range ? "区间下限（MOP）" : "金额（MOP）"}
            <input
              inputMode="decimal"
              value={item.amount}
              onChange={(e) => update({ amount: e.target.value })}
            />
          </label>
        )}
        {item.range && (
          <label className="field">
            区间上限（MOP）
            <input
              inputMode="decimal"
              value={item.upper}
              onChange={(e) => update({ upper: e.target.value })}
            />
          </label>
        )}
      </div>
      <div className="move-photos">
        {item.images.map((ref, i) => (
          <div key={ref}>
            <MediaPreview mediaRef={ref} alt={"商品媒体 " + (i + 1)} />
            <DeclarationField index={i} value={item.declarations[ref]} onChange={v=>update({declarations:{...item.declarations,[ref]:v}})}/>
            <MediaVerification mediaRef={ref} owner editing/>
            {i===0 ? <span>封面</span> : <button type="button" disabled={uploading}
              onClick={()=>update({images:[ref,...item.images.filter(r=>r!==ref)]})}>设为封面</button>}
            <button
              className="text-button"
              type="button"
              disabled={uploading}
              onClick={() => { void discardMedia(ref); update({ images: item.images.filter((_, j) => i !== j) }); }}
            >
              移除媒体 {i + 1}
            </button>
          </div>
        ))}
      </div>
      {item.images.length < 3 && (
        <label className="field">
          照片或视频（最多 3 份）
          <input
            type="file"
            aria-label="添加出清媒体"
            accept={mediaTypes}
            multiple
            disabled={uploading}
            onChange={(e) => {
              const files = Array.from(e.target.files ?? []);
              e.target.value = "";
              void upload(files);
            }}
          />
        </label>
      )}
      {uploading && <p role="status">正在上传媒体…</p>}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {remove && (
        <button
          type="button"
          className="text-button"
          disabled={uploading}
          onClick={() => { item.images.forEach(discardMedia); remove(); }}
        >
          移除此件
        </button>
      )}
    </fieldset>
  );
}

function useActiveForm() {
  const active = useRef(true);
  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
    };
  }, []);
  return active;
}
type FormProps = {
  userId: number;
  onCancel: () => void;
  onSuccess: (receipt: MoveReceipt) => void;
};
export function BatchForm({ userId, onCancel, onSuccess, parent="搬离出清" }: FormProps & {parent?:string}) {
  const [scene, setScene] = useState<Scene>("zhuhai");
  const [city, setCity] = useState<Scene>("zhuhai");
  const [schedule, setSchedule] = useState(newSchedule);
  const [drafts, setDrafts] = useState(() => [blankItem()]);
  const [uploads, setUploads] = useState(0);
  const [busy, setBusy] = useState(false);
  const writing = useRef(false);
  const activeForm = useActiveForm();
  const [error, setError] = useState("");
  async function submit() {
    if (writing.current || uploads) return;
    setError("");
    writing.current = true;
    setBusy(true);
    try {
      const items = batchItems(drafts, city);
      validateSchedule(schedule);
      const receipt = await performMove(userId, "/move-batches", {
        scene,
        ...schedule,
        items,
      });
      if (activeForm.current) onSuccess(receipt);
    } catch (e) {
      if (activeForm.current) setError(formError(e));
    } finally {
      writing.current = false;
      if (activeForm.current) setBusy(false);
    }
  }
  return (
    <>
      <button className="back-btn" disabled={busy || uploads>0} onClick={() => { if(!loadPendingMove(localStorage,userId)) drafts.flatMap(d=>d.images).forEach(discardMedia); onCancel(); }}>
          ‹ 返回{parent}
        </button>
      <CampusHeading><h1>一次发布多件</h1>
        <p>一次安排取件，每件闲置可单独议价、预留。</p>
      </CampusHeading>
      <form
        className="move-form move-batch-form"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <fieldset className="move-form-fields" disabled={busy}>
          <section className="pane batch-common"><h2>一起取件</h2>
          <div className="move-grid">
            <label className="field">
              取件地区
              <select
                value={scene}
                onChange={(e) => {
                  const next = e.target.value as Scene;
                  setScene(next);
                  setCity(next);
                }}
              >
                {Object.keys(scenes).map(value => (
                  <option key={value} value={value}>
                    {cityLabel(value)}
                  </option>
                ))}
              </select>
            </label>
            <details className="batch-extras"><summary>物品放在其他地区</summary>
            <label className="field">
              默认所在地
              <select
                value={city}
                onChange={(e) => setCity(e.target.value as Scene)}
              >
                {areaOptions}
              </select>
            </label></details>
          </div>
          <ScheduleFields schedule={schedule} change={setSchedule} />
          </section>
          <section className="pane batch-items"><h2>本批物品 · {drafts.length} / 8</h2>
          {drafts.map((item, i) => (
            <details className="batch-row" key={item.id} open={i===drafts.length-1}>
              <summary>第 {i+1} 件　{item.title || "填写物品信息"}{item.amount && item.mode!=="unpriced"?" · MOP "+item.amount:""}</summary>
            <ItemFields
              item={item}
              index={i}
              city={city}
              update={(values) =>
                setDrafts((rows) =>
                  rows.map((row) =>
                    row.id === item.id ? { ...row, ...values } : row,
                  ),
                )
              }
              remove={
                drafts.length > 1
                  ? () =>
                      setDrafts((rows) =>
                        rows.filter((row) => row.id !== item.id),
                      )
                  : undefined
              }
              onUpload={(start) => setUploads((n) => n + (start ? 1 : -1))}
            /></details>
          ))}
          {drafts.length < 8 && (
            <button
              className="secondary"
              type="button"
              onClick={() => setDrafts([...drafts, blankItem()])}
            >
              再加一件
            </button>
          )}
          </section>
        </fieldset>
        {error && (
          <p role="alert" className="error move-error">
            {error}
          </p>
        )}
        <button className="primary" disabled={busy || uploads > 0}>
          发布整批
        </button>
      </form>
    </>
  );
}

export function RenewalPreview({
  items,
  schedule,
}: {
  items: Item[];
  schedule: Schedule;
}) {
  return (
    <div className="move-section">
      <h3>本轮更新预览</h3>
      <ul>
        {items.map((i) => (
          <li key={i.item_id}>
            {i.title} #{i.item_id} · {cityLabel(i.city)} · {priceLabel(i)}
          </li>
        ))}
      </ul>
      <p>开放时段（澳门时间）</p>
      <ul>
        {schedule.windows.map((w, i) => (
          <li key={i}>{showWindow(w)}</li>
        ))}
      </ul>
      <p>最晚取件 · {localTime(schedule.deadline)}</p>
    </div>
  );
}
type Batch = Schedule & {id:number;scene:Scene;items:{id:number;title:string;state:number;current:boolean}[]};
// Keep the previous window lengths and spacing, in Macau local time.
function suggestedSchedule(batch: Batch): Schedule {
  const twoHours = 2 * 60 * 60 * 1000, day = 24 * 60 * 60 * 1000;
  const first = Math.min(...batch.windows.map(w=>Date.parse(w.start+"+08:00")));
  const days = Math.max(0,Math.ceil((Date.now()-first-twoHours)/day));
  const shift = (value:string) => new Date(Date.parse(value+"+08:00")+twoHours+days*day+8*60*60*1000).toISOString().slice(0,16);
  return {deadline:shift(batch.deadline),windows:batch.windows.map(w=>({start:shift(w.start),end:shift(w.end)}))};
}
export function BatchDetails({userId,selectedId,editing,onSelect,onEdit,onCreate,onBack,onItem,onSuccess,parent}: {
  userId:number;selectedId:number|null;editing:boolean;parent:string;onSelect:(id:number)=>void;onEdit:(id:number)=>void;
  onCreate:()=>void;onBack:()=>void;onItem:(id:number)=>void;onSuccess:(receipt:MoveReceipt)=>void;
}){
  const [rows,setRows]=useState<Batch[]|null>(null),[error,setError]=useState(""),[attempt,retry]=useState(0);
  const [schedule,setSchedule]=useState(newSchedule),[busy,setBusy]=useState(false);
  const [selected,setSelected]=useState<number[]>([]);
  const [preview,setPreview]=useState<Item[]|null>(null);
  const locked=useRef(false);
  useEffect(()=>{let active=true;
    api<{batches:Batch[]}>("/move-batches").then(data=>{if(active)setRows(data.batches);}).catch(e=>{if(active)setError(formError(e));});
    return ()=>{active=false;};
  },[userId,selectedId,editing,attempt]);
  const batch=selectedId?rows?.find(b=>b.id===selectedId):rows?.[0];
  useEffect(()=>{
    if(editing && batch?.windows.length)setSchedule(suggestedSchedule(batch));
    setSelected([]);setPreview(null);
  },[editing,batch]);
  const eligible=batch?.items.filter(i=>i.current && i.state===1)??[];
  async function review(){
    if(locked.current || !batch || !selected.length)return;
    locked.current=true;setBusy(true);setError("");
    try{
      validateSchedule(schedule);
      const items=await Promise.all(selected.map(id=>api<Item>("/items/"+id)));
      if(items.some(i=>i.state!==1 || i.move_out?.batch_id!==batch.id)){
        retry(i=>i+1);throw new Error("部分物品状态已改变，请重新选择。");
      }
      setPreview(items);
    }catch(e){setError(formError(e));}finally{locked.current=false;setBusy(false);}
  }
  async function update(){
    if(locked.current || !batch || !preview?.length)return;
    locked.current=true;setBusy(true);setError("");
    try{
      const receipt=await performMove(userId,"/move-batches/"+batch.id+"/renew",{...schedule,item_ids:preview.map(i=>i.item_id)});
      onSuccess(receipt);
    }catch(e){setError(formError(e));}finally{locked.current=false;setBusy(false);}
  }
  if (rows && !rows.length && !editing && !selectedId && !error)
    return <BatchForm userId={userId} parent={parent} onCancel={onBack} onSuccess={r=>{
      setRows(null); onSelect(r.batch_id);retry(i=>i+1);
    }}/>;
  const arrangement=batch && <dl className="details"><dt>地点</dt><dd>{cityLabel(batch.scene)}</dd>
    {batch.windows.map((w,i)=><div key={w.start} style={{display:"contents"}}><dt>{i===0?"时段":""}</dt><dd>{showWindow(w)}</dd></div>)}</dl>;
  return <><button className="back-btn" disabled={busy} onClick={onBack}>‹ 返回{parent}</button>
    <CampusHeading><h1>{editing?"更新取件时段":"搬离出清"}</h1></CampusHeading>
    {error && <p role="alert">{error} <button onClick={()=>{setError("");retry(i=>i+1);}}>重试</button></p>}
    {!rows&&!error && <p role="status">正在读取批次…</p>}
    {rows && !batch && <section className="pane"><h2>本批物品</h2><p>{selectedId?"当前批次不可用。":"还没有搬离出清批次。"}</p><button className="white-button" onClick={onCreate}>新建批次</button></section>}
    {batch && (editing?<div className="pair"><section className="pane"><h2>当前安排</h2>{arrangement}</section>
      <section className="pane">{preview?<><RenewalPreview items={preview} schedule={schedule}/><div className="actions">
        <button className="white-button" disabled={busy} onClick={()=>void update()}>确认更新时段</button>
        <button className="small-link" disabled={busy} onClick={()=>setPreview(null)}>返回修改</button></div></>:
        <><h2>可取时段</h2><fieldset disabled={busy}><legend>选择要续期的在售物品</legend>
          {eligible.map(i=><label key={i.id} className="row"><input type="checkbox" checked={selected.includes(i.id)}
            onChange={e=>setSelected(ids=>e.target.checked?[...ids,i.id]:ids.filter(id=>id!==i.id))}/> {i.title}</label>)}
          {!eligible.length && <p>本批没有可续期的物品。</p>}
          <ScheduleFields schedule={schedule} change={setSchedule}/></fieldset>
          <button className="white-button" disabled={busy||!selected.length} onClick={()=>void review()}>预览更新</button></>}</section></div>:
      <div className="pair"><section className="pane"><div className="bar"><h2>本批物品</h2>
        {rows && rows.length>1 && <select aria-label="选择批次" value={batch.id} onChange={e=>onSelect(Number(e.target.value))}>{rows.map(b=><option key={b.id} value={b.id}>批次 #{b.id}</option>)}</select>}</div>
        {batch.items.map(i=><div className="row" key={i.id}><h3>{i.title}</h3><p className="meta">{["","在售","已预留","已售出","已下架"][i.state]}</p><button className="small-link" onClick={()=>onItem(i.id)}>查看物品</button></div>)}</section>
        <section className="pane"><h2>取件安排</h2>{arrangement}<div className="actions">{eligible.length>0 && <button className="white-button" onClick={()=>onEdit(batch.id)}>更新取件时段</button>}
          <button className="small-link" onClick={onCreate}>新建批次</button></div></section></div>)}</>;
}
