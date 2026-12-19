import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { api, ApiError, bytes, cents, post } from "./api";
import { CampusHeading } from "./CampusHeading";
import { amountText } from "./pricing";
import { cityLabel } from "./marketViews";
import { ConfirmAction } from "./ConfirmAction";

import { definitivePublishFailure } from "./publication";
import { forgetWantedOperation, rememberWantedOperation, submitWantedOperation, type WishCard as Card } from "./wantedData";
export type WishSeed = {title:string; public:boolean; city?:string; budget?:number;postId?:number;parent?:string;convert?:boolean};
const blank:Card={rule_id:0,post_id:0,title:"",note:"",city:"macau_campus",public:false,done:false,enabled:true,private_budget:0,public_budget:0};
const cities=["macau_campus","macau_offcampus","zhuhai","macau","both"];
const regionName=(city:string|null)=>city==="both"?"两地皆可":city?cityLabel(city):"地区不限";
const budget=(c:Card)=>c.public?c.public_budget:c.private_budget;
const bill=(n:number)=>n?<span className="amount"><small>MOP</small> {amountText(n)}</span>:<span className="meta">预算面议</span>;

export function WishBook({userId,seed,back,backToSource,onSaved,onPublic,onPending,onExpired}:{userId:number;onPending:()=>void;seed:WishSeed|null;back:()=>void;backToSource:()=>void;onSaved?:(card:Card)=>void;onPublic:(id:number)=>void;onExpired:()=>void}) {
  const [cards,setCards]=useState<Card[]>([]),[loading,setLoading]=useState(true);
  const [filter,setFilter]=useState("全部心愿"),[view,setView]=useState<"list"|"edit"|"detail">(seed?"edit":"list");
  const [selected,setSelected]=useState<Card>(()=>seed?{...blank,title:seed.title,public:seed.public,city:seed.city??blank.city,[seed.public?"public_budget":"private_budget"]:seed.budget??0}:blank);
  const [value,setValue]=useState(()=>budget(selected)?amountText(budget(selected)):"");
  const [preview,setPreview]=useState<Card|null>(null);
  const saving=useRef(false);
  const [busy,setBusy]=useState(false),[error,setError]=useState("");
  const operation=useRef({body:"",id:""}),alive=useRef(true);
  const handle=useCallback((e:unknown)=>{if(e instanceof ApiError && e.status===401)onExpired();else setError(e instanceof Error?e.message:"请稍后重试");},[onExpired]);
  const read=useCallback(async()=>{setLoading(true);try{const data=await api<{cards:Card[]}>("/wish-cards");if(alive.current)setCards(data.cards);}catch(e){if(alive.current)handle(e);}finally{if(alive.current)setLoading(false);}},[handle]);
  useEffect(()=>{alive.current=true;void read();return ()=>{alive.current=false;};},[read]);
  const openedPost=useRef(0), detailParent=useRef<Card|null>(null);
  useEffect(()=>{
    if(!seed?.postId || openedPost.current===seed.postId || !cards.length)return;
    const original=cards.find(c=>c.post_id===seed.postId);
    const card=original && {...original,public:seed.convert?false:original.public};
    openedPost.current=seed.postId;
    if(card){setSelected(card);setValue(budget(card)?amountText(budget(card)):"");setView("edit");}
    else {setView("list");setError("这条求购没有设置私人提醒。查看求购可以回复同学或结束求购。");}
  },[seed,cards]);
  function edit(c:Card,visible=c.public){
    detailParent.current=view==="detail"?selected:null;
    const draft={...c,public:visible};setSelected(draft);setValue(budget(draft)?amountText(budget(draft)):"");setView("edit");setError("");
  }
  function open(c:Card){if(c.public){onPublic(c.post_id);return;}setSelected(c);setView("detail");}
  async function save(c:Card,confirmed=false) {
    if(saving.current || (seed?.postId && selected.post_id!==seed.postId))return;
    setError("");
    if(!c.title.trim()||bytes(c.title.trim())>63||Array.from(c.note.trim()).length>500){setError("请填写简短的物品名称，具体需求可写 500 字。");return;}
    if(c.public && view==="edit" && !confirmed){setPreview(c);return;}
    const {enabled,...fields}=c;
    const body=JSON.stringify(fields);
    saving.current=true;setBusy(true);
    try{
      if(confirmed){
        const op=rememberWantedOperation(localStorage,userId,"/wish-cards",fields);
        try {
          await submitWantedOperation(op);
        } catch(e) {
          if(definitivePublishFailure(e)) forgetWantedOperation(localStorage,userId,op.id);
          else onPending();
          throw e;
        }
        forgetWantedOperation(localStorage,userId,op.id);
        setPreview(null);
      } else {
        if(operation.current.body!==body)operation.current={body,id:crypto.randomUUID()};
        await api("/wish-cards",{method:"POST",headers:{"X-Operation-Id":operation.current.id},body});
      }
      operation.current={body:"",id:""};if(onSaved){onSaved(c);return;}
      if (filter!=="全部心愿") setFilter(c.public?"公开求购":"私人心愿");
      setView("list");await read();toast.success("心愿卡已保存");
    }catch(e){handle(e);}finally{saving.current=false;setBusy(false);}
  }
  function currentDraft(){return {...selected,[selected.public?"public_budget":"private_budget"]:cents(value,true)};}
  const goUp=()=>{setError("");if(view==="list")back();else if(seed?.parent)backToSource();else if(view==="edit" && detailParent.current){setSelected(detailParent.current);detailParent.current=null;setView("detail");}else setView("list");};
  const filtered=cards.filter(c=>filter==="全部心愿"||c.public===(filter==="公开求购"));
  const cancelReminder=(c:Card)=><ConfirmAction label="取消心愿" confirmLabel="确认取消心愿" busy={busy}
    question={c.public?"取消私人到货提醒？公开求购会保留。":"确认移除这张心愿卡？"}
    onConfirm={async()=>{setBusy(true);try{await post("/wishes/"+c.rule_id+"/cancel");setView("list");await read();}catch(e){handle(e);}finally{setBusy(false);}}}/>;
  const actions=(c:Card)=><div className="actions">{<>
    <button className="small-link" onClick={()=>edit(c)}>{c.public?"编辑求购":"编辑心愿"}</button>
    <button className="small-link" onClick={()=>edit(c,!c.public)}>{c.public?"转为私人心愿":"转为公开求购"}</button>
    <button className="small-link" disabled={busy} onClick={()=>void save({...c,done:!c.done})}>{c.done?"重新寻找":"标记已找到"}</button>
  </>}</div>;
  if(preview)return <section className="pane" aria-label="求购预览"><h1>求购预览</h1>
    <h2>{preview.title.trim()}</h2>
    <p>{regionName(preview.city)}</p>{preview.note.trim() && <p>{preview.note.trim()}</p>}
    {preview.public_budget>0 && <p>公开预算 · MOP {amountText(preview.public_budget)}</p>}
    <p className="meta">确认后，同学可以看到以上信息并回应。</p>
    {error && <p className="error" role="alert">{error}</p>}
    <div className="actions"><button className="white-button" disabled={busy} onClick={()=>void save(preview,true)}>确认发布</button>
      <button className="small-link" disabled={busy} onClick={()=>{setPreview(null);setError("");}}>返回修改</button></div></section>;
  return <><button className="back-btn" onClick={goUp}>‹ 返回{view==="list"?"首页":seed?.parent||(view==="edit" && detailParent.current?"心愿详情":"我的心愿")}</button>
    <CampusHeading><h1>{view==="list"?"我的心愿":view==="detail"?selected.title:(selected.rule_id||selected.post_id)?"编辑我的卡片":selected.public?"发布公开求购":"填写心愿"}</h1></CampusHeading>
    {error && <p className="error" role="alert">{error} <button onClick={()=>void read()}>刷新</button></p>}
    {view==="list" && !cards.length ? <section className="pane">
      {loading ? <p role="status">正在读取心愿…</p> : !error && <>
        <h2>想找什么？</h2>
        <p className="meta">心愿默认仅自己可见，有货时会提醒你。</p>
        <button className="white-button" onClick={()=>edit(blank,false)}>＋ 填写心愿</button>
      </>}
    </section> : view==="list"?<><div className="controls"><div className="region" role="group" aria-label="心愿类型">
      {["全部心愿","私人心愿","公开求购"].map(x=><button key={x} aria-pressed={x===filter} onClick={()=>setFilter(x)}>{x}</button>)}</div>
      <button className="white-button" onClick={()=>edit(blank,filter==="公开求购")}>＋ {filter==="公开求购"?"发布求购":"填写心愿"}</button></div>
      <div className="group-stack">{[false,true].map(done=>{const rows=filtered.filter(c=>c.done===done),label=done?"已找到":"寻找中";
        if (!rows.length && (done || filtered.length))return null;
        return <section className="pane grouped-list" key={label} aria-label={label}><header><h2>{label}</h2><span className="group-total">{rows.length}</span></header>
          {rows.map(c=><article className="row" key={c.rule_id+"-"+c.post_id}><div className="name-price"><h3><button className="row-title" onClick={()=>open(c)}>{c.title}</button></h3>{bill(budget(c))}</div>
            <p className="wish-meta"><span className="mint-tag">{c.public?"公开求购":"私人心愿"}</span><span className="meta">{regionName(c.city)}</span></p>
            {c.note && <p>{c.note}</p>}{actions(c)}{c.public && !!c.rule_id && <details><summary>私人到货提醒</summary>{cancelReminder(c)}</details>}</article>)}
          {!rows.length && <p className="meta">{loading?"正在读取…":"暂无"+filter+"。"}</p>}</section>;})}</div></>:
    view==="edit"?<section className="pane"><form onSubmit={e=>{e.preventDefault();try{void save(currentDraft());}catch(err){handle(err);}}}>
      <fieldset className="visibility"><legend>谁可以看</legend><div className="region">{[false,true].map(pub=><label key={String(pub)}>
        <input type="radio" name="visibility" checked={pub===selected.public} onChange={()=>{try{edit(currentDraft(),pub);}catch(e){handle(e);}}}/> {pub?"发布求购 · 同学可见":"有货提醒我 · 仅自己可见"}</label>)}</div></fieldset>
      <label className="field">想找什么<input required value={selected.title} onChange={e=>setSelected({...selected,title:e.target.value})}/></label>
      <label className="field">具体需求<textarea rows={2} value={selected.note} onChange={e=>setSelected({...selected,note:Array.from(e.target.value).slice(0,500).join("")})}/></label>
      <label className="field">地区<select value={selected.city??""} onChange={e=>setSelected({...selected,city:e.target.value||null})}><option value="">地区不限</option>{cities.map(c=><option key={c} value={c}>{regionName(c)}</option>)}</select></label>
      <label className="field">{selected.public?"公开":"私人"}预算（MOP，可留空）<input type="number" step=".01" min=".01" max="99999" value={value} onChange={e=>setValue(e.target.value)}/></label>
      {selected.public && <p className="meta">确认发布后，同学可以看到以上内容。</p>}
      <div className="actions"><button className="white-button" disabled={busy || !!seed?.postId && selected.post_id!==seed.postId}>{selected.public?"预览求购":(selected.rule_id||selected.post_id)?"保存修改":"保存为私人心愿"}</button></div></form></section>:
      <section className="pane"><h2>私人心愿</h2><span className="mint-tag">仅自己可见</span><dl className="details"><dt>地区</dt><dd>{regionName(selected.city)}</dd>
        <dt>私人预算</dt><dd>{bill(selected.private_budget)}</dd><dt>具体需求</dt><dd>{selected.note||"尚未填写"}</dd></dl>{actions(selected)}
        <details><summary>提醒与管理</summary><div className="actions">
          {!selected.done && <button disabled={busy} onClick={async()=>{setBusy(true);try{await post("/wishes/"+selected.rule_id,{enabled:!selected.enabled});setSelected({...selected,enabled:!selected.enabled});await read();}catch(e){handle(e);}finally{setBusy(false);}}}>{selected.enabled?"暂停到货提醒":"恢复到货提醒"}</button>}
          {cancelReminder(selected)}</div></details></section>}
  </>;
}
