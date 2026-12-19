import { AgreementText, type Agreement } from "./ConversationTerms";
import { useCallback, useEffect, useRef, useState } from "react";
import {MediaPreview,playUrl} from "./MediaPreview";
import { api, ApiError, bytes, money, post } from "./api";
import type { Item, Trade } from "./api";
import { cityLabel } from "./marketViews";
import { allowedCaseActions, caseLabels } from "./afterSale";
import type { CaseRecord, CaseAction } from "./afterSale";
import { MeetingPanel } from "./MeetingPanel";
import { IncidentPanel } from "./IncidentPanel";
import { DealConversation } from "./DealConversation";

import { amountText } from "./pricing";
import { readDisclosure } from "./disclosure";
import { FrozenPickup } from "./MovePickup";
import type { OrderPickup } from "./MovePickup";
import { MediaVerification, type FrozenCheck } from "./MediaVerification";
import { Publish } from "./Publish";

type ResaleReceipt = { eligible?: false; item_id: number; item: (Item & {manually_unlisted?: boolean}) | null };
type Terms = { media_checks?:(FrozenCheck & {ref:string})[]; agreement?:Agreement; pickup?: OrderPickup | null; item: Item; conversation_id: number; price_cents: number };
type Intent = { id: string; body: string };
const actions: Record<CaseAction, string> = {
  open: "反馈问题",
  return: "申请退货",
  propose: "提出处理方案",
  agree: "同意当前方案",
  resolve: "确认已解决",
  escalate: "申请介入",
};
function AfterSale({ trade, userId }: { trade: Trade; userId: number }) {
  const [record, setRecord] = useState<CaseRecord | null>(null);
  const [intentAction,setIntentAction]=useState<CaseAction|null>(null);
  const [drafts, setDrafts] = useState<Partial<Record<CaseAction,{text:string;version:number}>>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const key = "mcm.case." + userId + "." + trade.trade_id;
  const path = "/trades/" + trade.trade_id + "/after-sale";
  const [pending, setPending] = useState<Intent | null>(() => {
    try {
      return JSON.parse(sessionStorage.getItem(key) || "null");
    } catch {
      return null;
    }
  });
  const mounted = useRef(true);
  const working = useRef(false);
  const load = useCallback(async () => {
    try {
      const value = await api<CaseRecord>(path);
      if (mounted.current)
        setRecord((old) =>
          !old || value.version >= old.version ? value : old,
        );
    } catch (e) {
      if (mounted.current)
        setError(e instanceof Error ? e.message : "无法读取售后记录");
    }
  }, [path]);
  useEffect(() => {
    mounted.current = true;
    void load();
    const timer = setInterval(() => void load(), 8000);
    return () => {
      mounted.current = false;
      clearInterval(timer);
    };
  }, [load]);
  const buyer = trade.buyer_id === userId;
  const allowed = record ? allowedCaseActions(record, userId, buyer) : [];
  const action=intentAction && allowed.includes(intentAction) ? intentAction : allowed[0];
  const draft=action ? drafts[action] : undefined;
  const note=draft?.text ?? "";
  async function act(action?: CaseAction) {
    if (working.current || !record) return;
    working.current = true;
    setBusy(true);
    setError("");
    try {
      let intent = pending;
      if (!intent && action) {
        const body = JSON.stringify({
          action,
          version: record.version,
          note: ["agree", "resolve"].includes(action) ? "" : note.trim(),
        });
        intent = { id: crypto.randomUUID(), body };
        sessionStorage.setItem(key, JSON.stringify(intent));
        setPending(intent);
      }
      if (!intent) return;
      const result = await api<CaseRecord>(path, {
        method: "POST",
        headers: { "X-Operation-Id": intent.id },
        body: intent.body,
      });
      sessionStorage.removeItem(key);
      if (mounted.current) {
        setRecord((old) =>
          !old || result.version >= old.version ? result : old,
        );
        setPending(null);
        setDrafts({});setIntentAction(null);
      }
    } catch (e) {
      if (
        e instanceof ApiError &&
        !e.uncertain &&
        [400, 403, 404, 409, 422].includes(e.status)
      ) {
        sessionStorage.removeItem(key);
        if (mounted.current) setPending(null);
      }
      if (mounted.current)
        setError(e instanceof Error ? e.message : "操作未确认");
    } finally {
      if (mounted.current) {
        await load();
        setBusy(false);
      }
      working.current = false;
    }
  }
  const needsText=!!action && !["agree","resolve"].includes(action);
  const stale = !!draft && record?.version !== draft.version;
  return (
    <section className="case-panel">
      <h3>订单售后</h3>
      {record && <p role="status">{caseLabels[record.state]}</p>}
      {record?.return_deadline && <p>约定退货截止 · {new Date(record.return_deadline*1000).toLocaleString("zh-CN",{timeZone:"Asia/Macau"})}（澳门时间）</p>}
      {record?.return_route && <p role="status">退回申请 #{record.return_request_id} · {record.return_route==="arrange_return"?"按成交承诺，待安排退回":"普通售后协商"}</p>}
      {record?.note && <p className="description">{record.note}</p>}
      {record?.state === "review" && record.decision && (
        <p>维护者处理意见 · {record.decision}</p>
      )}
      {record?.state === "agreed" && (
        <p>
          卖家{record.confirmations & 1 ? "已" : "未"}确认履行 · 买家
          {record.confirmations & 2 ? "已" : "未"}确认履行
        </p>
      )}
      {pending ? (
        <div className="error-banner">
          有一项售后操作待核对。
          <button type="button" disabled={busy} onClick={() => void act()}>
            重试上次操作
          </button>
        </div>
      ) : (
        allowed.length > 0 && (
          <>
            {allowed.length>1 && <label className="field">
              你想怎么处理？
              <select aria-label="售后操作" value={action} disabled={busy} onChange={e=>setIntentAction(e.target.value as CaseAction)}>
                {allowed.map(key=><option key={key} value={key}>{key==="resolve" && record?.state==="agreed"?"我已按约定处理完毕":actions[key]}</option>)}
              </select>
            </label>}
            {needsText && <label className="field">
              {action==="open"?"物品有什么问题？":action==="propose"?"你希望怎么处理？":action==="return"?"为什么要退货？":"哪里没谈拢？"}
              <textarea
                value={note}
                disabled={busy}
                placeholder={action==="propose"?"写下双方可以做到的处理办法":"请简要说明具体情况"}
                onChange={(e) => {
                  setDrafts({...drafts,[action]:{text:e.target.value,version:draft?.version??record!.version}});
                }}
              />
              {bytes(note.trim()) > 255 && (
                <span className="error">内容太长，请精简后再提交</span>
              )}
            </label>}
            {stale && (
              <button
                type="button"
                onClick={() => setDrafts({...drafts,[action]:{text:note,version:record!.version}})}
              >
                核对更新后的记录后继续
              </button>
            )}
            <div className="actions">
              {action && (
                <button
                  key={action}
                  className="secondary"
                  disabled={
                    busy ||
                    stale ||
                    (["open", "propose", "escalate","return"].includes(action) &&
                      (!note.trim() || bytes(note.trim()) > 255))
                  }
                  onClick={() => void act(action)}
                >
                  {action === "resolve" && record?.state === "agreed"
                    ? "我已按约定处理完毕"
                    : actions[action]}
                </button>
              )}
            </div>
          </>
        )
      )}
      {error && (
        <p className="error" role="alert">
          {error}{" "}
          <button
            className="text-button"
            onClick={() => {
              setError("");
              void load();
            }}
          >
            刷新售后记录
          </button>
        </p>
      )}
    </section>
  );
}
export type OrderView = "order" | "chat" | "after" | "report" | "resale";
export function OrderDetails({
  view, onView,
  trade,
  userId,
  onChange,
  onTradeClosed,
  onResaleItem,
  onExpired,
}: {
  view:OrderView; onView:(view:OrderView)=>void;
  trade: Trade;
  userId: number;
  onChange: () => Promise<void>;
  onTradeClosed: (id: number, state: number) => void;
  onResaleItem: (item: Item) => void;
  onExpired: () => void;
}) {
  const [terms, setTerms] = useState<Terms | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    api<Terms>("/trades/" + trade.trade_id + "/terms")
      .then((value) => {
        if (active) {
          setTerms(value);
          setError("");
        }
      })
      .catch((e) => {
        if (active)
          setError(e instanceof Error ? e.message : "无法读取成交记录");
      });
    return () => {
      active = false;
    };
  }, [trade.trade_id, attempt]);
  const resalePath = "/trades/" + trade.trade_id + "/resale";
  const canCheckResale = trade.state === 3 && userId === trade.buyer_id;
  const [resale, setResale] = useState<ResaleReceipt | null>(null);
  const [resaleBusy, setResaleBusy] = useState(false);
  const [resaleError, setResaleError] = useState("");
  const [confirmReturn, setConfirmReturn] = useState(false);
  useEffect(() => {
    if (!canCheckResale || view !== "order") return;
    let active = true;
    api<ResaleReceipt>(resalePath).then((data) => { if (active) setResale(data); })
      .catch((e: Error) => { if (active) setResaleError(e.message); });
    return () => { active = false; };
  }, [canCheckResale, resalePath, view]);
  async function updateResale(action: "restore" | "return") {
    setResaleBusy(true);
    setResaleError("");
    try {
      setResale(await post<ResaleReceipt>(resalePath + "/" + action));
      setConfirmReturn(false);
      if (action === "restore") await onChange();
    } catch (error) {
      setResaleError(error instanceof Error ? error.message : "操作未确认");
    } finally {
      setResaleBusy(false);
    }
  }
  if (!terms)
    return (
      <p role="status">
        {error || "正在读取成交记录…"}{" "}
        {error && <button onClick={() => setAttempt(attempt + 1)}>重试</button>}
      </p>
    );
  const condition=readDisclosure(terms.item.description).description || "卖家未说明使用情况";
  const contact=<button className="white-button" onClick={()=>onView("chat")}>联系交易对方</button>;
  const report=<button aria-label="举报订单" className="small-link" onClick={()=>onView("report")}>举报</button>;
  const photos=terms.item.images.map((ref,i)=><div key={ref}><MediaPreview mediaRef={ref} alt={"成交时的照片和视频 "+(i+1)}/>
    {terms.media_checks?.find(r=>r.ref===ref) && <MediaVerification mediaRef={ref} frozen={terms.media_checks.find(r=>r.ref===ref)}/>}
    <a className="small-link" href={playUrl(ref)} target="_blank" rel="noreferrer">查看原文件 {i+1}</a></div>);
  if (view === "resale" && canCheckResale) return <Publish
    durable userId={userId} onExpired={onExpired} onPublished={() => onView("order")}
    onCancel={() => onView("order")} parentLabel="订单与取件"
    resale={{ item: terms.item, specs: terms.agreement?.promised_specs, defects: terms.agreement?.defects,
      submit: async (body) => {
        const receipt = await post<ResaleReceipt>(resalePath, {...body, in_possession: true});
        setResale(receipt);
        onView("order");
        void onChange().catch(() => {});
      } }} />;
  if(view==="chat")return <DealConversation offerId={terms.conversation_id} userId={userId} item={terms.item}
    onChange={onChange} campus completed={trade.state===3} onTradeClosed={onTradeClosed}/>;
  if(view==="report")return <section className="pane"><h2>举报信息</h2><IncidentPanel initialFiling userId={userId} scope={{trade_id:trade.trade_id}} thread={terms.conversation_id}/></section>;
  if(view==="after")return <div className="pair"><section className="pane"><h2>反馈内容</h2>
    <dl className="details"><dt>商品情况</dt><dd>{condition}</dd></dl><div className="actions">{contact}{report}</div>
    <AfterSale trade={trade} userId={userId}/></section><section className="pane"><h2>凭证照片</h2>
    {photos.length?photos:<p className="meta">本单没有商品照片。</p>}</section></div>;
  return <div className="pair"><section className="pane"><h2>成交约定</h2>
    <span className="mint-tag">{trade.state===3?"交易已完成":trade.state===4?"交接已取消":"双方已确认"}</span>
    <div className="name-price content-gap"><strong>{terms.item.title}</strong><span className="amount"><small>MOP</small> {amountText(terms.price_cents)}</span></div>
    <dl className="details"><dt>商品情况</dt><dd>{condition}</dd><dt>所在地</dt><dd>{cityLabel(terms.item.city)}</dd></dl>
    {trade.state!==4 && contact}{terms.agreement && <details><summary>成交约定 · 第 {terms.agreement.version} 版</summary><AgreementText value={terms.agreement}/></details>}
    {canCheckResale && <details open={resale?.item ? true : undefined}><summary>转卖与退回</summary><div className="actions">
      {resale?.item && <>
        <button className="white-button" onClick={() => onResaleItem(resale.item!)}>查看我的转卖</button>
        {resale.item.state === 4 && resale.item.manually_unlisted && <button disabled={resaleBusy}
          onClick={() => void updateResale("restore")}>恢复转卖上架</button>}
      </>}
      {resale?.eligible === false && <p role="status">物品已确认退回。</p>}
      {resale && resale.eligible !== false && !resale.item && <>
        <button className="white-button" onClick={() => onView("resale")}>转卖这件</button>
        {confirmReturn ? <>
          <p>请在实际退回物品后确认。确认后本单无法发起转卖。</p>
          <button disabled={resaleBusy} onClick={() => void updateResale("return")}>确认物品已退回</button>
          <button disabled={resaleBusy} onClick={() => setConfirmReturn(false)}>取消</button>
        </> : <button className="small-link" onClick={() => setConfirmReturn(true)}>物品已退回</button>}
      </>}
      {resaleError && <p role="alert">{resaleError}</p>}
    </div></details>}
    {photos.length>0 && <details><summary>成交时的照片和视频</summary>{photos}</details>}
    </section><section className="pane"><h2>交接安排</h2>{terms.pickup && <FrozenPickup pickup={terms.pickup}/>}
    <MeetingPanel tradeId={trade.trade_id} userId={userId} buyer={userId===trade.buyer_id} closed={trade.state===4?"cancelled":trade.state===3?"completed":undefined}/>
    <div className="actions">{trade.state===3 && <button className="white-button" onClick={()=>onView("after")}>查看交易反馈</button>}{[2,3].includes(trade.state)&&report}</div></section></div>;
}
