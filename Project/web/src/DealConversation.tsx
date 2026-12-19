import { MediaConversation } from "./MediaConversation";
import { AgreementEditor, ContactControls, type Agreement, type Contact } from "./ConversationTerms";
import { MediaPreview, discardMedia, uploadMedia, mediaTypes } from "./MediaPreview";
import type { MediaInfo } from "./MediaPreview";
import { ChatOrderPickup, PickupEditor } from "./MovePickup";
import { performMove } from "./moveOut";
import type { MoveOut, Pickup, Window } from "./moveOut";
import { MeetingPanel } from "./MeetingPanel";
import type { Item } from "./api";
import { amountText, priceLabel } from "./pricing";
import { Check, Clock3, Paperclip } from "lucide-react";
import { readDisclosure } from "./disclosure";
import { ProductImage } from "./ProductCard";
import { HandoverMark } from "./CampusMarks";
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { api, bytes, cents, money, post } from "./api";

import { cityLabel, conversationAccess } from "./marketViews";

const PhotoViewer=lazy(()=>import("./PhotoViewer"));

type Message = { id: number; sender_id: number; text: string; sent_at?: number; attachment?:MediaInfo };
type Conversation = {
  agreement?:Agreement; contact?:Contact;
  seller_id: number; buyer_id: number; trade_id: number; price_cents: number;
  seller_agreed: boolean; buyer_agreed: boolean; offer_state: number; item_state: number;
  version: number; trade_state: number; more: boolean; messages: Message[];
};

const dayInMacau = new Intl.DateTimeFormat("zh-CN", {timeZone: "Asia/Macau", year: "numeric", month: "2-digit", day: "2-digit"});
const clockInMacau = new Intl.DateTimeFormat("zh-CN", {timeZone: "Asia/Macau", hour: "2-digit", minute: "2-digit", hourCycle: "h23"});

function MessageTime({seconds}: {seconds: number}) {
  const date = new Date(seconds * 1000);
  const day = dayInMacau.format(date);
  return <time dateTime={date.toISOString()}>{day === dayInMacau.format(new Date()) ? "今天" : day} {clockInMacau.format(date)}</time>;
}

export function DealConversation({ roleInTitle = false, initialQuote=false, offerId, item: initialItem, userId, onChange, onTradeClosed, campus = false, completed = false, wantedHistory = false }: {
  item?: Item; initialQuote?:boolean; roleInTitle?: boolean; campus?: boolean; completed?: boolean; wantedHistory?: boolean; offerId: number; userId: number; onChange: () => Promise<void>; onTradeClosed: (tradeId: number, state: number) => void;
}) {
  const [freshItem,setFreshItem]=useState<Item|null>(null);
  const item=freshItem??initialItem;
  const loadedVersion=useRef<number|null>(null);
  const lastItem=useRef(initialItem);
  const [itemUpdates,setItemUpdates]=useState<string[]>([]);
  const [state, setState] = useState<Conversation | null>(null);
  const [moveState, setMoveState] = useState<{move:MoveOut;pickup:Pickup}|null>(null);
  const moveItemId=item?.move_out ? item.item_id : 0;
  const [photoOpen,setPhotoOpen]=useState(false);
  const [showContact, setShowContact] = useState(false);
  const [editingTerms,setEditingTerms]=useState(false);
  const [attachment,setAttachment] = useState<MediaInfo|null>(null);
  const [uploading,setUploading] = useState(false);
  const attachmentNonce = useRef(crypto.randomUUID());
  async function prepareAttachment(file: File | undefined) {
    if(!file) return;
    setUploading(true); setError("");
    try {
      const next = await uploadMedia(file);
      if(attachment) void discardMedia(attachment.ref);
      setAttachment(next); attachmentNonce.current=crypto.randomUUID();
    } catch(e) {setError(e instanceof Error ? e.message : "附件上传失败");}
    finally {setUploading(false);}
  }
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  const [loadError, setLoadError] = useState("");
  const [priceEdit, setPriceEdit] = useState<{ value: string; version: number } | null>(null);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [busy, setBusy] = useState(false);
  const working = useRef(false);
  const active = useRef(true);
  const sequence = useRef(0);
  const previous = useRef<Message[]>([]);
  const nonce = useRef(crypto.randomUUID());
  const list = useRef<HTMLOListElement>(null);
  const nearBottom = useRef(true);
  const base = "/offers/" + offerId;
  const currentMove = moveState && !loadError && moveState.pickup.version===state?.version &&
    moveState.move.batch_id===moveState.pickup.batch_id ? moveState : null;
  const refresh = useCallback(async () => {
    const version = ++sequence.current;
    let messages = previous.current;
    try {
      let page: Conversation;
      do {
        const after = messages.length ? messages[messages.length - 1].id : 0;
        page = await api<Conversation>(base + "/conversation?after=" + after);
        if (!active.current || version !== sequence.current) return;
        if (!wantedHistory && ((!completed && page.trade_state === 3) || page.trade_state === 4)) {
          onTradeClosed(page.trade_id, page.trade_state);
          return;
        }
        messages = messages.concat(page.messages);
      } while (page.more);
      previous.current = messages;
      // Show the current item terms before exposing a button for the new version.
      if (campus && !page.trade_id && initialItem && [1,5].includes(page.offer_state) && loadedVersion.current!==page.version) {
        const current=await api<Item>("/items/"+initialItem.item_id);
        if (!active.current || version!==sequence.current)return;
        const previousItem=lastItem.current??initialItem;
        const changes=[];
        if(previousItem.title!==current.title) changes.push("名称");
        if(previousItem.description!==current.description) changes.push("使用情况或瑕疵说明");
        if(priceLabel(previousItem)!==priceLabel(current)) changes.push("标价（原为 "+priceLabel(previousItem)+"）");
        if(previousItem.city!==current.city) changes.push("交接地区");
        if(previousItem.images.join()!==current.images.join()) changes.push("照片或视频");
        else if(lastItem.current && loadedVersion.current!==null &&
            JSON.stringify(previousItem.declarations)!==JSON.stringify(current.declarations)) changes.push("图片来源");
        if(changes.length) setItemUpdates(changes);
        lastItem.current=current;
        setFreshItem(current);
        loadedVersion.current=page.version;
      }
      setState({ ...page, messages });
      if (moveItemId && !page.trade_id && [1,5].includes(page.offer_state)) {
        // A seller can supersede this round while either participant keeps the chat open.
        const [current, pickup] = await Promise.all([
          api<Item>("/items/" + moveItemId), api<Pickup>(base + "/pickup"),
        ]);
        if (!active.current || version !== sequence.current) return;
        setMoveState(current.move_out ? {move:current.move_out,pickup} : null);
      }
      setLoadError("");
    } catch (e) {
      if (active.current && version === sequence.current)
        setLoadError(e instanceof Error ? e.message : "对话暂时无法加载");
    }
  }, [base, completed, wantedHistory, onTradeClosed, moveItemId, campus, initialItem?.item_id]);

  useEffect(() => {
    active.current = true;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      await refresh();
      if (!cancelled) timer = setTimeout(poll, 1800);
    }
    void poll();
    return () => { cancelled = true; active.current = false; ++sequence.current; clearTimeout(timer); };
  }, [refresh]);

  useEffect(() => {
    if (list.current && nearBottom.current) list.current.scrollTop = list.current.scrollHeight;
  }, [state?.messages.length]);

  async function act(action: "attachment" | "send" | "price" | "agree-listed" | "agree" | "complete" | "cancel" | "pickup", window?:Window) {
    if (working.current || !state) return;
    working.current = true;
    setBusy(true);
    setError("");
    try {
      if(action==="attachment" && attachment) {
        await api(base+"/attachments",{method:"POST",headers:{"X-Operation-Id":attachmentNonce.current},
          body:JSON.stringify({ref:attachment.ref})});
        setAttachment(null); nearBottom.current=true;
      } else if (action === "send") {
        await api(base + "/messages", { method: "POST", headers: { "X-Operation-Id": nonce.current },
          body: JSON.stringify({ text: draft.trim() }) });
        if (!active.current) return;
        nonce.current = crypto.randomUUID();
        setDraft("");
        nearBottom.current = true;
      } else if (action === "price") {
        if (!priceEdit) return;
        const amount=cents(priceEdit.value);
        await post(base + "/price", { price_cents: amount, version: priceEdit.version });
        setPriceEdit(null);
        if (!moveItemId && campus && termsReady) {
          // Agree only to this exact price revision. An intervening edit must win.
          const agreedVersion=priceEdit.version+Number(state.price_cents!==amount);
          await post(base+"/agree",{version:agreedVersion});
        }
      } else if (action === "pickup" || (moveItemId && (action === "agree" || action === "agree-listed"))) {
        if (!currentMove || currentMove.move.expired)
          throw new Error("时段或报价已更新，请核对后再确认");
        const common = {batch_id:currentMove.move.batch_id,version:state.version};
        await performMove(userId,base+(action==="pickup"?"/pickup":"/move-agree"),
          action==="pickup" ? {...common,...window} : {...common,listed:action==="agree-listed"});
      } else if (action === "agree" || action === "agree-listed") {
        await post(base + "/" + action, { version: state.version });
      } else {
        const cancel = action === "cancel";
        await post("/trades/" + state.trade_id + (cancel ? "/cancel" : "/complete"));
        if (active.current) onTradeClosed(state.trade_id, cancel ? 4 : 3);
        return;
      }
      if (action !== "send" && action !== "attachment") await onChange();
    } catch (e) {
      if (active.current) setError(e instanceof Error ? e.message : "操作未完成");
    } finally {
      if (active.current) {
        await refresh();
        working.current = false;
        setBusy(false);
      }
    }
  }

  const openedQuote=useRef(false);
  useEffect(()=>{
    if(initialQuote && state && !openedQuote.current){
      openedQuote.current=true;
      setPriceEdit({value:state.price_cents?amountText(state.price_cents):"",version:state.version});
    }
  },[initialQuote,state]);

  if (!state) return <p role="status">{loadError || "正在打开对话…"}</p>;
  const buyer = state.buyer_id === userId;
  const both = state.seller_agreed && state.buyer_agreed;
  const mine = buyer ? state.buyer_agreed : state.seller_agreed;
  const inquiry = state.offer_state === 5;
  const {canSend, canNegotiate} = conversationAccess(state.offer_state,state.trade_state);
  const contactOpen=!state.contact?.blocked_by_me && !state.contact?.blocked_by_other && !state.contact?.retry_after;
  const termsReady=!campus || (!!state.agreement && state.agreement.version===state.version && !editingTerms);
  const priceChanged = priceEdit && priceEdit.version !== state.version;
  function editPrice() {
    if (state) setPriceEdit({ value: state.price_cents ? money(state.price_cents) : "", version: state.version });
  }
  const status = state.trade_state === 4 ? "交接已取消" : state.trade_state === 3 ? "交易已完成，双方可继续留言" : state.trade_state === 2 ? "双方已成交，待交接" : state.offer_state === 3 ? "报价已拒绝" :
    state.offer_state === 4 ? (state.item_state === 4 ? "商品已下架，本次协商已结束" : moveItemId ? "已被预留" : "商品已与其他同学成交") : inquiry ? "咨询中，还没有报价" : both ? "双方已成交，待交接" :
    state.buyer_agreed ? "买家已同意当前报价" :
    state.seller_agreed ? "卖家已同意当前报价" : "等待买家和卖家确认";
  const confirmButtons = (disabled:boolean) => <>
    {canNegotiate && inquiry && !priceEdit && !!item?.price_cents && (item.pricing_mode ?? "fixed") === "fixed" &&
      <button className="primary handover-confirm" disabled={busy || disabled || !termsReady} onClick={() => void act("agree-listed")}>按 MOP {amountText(item.price_cents)} 确认</button>}
    {canNegotiate && state.offer_state === 1 && !mine && !priceEdit && <button className="primary handover-confirm" disabled={busy || disabled || !termsReady} onClick={() => void act("agree")}>
      确认 MOP {amountText(state.price_cents)}</button>}
  </>;
  const cancelControl = confirmCancel ? <div className="deal-price">
      <p>取消后这笔交接会结束。卖家可以选择重新上架。</p>
      <div className="actions"><button className="secondary" disabled={busy} onClick={() => void act("cancel")}>确认取消交接</button>
        <button className="text-button" disabled={busy} onClick={() => setConfirmCancel(false)}>继续交接</button></div>
    </div> : <button className="text-button" disabled={busy} onClick={() => setConfirmCancel(true)}>取消交接</button>;
  return <><section className="pair conversation-pair">
    <section className="pane chat" aria-label="交易对话">
      <header className="bar">
        <h2>交易对话</h2>{!roleInTitle && <span>本单你是{buyer ? "买家" : "卖家"}</span>}
        {state.contact && <button className="small-link" aria-label="举报与联系设置" aria-expanded={showContact}
          onClick={() => setShowContact(!showContact)}>举报与联系</button>}
      </header>
      {state.contact && <div className="contact-panel"><ContactControls expanded={showContact} base={base} oid={offerId} originals={state.messages} value={state.contact} onRefresh={refresh}/></div>}
      <ol className="thread-messages" ref={list} aria-label="对话记录" onScroll={e => {
        const el = e.currentTarget;
        nearBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
      }}>
        {state.messages.map(m => <li key={m.id} className={"bubble"+(m.sender_id === userId ? " mine" : "")}
          aria-label={m.sender_id === state.seller_id ? "卖家消息" : "买家消息"}>
          <span className="sr-only">{m.sender_id === userId ? "我" : m.sender_id === state.seller_id ? "卖家" : "买家"}</span>
          {m.attachment ? <MediaPreview mediaRef={m.attachment.ref} kind={m.attachment.kind} alt="聊天附件"/> : <p>{m.text}</p>}
          {!!m.sent_at && <span className="sr-only"><MessageTime seconds={m.sent_at}/></span>}
        </li>)}
      </ol>
      {campus && <MediaConversation key={offerId} offerId={offerId} images={item?.images||[]} buyer={state.buyer_id===userId} canSend={canSend && contactOpen}/>}
      {!state.messages.length && canSend && <p className="muted">可以问问物品细节，或约个见面的时间和地点。</p>}
      <p className="meta" role="status">{canNegotiate && (state.buyer_agreed || state.seller_agreed) ? (mine ? "你已确认，等待对方确认。" : "对方已确认，请核对商品和金额。") : status}</p>
      {canSend && <form className="composer" onSubmit={e => { e.preventDefault(); void act("send"); }}>
        {campus && <label className="attachment-trigger" title="添加聊天附件">
          <Paperclip size={27} /><input aria-label="添加聊天附件" type="file" accept={mediaTypes}
            disabled={busy || uploading || !contactOpen}
            onChange={e => { void prepareAttachment(e.target.files?.[0]); e.target.value = ""; }} />
        </label>}
        <label className="field">消息<input aria-label="消息" placeholder="写条消息…" value={draft} disabled={busy || !contactOpen}
          onChange={e => { setDraft(e.target.value); nonce.current = crypto.randomUUID(); }} /></label>
        <button className="secondary" disabled={busy || !contactOpen || !draft.trim() || bytes(draft.trim()) > 255}>发送</button>
      </form>}
      {campus && canSend && (uploading || attachment) && <div className="attachment-compose">
        {uploading && <span role="status">正在上传附件</span>}
        {attachment && <><MediaPreview mediaRef={attachment.ref} kind={attachment.kind} alt="待发附件"/>
          <button type="button" disabled={busy||uploading} onClick={()=>{void discardMedia(attachment.ref);setAttachment(null);}}>移除附件</button>
          <button type="button" disabled={busy||uploading||!contactOpen} onClick={()=>void act("attachment")}>发送附件</button></>}
      </div>}
      {bytes(draft.trim()) > 255 && <p className="error">消息太长了，可以分两条发送。</p>}
      {(error || loadError) && <p className="error" role="alert">{error || loadError}</p>}
    </section>
    <section className="blue-sheet" aria-label="交接单">
      <header className="sheet-title"><h2>交接单</h2><HandoverMark /></header>
      <div className="paper">
        {item && <div className="quote-item">
          <button className="photo-button" disabled={!item.images.length} aria-label={"放大"+item.title+"照片"} onClick={()=>setPhotoOpen(true)}><ProductImage item={item} className="full-photo"/></button>
          <div><h3>{item.title}</h3><p className="meta">商品标价 {priceLabel(item)}</p></div>
        </div>}
        <div className="quote-block">
          {itemUpdates.length>0 && canNegotiate && !mine && <p className="meeting-warning" role="status">卖家更新了{itemUpdates.join("、")}。请核对后再确认。</p>}
          <p className="meta">{state.trade_id ? "成交金额" : "当前报价"}</p>
          {state.price_cents ? <div className="readout">MOP {amountText(state.price_cents)}</div> : <strong className="no-quote">尚未报价</strong>}

        </div>
        {canNegotiate && !inquiry && <dl className="role-states">
          {[{label: buyer?"买家":"卖家", agreed: mine, self:true}, {label: buyer?"卖家":"买家", agreed: buyer?state.seller_agreed:state.buyer_agreed, self:false}].map(({label, agreed, self}) =>
            <div key={label} className={agreed ? "state yes" : "state"}>
              <dt>{agreed ? <Check size={16} /> : <Clock3 size={16} />}{label}{self && "（我）"}</dt>
              <dd>{agreed ? "已确认" : "待确认"}</dd>
            </div>)}
        </dl>}
        <div className="sheet-condition">{item && <dl className="details">{item.city && <><dt>交接地区</dt><dd>{cityLabel(item.city)}</dd></>}<dt>商品情况</dt><dd>{readDisclosure(item.description).description||"未另行说明"}</dd></dl>}
        {state.agreement && <details className="terms-disclosure" open={editingTerms||undefined}><summary>成交约定</summary><AgreementEditor base={base} value={state.agreement} editable={canNegotiate}
          editing={editingTerms} onEditing={setEditingTerms} onRefresh={refresh}/></details>}</div>
        {canNegotiate && (!moveItemId || (currentMove && !currentMove.move.expired)) && priceEdit && <form className="deal-price" onSubmit={e => { e.preventDefault(); void act("price"); }}>
          <label className="field">报价（MOP）
            <input autoFocus inputMode="decimal" placeholder="0.00" value={priceEdit.value}
              onChange={e => setPriceEdit({ ...priceEdit, value: e.target.value })} />
          </label>
          <p className="muted">{priceChanged ? "另一方已更新报价，请先核对当前价格。" : !moveItemId && campus ? "出价即表示你同意该金额。双方确认后，商品将被预留。" : "双方都同意这个价格后，商品才会预留。"}</p>
          <div className="actions">{priceChanged
            ? <button type="button" className="secondary" onClick={editPrice}>按最新报价编辑</button>
            : <button className="secondary" disabled={busy || !priceEdit.value.trim() || (!moveItemId && campus && !termsReady)}>{!moveItemId && campus ? "确认出价"+(priceEdit.value.trim()?" MOP "+priceEdit.value.trim():""):"提交报价"}</button>}
            <button type="button" className="text-button" onClick={() => setPriceEdit(null)}>收起</button>
          </div></form>}
        {canNegotiate && !!moveItemId ? (
          currentMove ?
          <PickupEditor key={currentMove.move.batch_id + "-" + state.version} move={currentMove.move} pickup={currentMove.pickup}
            buyer={buyer} busy={busy} onSave={w=>act("pickup",w)} confirm={confirmButtons}/> :
          <p role="status">{loadError || "正在核对本轮取件时段…"}</p>
        ) : (!campus || item) && confirmButtons(false)}
        {canNegotiate && !priceEdit && (!moveItemId || (currentMove && !currentMove.move.expired)) &&
            <button className="small-link" onClick={editPrice}>{inquiry?"提出报价":"修改报价"}</button>}
        {state.trade_state===2 && !!moveItemId && <ChatOrderPickup key={state.trade_id} tradeId={state.trade_id}/>}
        {state.trade_state === 2 && (campus ?
          <MeetingPanel key={state.trade_id} tradeId={state.trade_id} userId={userId} buyer={buyer}>{cancelControl}</MeetingPanel> : cancelControl)}

        {state.trade_state === 2 && !confirmCancel && (buyer
          ? <div><button className="secondary" disabled={busy}
              onClick={() => void act("complete")}>已收到物品，确认完成</button></div>
          : <p className="muted">当面交接后，由买家确认交易完成。</p>)}
        {photoOpen && item && <Suspense fallback={<p role="status">正在打开照片…</p>}><PhotoViewer title={item.title} images={item.images} index={0} onClose={()=>setPhotoOpen(false)}/></Suspense>}
      </div>
    </section>
  </section></>;
}
