import { CampusHeading } from "./CampusHeading";
import { submitCaseWrite } from "./incidentWrite";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, money, post } from "./api";
import type { Item } from "./api";
import { IncidentDetail } from "./IncidentPanel";
import { caseLabels } from "./afterSale";
import type { CaseRecord } from "./afterSale";

type CaseRef =
  | { kind?: "after-sale"; trade_id: number }
  | { kind: "safety"; trade_id: number; report_id: number; case_id?: number; case_version?: number }
  | { kind: "incident"; trade_id: number; case_id:number };
function casePath(row: CaseRef) {
  if (row.kind==="incident") return "/incidents/"+row.case_id;
  return row.kind === "safety"
    ? "/support/safety-reports/" + row.report_id
    : "/support/cases/" + row.trade_id;
}

type QueueCase = CaseRef & {
  trade_id: number;
  version: number;
  assigned_to: number | null;
};
type Detail = {
  kind?: "after-sale";
  trade_id: number;
  events: { version: number; state: CaseRecord["state"]; note: string }[];
  item: Item;
  price_cents: number;
  decision: string | null;
};

type SafetyDetail = {
  kind: "safety";
  report_id: number;
  trade_id: number;
  version: number;
  reason: string;
  meeting: {
    area: "macau_campus" | "macau_offcampus" | "zhuhai" | null;
    place: string;
    time: string;
    buyer_confirmed: boolean;
    seller_confirmed: boolean;
  };
  decision: string | null;
};

function SafetyEvidence({ detail }: { detail: SafetyDetail }) {
  const meeting = detail.meeting;
  const areaLabels = {
    macau_campus: "澳门校内",
    macau_offcampus: "澳门校外",
    zhuhai: "珠海",
  };
  return (
    <>
      <p>
        <strong>举报原因</strong> · {detail.reason}
      </p>
      {meeting.area ? (
        <div>
          <strong>提交时的见面约定 · 第 {detail.version} 版</strong>
          <p>
            {areaLabels[meeting.area]} · {meeting.place}
          </p>
          <p>{meeting.time.replace("T", " ")}（珠澳当地时间）</p>
          <p>
            买家{meeting.buyer_confirmed ? "已确认" : "未确认"}，卖家
            {meeting.seller_confirmed ? "已确认" : "未确认"}
          </p>
        </div>
      ) : (
        <p>提交时尚未约定时间和地点。</p>
      )}
    </>
  );
}

export function SupportCases({ userId }: { userId: number }) {
  const [queue, setQueue] = useState<QueueCase[]>([]);
  const [handled,setHandled]=useState<{id:string;label:string;note:string}[]>([]);
  const [incident,setIncident]=useState<number|null>(null);
  const [detail, setDetail] = useState<Detail | SafetyDetail | null>(null);
  const [version, setVersion] = useState(0);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState("");
  const active = useRef(true);
  const lock = useRef(false);
  const decision = useRef<{ body: string; id: string } | null>(null);
  const path = "/support/cases";
  const reload = useCallback(async () => {
    const [{cases},history]=await Promise.all([api<{cases:QueueCase[]}>(path),api<{cases:{id:string;label:string;note:string}[]}>("/support/history")]);
    if (active.current) {
      setQueue(cases);setHandled(history.cases);
      setLoaded(true);
    }
    return cases;
  }, []);
  useEffect(() => {
    active.current = true;
    void reload().catch((e) => {
      if (active.current) setError(e.message);
    });
    return () => {
      active.current = false;
    };
  }, [reload]);
  useEffect(()=>{
    const timer=setInterval(()=>void reload().catch(e=>setError(e.message)),15000);
    return ()=>clearInterval(timer);
  },[reload]);
  async function run(fn: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      if (active.current) {
        setError(e instanceof Error ? e.message : "案件操作未完成");
        try {
          await reload();
        } catch {
          /* Keep the action error available. */
        }
      }
    } finally {
      lock.current = false;
      if (active.current) setBusy(false);
    }
  }
  async function openCase(row: QueueCase) {
    if(row.assigned_to===null) {
      try {
        if(row.kind==="incident") await submitCaseWrite(sessionStorage,userId,casePath(row)+"/actions",{action:"claim",version:row.version});
        else await post(casePath(row)+"/claim");
      } catch(e) {
        if(e instanceof ApiError && [404,409].includes(e.status))
          throw new Error("案件状态可能已变化。请刷新待处理列表，确认是否已有人认领。");
        throw e;
      }
    }
    if(row.kind==="incident") {
      await reload();setDetail(null);setIncident(row.case_id);return;
    }
    setIncident(null);
    const updated = await reload();
    const mine = updated.find(
      (x) => casePath(x) === casePath(row) && x.assigned_to === userId,
    );
    if (!mine) throw new Error("该案件已不在你的处理队列，请刷新。");
    const view = await api<Detail | SafetyDetail>(casePath(row));
    if (active.current) {
      setDetail(view);
      setVersion(mine.version);
      setNote("");
      decision.current = null;
    }
  }
  async function submit() {
    if (!detail || !note.trim()) return;
    const body = JSON.stringify({ version, note: note.trim() });
    if (decision.current?.body !== body)
      decision.current = { body, id: crypto.randomUUID() };
    await api(casePath(detail) + "/decision", {
      method: "POST",
      headers: { "X-Operation-Id": decision.current.id },
      body,
    });
    if (active.current) {
      setDetail(null);
      setNote("");
      decision.current = null;
    }
    await reload();
  }
  return (
    <section className="support-queue"><CampusHeading><h1>案件受理</h1><p className="meta">工作人员视图</p></CampusHeading><div className="group-stack"><section className="pane grouped-list"><header><h2>待受理</h2><span className="group-total">{queue.length}</span></header>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {!loaded && !error && <p role="status">正在读取案件…</p>}
      {loaded && !queue.length && <p>暂无待处理的介入申请。</p>}
      {queue.map((row) => (
        <article className="transaction" key={casePath(row)}>
          <div>
            <h3>
              {row.trade_id ? "订单 #"+row.trade_id+" · " : ""}
              {row.kind === "safety"
                ? "交接安全举报 #" + row.report_id
                : row.kind==="incident" ? "争议案件 #"+row.case_id : "售后介入"}
            </h3>
            <p>
              {row.assigned_to === null
                ? "待认领"
                : row.assigned_to === userId
                  ? "由你处理"
                  : "其他维护者处理中"}
            </p>
          </div>
          {(row.assigned_to === null || row.assigned_to === userId) && (
            <button
              className="secondary"
              disabled={busy}
              onClick={() => void run(() => openCase(row))}
            >
              {row.assigned_to === null ? "接手并查看" : "查看案件"}
            </button>
          )}
          {row.kind === "safety" && row.case_id && row.case_version != null && (
            <button className="text-button" disabled={busy} onClick={() => void run(() =>
              openCase({kind:"incident",trade_id:row.trade_id,case_id:row.case_id!,version:row.case_version!,assigned_to:row.assigned_to})
            )}>打开案件 #{row.case_id}</button>
          )}
        </article>
      ))}
      </section><section className="pane grouped-list"><header><h2>已处理</h2><span className="group-total">{handled.length}</span></header>
        {handled.map(row=><article className="row" key={row.id}><h3>{row.label}</h3><p>{row.note}</p></article>)}
        {loaded && !handled.length && <p className="meta">当前没有已处理举报。</p>}</section></div>
      {incident && <IncidentDetail key={incident} id={incident} staff userId={userId} onChange={()=>void reload().catch(e=>setError(e.message))}/>}
      {detail && (
        <section className="order-terms">
          <div className="section-heading">
            <h2>订单 #{detail.trade_id} 的介入记录</h2>
            <button
              className="text-button"
              disabled={busy}
              onClick={() => setDetail(null)}
            >
              收起
            </button>
          </div>
          {detail.kind === "safety" ? (
            <SafetyEvidence detail={detail} />
          ) : (
            <>
              <strong>
                {detail.item.title} · 成交价 MOP {money(detail.price_cents)}
              </strong>
              <p>{detail.item.description || "卖家未说明使用情况"}</p>
              <ol>
                {detail.events.map((event) => (
                  <li key={event.version}>
                    {caseLabels[event.state]} · {event.note || "已确认"}
                  </li>
                ))}
              </ol>
            </>
          )}
          {detail.decision ? (
            <p>已提交处理意见 · {detail.decision}</p>
          ) : (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void run(submit);
              }}
            >
              <label className="field">
                处理意见
                <textarea
                  value={note}
                  required
                  onChange={(e) => setNote(e.target.value)}
                  disabled={busy}
                />
              </label>
              <button
                className="primary"
                disabled={
                  busy || !note.trim() || Array.from(note.trim()).length > 1000
                }
              >
                提交处理意见
              </button>
              {Array.from(note.trim()).length > 1000 && (
                <p className="error">处理意见最多 1000 个字符</p>
              )}
            </form>
          )}
        </section>
      )}
    </section>
  );
}
