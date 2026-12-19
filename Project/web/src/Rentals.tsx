import { useEffect, useState, useRef, type FormEvent } from "react";
import { api, ApiError, cents, imageUrl, money } from "./api";
import { ConfirmAction } from "./ConfirmAction";
import { CampusHeading } from "./CampusHeading";
import { discardMedia, uploadMedia } from "./MediaPreview";
import { cityLabel, publicationAreas } from "./marketViews";

type Listing = {
  id: number; owner: number; title: string; description: string; area: string; photo: string;
  start: number | null; end: number | null; rate_kind: string; rate: number | null;
  deposit_kind: string; deposit: number | null; availability: string;
};
type Agreement = {
  id: number; owner: number; borrower: number; title: string; state: string; version: number;
  start: number; end: number; rent: number | null; deposit: number | null; conditions: string;
  owner_ok: number; borrower_ok: number; given: number; taken: number; returned: number; received: number;
  active_start: number | null; active_end: number | null; active_rent: number | null;
  active_deposit: number | null; active_conditions: string | null; overdue: number; blocked: number;
};
type Note = { id: number; sender: number; body: string };
type Window = { start: string; end: string };
const emptyWindow = {start: "", end: ""};
const price = (value: number | null) => value === null ? "待商议" : "MOP " + money(value);
const local = (epoch: number | null) => epoch ? new Date((epoch + 28800)*1000).toISOString().slice(0,16) : "";
const display = (epoch: number | null) => local(epoch).replace("T", " ") || "待商议";
const value = (text: string) => text === "0" || /^0\.0{1,2}$/.test(text) ? 0 : cents(text);
const rates = {free:"免费借用", session:"按次", day:"日租", week:"周租", month:"月租", negotiable:"租金面议"};
const deposits = {none:"免押", fixed:"固定押金", negotiable:"押金面议"};
const states: Record<string,string> = {pending:"商议中", reserved:"已预约", borrowing:"借用中", returned:"已归还", cancelled:"已取消"};
const availability: Record<string, string> = {available:"可提前预约", negotiable:"时间待确认", unavailable:"超出可借时间", booked:"该时段已预约"};

function useRentalAction() {
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const current=useRef(false);
  async function run<T>(payload: object) {
    if (current.current) return;
    current.current=true;
    setBusy(true); setError("");
    const body=JSON.stringify(payload);
    const cache="mcm-rental-pending:" + body;
    const operation=sessionStorage.getItem(cache) || crypto.randomUUID();
    sessionStorage.setItem(cache,operation);
    try {
      const result=await api<T>("/rentals/actions",{method:"POST",body,headers:{"X-Operation-Id":operation}});
      sessionStorage.removeItem(cache);
      return result;
    } catch (err) {
      if (!(err instanceof ApiError && err.uncertain)) sessionStorage.removeItem(cache);
      setError(err instanceof Error ? err.message : "操作失败");
    } finally {
      current.current=false; setBusy(false);
    }
  }
  return {run,busy,error,setError};
}

function TimeFields({value,onChange}: {value:Window;onChange:(time:Window)=>void}) {
  return <fieldset>
    <legend>澳门当地时间</legend>
    <label>取件时间<input type="datetime-local" value={value.start} onChange={e=>onChange({...value,start:e.target.value})}/></label>
    <label>归还时间<input type="datetime-local" value={value.end} onChange={e=>onChange({...value,end:e.target.value})}/></label>
  </fieldset>;
}

export function RentalPublish({onBack,onPublished,parent="发布闲置"}: {onBack:()=>void;onPublished:()=>void;parent?:string}) {
  const [title,setTitle]=useState("");
  const [description,setDescription]=useState("");
  const [area,setArea]=useState("");
  const [photo,setPhoto]=useState("");
  const [uploading,setUploading]=useState(false);
  const [time,setTime]=useState(emptyWindow);
  const [rateKind,setRateKind]=useState<keyof typeof rates>("free");
  const [depositKind,setDepositKind]=useState<keyof typeof deposits>("none");
  const [rate,setRate]=useState("");
  const [deposit,setDeposit]=useState("");
  const {run,busy,error,setError}=useRentalAction();
  async function upload(file?: File) {
    if (!file) return;
    setUploading(true); setError("");
    try {
      const saved=await uploadMedia(file);
      if (saved.kind !== "image") { void discardMedia(saved.ref); throw new Error("请选择实拍照片"); }
      if (photo) void discardMedia(photo);
      setPhoto(saved.ref);
    } catch (err) {setError(err instanceof Error ? err.message : "上传失败");}
    finally {setUploading(false);}
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      if (!photo) throw new Error("请上传物品实拍");
      const listing=await run<Listing>({
        action:"publish",title:title.trim(),description:description.trim(),area,photo,...time,
        rate_kind:rateKind,rate:rateKind==="free"||rateKind==="negotiable"?undefined:cents(rate),
        deposit_kind:depositKind,deposit:depositKind==="fixed"?cents(deposit):undefined,
      });
      if (listing) onPublished();
    } catch(err) {setError(err instanceof Error ? err.message : "请检查发布资料");}
  }
  return <>
    <button type="button" className="back-btn" disabled={busy||uploading} aria-label={"返回"+parent}
      onClick={()=>{if(photo) void discardMedia(photo);onBack();}}>‹ 返回{parent}</button>
    <CampusHeading><h1>借出／出租</h1></CampusHeading>
    <form className="pane rental-form" onSubmit={e=>void submit(e)}>
      <label>物品名称<input required value={title} onChange={e=>setTitle(e.target.value)}/></label>
      <label>使用情况<textarea required value={description} onChange={e=>setDescription(e.target.value)}/></label>
      <label>物品所在地<select value={area} required onChange={e=>setArea(e.target.value)}>
        <option value="">选择区域</option>{publicationAreas.map(city=><option key={city} value={city}>{cityLabel(city)}</option>)}
      </select></label>
      <label>物品实拍<input type="file" accept="image/jpeg,image/png,image/webp" disabled={busy||uploading}
        onChange={e=>void upload(e.target.files?.[0])}/></label>
      {photo && <img className="rental-photo" src={imageUrl(photo)} alt="待发布物品实拍"/>}
      <details>
        <summary>租金、押金和可借时间</summary>
        <label>租金方式<select value={rateKind} onChange={e=>setRateKind(e.target.value as keyof typeof rates)}>
          {Object.entries(rates).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
        {rateKind!=="free" && rateKind!=="negotiable" && <label>参考租金（MOP）<input value={rate} onChange={e=>setRate(e.target.value)}/></label>}
        <label>押金方式<select value={depositKind} onChange={e=>setDepositKind(e.target.value as keyof typeof deposits)}>
          {Object.entries(deposits).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
        {depositKind==="fixed" && <label>押金（MOP）<input value={deposit} onChange={e=>setDeposit(e.target.value)}/></label>}
        <p>留空表示时间可商议。</p><TimeFields value={time} onChange={setTime}/>
      </details>
      <p className="meta">{rates[rateKind]}{rateKind!=="free" && rateKind!=="negotiable" && rate && " MOP "+rate} · {depositKind==="fixed" && deposit ? "押金 MOP "+deposit : deposits[depositKind]} · {time.start && time.end ? "已填写可借时间" : "时间可商议"}</p>
      {error && <p role="alert">{error}</p>}
      <button className="primary" type="submit" disabled={busy||uploading}>{uploading?"正在上传":"发布借租物品"}</button>
    </form>
  </>;
}

async function pages<T extends {id:number}>(path:string,key:string,input?:URLSearchParams) {
  const result:T[]=[];
  const params=new URLSearchParams(input);
  while (true) {
    const response=await api<Record<string,T[]>>(path+"?"+params);
    const next=response[key];
    result.push(...next);
    if(next.length<4) return result;
    params.set("after",String(next[next.length-1].id));
  }
}

export function RentalMarket({userId,onBack,onOrder}: {userId:number;onBack:()=>void;onOrder:(id:number)=>void}) {
  const [listings,setListings]=useState<Listing[]>([]);
  const [filter,setFilter]=useState(emptyWindow);
  const [when,setWhen]=useState(emptyWindow);
  const [changeTime,setChangeTime]=useState(false);
  const [selected,setSelected]=useState<number|null>(null);
  const [search,setSearch]=useState("");
  const [region,setRegion]=useState("");
  const [ready,setReady]=useState(false);
  const [publishing,setPublishing]=useState(false);
  const [applied,setApplied]=useState(false);
  const requestId=useRef(0);
  const {run,busy,error,setError}=useRentalAction();
  async function load(reset=false) {
    const id=++requestId.current;
    setError("");
    setReady(false);
    setSelected(null);
    try {
      const params=new URLSearchParams();
      if(!reset) {
        if(filter.start || filter.end) {params.set("start",filter.start);params.set("end",filter.end);}
        if(region) params.set("area",region);
        if(search.trim()) params.set("search",search.trim());
      }
      const rows=await pages<Listing>("/rentals/items","items",params);
      if (id!==requestId.current) return;
      setApplied(params.toString()!=="");
      const rank:Record<string,number>={available:0,negotiable:1,booked:2,unavailable:3};
      setListings(rows.sort((a,b)=>rank[a.availability]-rank[b.availability] || b.id-a.id));
      setReady(true);setError("");
    } catch(err) {if (id===requestId.current) setError(err instanceof Error ? err.message : "读取失败");}
  }
  function showAll() {
    setFilter(emptyWindow); setSearch(""); setRegion("");
    void load(true);
  }
  useEffect(()=>{void load();},[]);
  async function request(item: number, chat: boolean) {
    if (!chat && (!when.start || !when.end)) {setError("请填写取件和归还时间");return;}
    const order=await run<Agreement>({action:"request",item,...(chat?{}:when)});
    if(order) onOrder(order.id);
  }
  if(publishing) return <RentalPublish parent="借租列表" onBack={()=>setPublishing(false)}
    onPublished={()=>{setPublishing(false);showAll();}}/>;
  return <>
    <button type="button" className="back-btn" onClick={onBack}>‹ 返回集市闲置</button>
    <CampusHeading><h1>借／租</h1></CampusHeading>
    <form className="pane rental-form" onSubmit={e=>{e.preventDefault();void load();}}>
      <div className="rental-search">
        <input aria-label="搜索借租物品" placeholder="想借什么？" value={search} onChange={e=>setSearch(e.target.value)}/>
        <button className="white-button" aria-label="查找可借物品">查找</button>
      </div>
      <details>
        <summary>按地区和时间筛选{(region || filter.start || filter.end) && "（已填写）"}</summary>
        <label>借租物品所在地<select value={region} onChange={e=>setRegion(e.target.value)}>
          <option value="">全部区域</option>{publicationAreas.map(city=><option key={city} value={city}>{cityLabel(city)}</option>)}
        </select></label>
        <TimeFields value={filter} onChange={setFilter}/>
        <button className="white-button">应用筛选</button>
      </details>
      {(applied || search || region || filter.start || filter.end) && <button type="button" className="small-link" onClick={showAll}>清空筛选</button>}
    </form>
    <div className="bar content-gap">
      <h2>借租物品</h2>
      <button className="white-button" onClick={()=>setPublishing(true)}>＋ 借出／出租</button>
    </div>
    {error && <p role="alert">{error}</p>}
    {!ready && !error && <p role="status">正在查找…</p>}
    {ready && !listings.length && <p className="meta">{applied?"没有符合条件的物品，试试清空筛选。":"还没有同学发布借租物品。"}</p>}
    {ready && listings.map(item=><article key={item.id} className="pane content-gap rental-card">
      <img className="rental-photo" src={imageUrl(item.photo)} alt={item.title+"实拍"}/>
      <div><h2>{item.title}</h2><p>{item.description} · {cityLabel(item.area)}</p>
      <p>{availability[item.availability]}{item.start ? " · "+display(item.start)+" 至 "+display(item.end) : " · 时间可商议"}</p>
      <p>{rates[item.rate_kind as keyof typeof rates]}{item.rate ? " "+price(item.rate) : ""} · {item.deposit_kind==="fixed" ? "可退押金 "+price(item.deposit):deposits[item.deposit_kind as keyof typeof deposits]}</p>
      {userId!==item.owner && <div className="bar">
        <button disabled={busy} onClick={()=>{setSelected(item.id);setWhen(filter);setChangeTime(!filter.start||!filter.end);}}>申请借用</button>
        <button disabled={busy} onClick={()=>void request(item.id,true)}>聊一聊</button>
      </div>}
      {selected===item.id && <form className="rental-form" onSubmit={e=>{e.preventDefault();void request(item.id,false);}}>
        {changeTime ? <TimeFields value={when} onChange={setWhen}/> : <>
          <p>取件　{when.start.replace("T"," ")}<br/>归还　{when.end.replace("T"," ")}</p>
          <button type="button" className="small-link" onClick={()=>setChangeTime(true)}>修改时间</button>
        </>}
        <p className="meta">AI 检测能力有限，取件时请核对实物和成色。</p>
        <button disabled={busy}>提交借用申请</button>
        <button type="button" className="small-link" disabled={busy} onClick={()=>setSelected(null)}>取消</button>
      </form>}</div>
    </article>)}
  </>;
}

function RentalAgreement({order,userId,onChange}: {order:Agreement;userId:number;onChange:(order:Agreement)=>void}) {
  const [editing,setEditing]=useState(false);
  const [chat,setChat]=useState(false);
  const [notes,setNotes]=useState<Note[]>([]);
  const [message,setMessage]=useState("");
  const [time,setTime]=useState(emptyWindow);
  const [rent,setRent]=useState("");
  const [deposit,setDeposit]=useState("");
  const [conditions,setConditions]=useState("");
  const {run,busy,error,setError}=useRentalAction();
  const owner=userId===order.owner;
  const borrowing=order.state==="borrowing";
  const pending=order.state==="pending";
  const reserved=order.state==="reserved";
  const confirming = pending || (borrowing && order.end!==order.active_end && !order.returned && !order.received);
  const completeTerms = order.rent!==null && order.deposit!==null && !!order.start && !!order.end;
  const agreed = owner ? order.owner_ok : order.borrower_ok;
  const pickedUp = owner ? order.given : order.taken;
  const givenBack = owner ? order.received : order.returned;
  async function act(action:string, extra:object={}) {
    const result=await run<Agreement>({action,id:order.id,version:order.version,...extra});
    if(result) onChange(result);
    return result;
  }
  function edit() {
    setTime({start:local(order.start),end:local(order.end)});
    setRent(order.rent===null?"":money(order.rent));
    setDeposit(order.deposit===null?"":money(order.deposit));
    setConditions(order.conditions);setEditing(true);
  }
  async function revise(e:FormEvent) {
    e.preventDefault();
    try {
      const saved=await act("revise",{...time,rent:value(rent),deposit:value(deposit),conditions});
      if(saved) setEditing(false);
    } catch(err) {setError(err instanceof Error?err.message:"请填写本次总租金和押金");}
  }
  async function loadChat() {
    try {setNotes(await pages<Note>("/rentals/orders/"+order.id+"/notes","notes"));setChat(true);}
    catch(err) {setError(err instanceof Error?err.message:"读取对话失败");}
  }
  return <article className="pane content-gap rental-form">
    <h3>{order.title} · 约定 #{order.id}</h3>
    <p>{states[order.state]} · 我是{owner?"出借人":"借用人"}</p>
    <dl><dt>取件</dt><dd>{display(order.start)}</dd><dt>归还</dt><dd>{display(order.end)}</dd>
      <dt>本次租金总额</dt><dd>{price(order.rent)}</dd><dt>可退押金</dt><dd>{price(order.deposit)}</dd>
      {order.conditions && <><dt>退押条件</dt><dd>{order.conditions}</dd></>}</dl>
    <p className="meta">澳门时间 · 租金和押金由双方线下结算</p>
    {confirming && !editing && <p role="status">{!completeTerms ? "请先修改约定，补齐时间和费用。" : agreed ? "你已确认，等待对方确认。" :
      order.owner_ok || order.borrower_ok ? "对方已确认，请核对时间和费用。" : "双方确认后约定生效。"}</p>}
    {borrowing && order.active_end!==order.end && <p>现行约定至 {display(order.active_end)}，租金 {price(order.active_rent)}。续租须双方确认。</p>}
    {!!order.overdue && <p role="status">已到约定归还时间，待核对</p>}
    {!!order.blocked && <p role="status">上一位尚未确认归还，请联系对方改约或取消。</p>}
    {reserved && !order.blocked && <p role="status">{pickedUp ? "你已确认交接，等待对方确认。" :
      (owner ? order.taken : order.given) ? "对方已确认，请在实际交接后确认。" : "见面交接后再确认取件。"}</p>}
    {borrowing && !!(order.returned || order.received) && <p role="status">{givenBack ? "你已确认归还，等待对方确认。" : "对方已确认归还，请核对物品。"}</p>}
    {!editing && <div className="actions">
      {confirming && !agreed && completeTerms &&
        <button className="white-button" disabled={busy} onClick={()=>void act("confirm")}>确认借租时间和费用</button>}
      {(pending||borrowing && !order.returned && !order.received) && <button disabled={busy} onClick={edit}>{borrowing?"申请续租":"修改约定"}</button>}
      {reserved && !pickedUp && <button className="white-button" disabled={busy||!!order.blocked} onClick={()=>void act("pickup")}>{owner?"已交给对方":"已取到"}</button>}
      {borrowing && !givenBack && <button className="white-button" disabled={busy} onClick={()=>void act("return")}>{owner?"已收回":"已交还"}</button>}
      <button disabled={busy} onClick={()=>chat?setChat(false):void loadChat()}>{chat?"收起借租对话":"打开借租对话"}</button>
      {(pending||reserved) && !order.given && !order.taken && <ConfirmAction key={order.version} label="取消预约" confirmLabel="确认取消预约"
        question="取消后需重新申请，确定取消预约？" busy={busy} onConfirm={()=>void act("cancel")}/>}
    </div>}
    {editing && <form className="rental-form" onSubmit={e=>void revise(e)}>
      <TimeFields value={time} onChange={setTime}/>
      <label>本次租金总额（MOP）<input required value={rent} onChange={e=>setRent(e.target.value)}/></label>
      <label>可退押金（MOP）<input required readOnly={borrowing} value={deposit} onChange={e=>setDeposit(e.target.value)}/></label>
      <label>退押条件<textarea readOnly={borrowing} value={conditions} onChange={e=>setConditions(e.target.value)}/></label>
      <div className="actions"><button className="white-button" disabled={busy}>保存新版约定</button>
        <button type="button" disabled={busy} onClick={()=>{setEditing(false);setError("");}}>取消修改</button></div>
    </form>}
    {chat && <form className="rental-form" onSubmit={async e=>{
      e.preventDefault();if(await act("note",{body:message.trim()})){setMessage("");void loadChat();}
    }}>
      <h4>借租对话</h4>
      {notes.map(note=><p key={note.id}>{note.sender===userId?"我":"对方"}：{note.body}</p>)}
      <label>消息<textarea required value={message} onChange={e=>setMessage(e.target.value)}/></label>
      <button disabled={busy}>发送借租消息</button>
    </form>}
    {error && <p role="alert">{error}</p>}
  </article>;
}

export function RentalOrders({userId,selected,onPresence}: {userId:number;selected:number|null;onPresence:(any:boolean)=>void}) {
  const [orders,setOrders]=useState<Agreement[]>([]);
  const [error,setError]=useState("");
  async function load() {
    try {setOrders((await pages<Agreement>("/rentals/orders","orders")).reverse());setError("");}
    catch(err) {setError(err instanceof Error?err.message:"读取失败");}
  }
  useEffect(()=>{void load();},[]);
  useEffect(()=>{onPresence(!!orders.length || !!error);},[orders.length,error,onPresence]);
  if(!orders.length && !error)return null;
  return <section className="pane content-gap">
    <div className="bar"><h2>借租约定</h2><button aria-label="刷新借租约定" onClick={()=>void load()}>刷新</button></div>
    {error && <p role="alert">{error}</p>}

    {[...orders].sort((a,b)=>Number(b.id===selected)-Number(a.id===selected)).map(order=><RentalAgreement
      key={order.id} order={order} userId={userId} onChange={saved=>setOrders(previous=>previous.map(row=>row.id===saved.id?saved:row))}/>)}
  </section>;
}
