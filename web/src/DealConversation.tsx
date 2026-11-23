import { useCallback, useEffect, useRef, useState } from "react";
import { api, bytes, cents, money, post } from "./api";

type Message = { id: number; sender_id: number; text: string };
type Conversation = {
  seller_id: number; buyer_id: number; trade_id: number; price_cents: number;
  seller_agreed: boolean; buyer_agreed: boolean; offer_state: number; item_state: number;
  version: number; trade_state: number; more: boolean; messages: Message[];
};

export function DealConversation({ offerId, userId, onChange, onTradeClosed }: {
  offerId: number; userId: number; onChange: () => Promise<void>; onTradeClosed: (tradeId: number, state: number) => void;
}) {
  const [state, setState] = useState<Conversation | null>(null);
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
  const refresh = useCallback(async () => {
    const version = ++sequence.current;
    let messages = previous.current;
    try {
      let page: Conversation;
      do {
        const after = messages.length ? messages[messages.length - 1].id : 0;
        page = await api<Conversation>(base + "/conversation?after=" + after);
        if (!active.current || version !== sequence.current) return;
        if (page.trade_state === 3 || page.trade_state === 4) {
          onTradeClosed(page.trade_id, page.trade_state);
          return;
        }
        messages = messages.concat(page.messages);
      } while (page.more);
      previous.current = messages;
      setState({ ...page, messages });
      setLoadError("");
    } catch (e) {
      if (active.current && version === sequence.current)
        setLoadError(e instanceof Error ? e.message : "对话暂时无法加载");
    }
  }, [base, onTradeClosed]);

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

  async function act(action: "send" | "price" | "agree" | "complete" | "cancel") {
    if (working.current || !state) return;
    working.current = true;
    setBusy(true);
    setError("");
    try {
      if (action === "send") {
        await api(base + "/messages", { method: "POST", headers: { "X-Operation-Id": nonce.current },
          body: JSON.stringify({ text: draft.trim() }) });
        if (!active.current) return;
        nonce.current = crypto.randomUUID();
        setDraft("");
        nearBottom.current = true;
      } else if (action === "price") {
        if (!priceEdit) return;
        await post(base + "/price", { price_cents: cents(priceEdit.value), version: priceEdit.version });
        setPriceEdit(null);
      } else if (action === "agree") {
        await post(base + "/agree", { version: state.version });
      } else {
        const cancel = action === "cancel";
        await post("/trades/" + state.trade_id + (cancel ? "/cancel" : "/complete"));
        if (active.current) onTradeClosed(state.trade_id, cancel ? 4 : 3);
        return;
      }
      if (action !== "send") await onChange();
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

  if (!state) return <p role="status">{loadError || "正在打开对话…"}</p>;
  const buyer = state.buyer_id === userId;
  const both = state.seller_agreed && state.buyer_agreed;
  const mine = buyer ? state.buyer_agreed : state.seller_agreed;
  const inquiry = state.offer_state === 5;
  const closed = state.offer_state === 3 || state.offer_state === 4;
  const negotiating = inquiry || state.offer_state === 1;
  const priceChanged = priceEdit && priceEdit.version !== state.version;
  function editPrice() {
    if (state) setPriceEdit({ value: state.price_cents ? money(state.price_cents) : "", version: state.version });
  }
  const status = state.offer_state === 3 ? "报价已拒绝" :
    state.offer_state === 4 ? "商品已与其他同学成交" : inquiry ? "咨询中，还没有报价" : both ? "双方已成交，待交接" :
    state.buyer_agreed ? "买家已同意，等待卖家确认" :
    state.seller_agreed ? "卖家已同意，等待买家确认" : "沟通中";
  return <section className="deal-chat">
    <div className="deal-summary"><strong>{state.price_cents ? "MOP " + money(state.price_cents) : "商品咨询"}</strong>
      <span>本单你是{buyer ? "买家" : "卖家"}</span></div>
    <p className="deal-status" role="status">{status}</p>
    <ol className="deal-messages" ref={list} aria-label="对话记录" onScroll={e => {
      const el = e.currentTarget;
      nearBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
    }}>
      {state.messages.map(m => <li key={m.id} className={m.sender_id === userId ? "own" : ""}
        aria-label={m.sender_id === state.seller_id ? "卖家消息" : "买家消息"}>
        <p>{m.text}</p>
      </li>)}
    </ol>
    {!state.messages.length && !closed && <p className="muted">可以问问物品细节，或约个见面的时间和地点。</p>}
    {!closed && <form className="deal-compose" onSubmit={e => { e.preventDefault(); void act("send"); }}>
      <input aria-label="消息" placeholder="写条消息…" value={draft} disabled={busy}
        onChange={e => { setDraft(e.target.value); nonce.current = crypto.randomUUID(); }} />
      <button className="secondary" disabled={busy || !draft.trim() || bytes(draft.trim()) > 255}>发送</button>
    </form>}
    {bytes(draft.trim()) > 255 && <p className="error">消息最多 255 个 UTF-8 字节，可以分两条发送。</p>}
    {(error || loadError) && <p className="error" role="alert">{error || loadError}</p>}
    {negotiating && (priceEdit ? <form className="deal-price" onSubmit={e => { e.preventDefault(); void act("price"); }}>
      <label className="field">报价（MOP）
        <input autoFocus inputMode="decimal" placeholder="0.00" value={priceEdit.value}
          onChange={e => setPriceEdit({ ...priceEdit, value: e.target.value })} />
      </label>
      <p className="muted">{priceChanged ? "另一方已更新报价，请先核对当前价格。" : "双方都同意这个价格后，商品才会预留。"}</p>
      <div className="actions">{priceChanged
        ? <button type="button" className="secondary" onClick={editPrice}>按最新报价编辑</button>
        : <button className="secondary" disabled={busy || !priceEdit.value.trim()}>提交报价</button>}
        <button type="button" className="text-button" onClick={() => setPriceEdit(null)}>收起</button>
      </div></form> :
      <button className="text-button" onClick={editPrice}>{inquiry ? "提出报价" : "修改报价"}</button>)}
    {state.offer_state === 1 && !priceEdit && <button className="primary" disabled={busy || mine} onClick={() => void act("agree")}>
      {mine ? "已同意成交" : "成交"}</button>}
    {state.trade_state === 2 && !confirmCancel && (buyer
      ? <div><p className="muted">当面收货后再点完成。</p><button className="primary" disabled={busy}
          onClick={() => void act("complete")}>交易完成</button></div>
      : <p className="muted">当面交接后，由买家确认交易完成。</p>)}
    {state.trade_state === 2 && (confirmCancel ? <div className="deal-price">
      <p>取消后这笔交接会结束。卖家可以选择重新上架。</p>
      <div className="actions"><button className="secondary" disabled={busy} onClick={() => void act("cancel")}>确认取消交接</button>
        <button className="text-button" disabled={busy} onClick={() => setConfirmCancel(false)}>继续交接</button></div>
    </div> : <button className="text-button" disabled={busy} onClick={() => setConfirmCancel(true)}>取消交接</button>)}
  </section>;
}
