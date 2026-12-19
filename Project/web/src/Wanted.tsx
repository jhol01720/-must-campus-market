import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, bytes, money } from "./api";
import type { Item } from "./api";
import { useCardReorder } from "./useCardReorder";
import { WishBook, type WishSeed } from "./WishBook";
import { Publish } from "./Publish";
import { CampusHeading } from "./CampusHeading";
import { WantedTicker } from "./MarketLanding";
import { cityLabel, readCatalog } from "./marketViews";
import { definitivePublishFailure } from "./publication";
import {
  newWantedDraft,
  publicFields,
  wantedPath,
  loadWantedOperation,
  rememberWantedOperation,
  forgetWantedOperation,
  recoverWantedOperation,
  submitWantedOperation,
} from "./wantedData";
import type {
  WantedBody,
  WantedPost,
  WantedResponse,
  WantedArea,
  WantedFilter,
  WantedOperation,
  Receipt,
  WishSource,
} from "./wantedData";

const areaNames = { macau: "澳门", zhuhai: "珠海", both: "两地皆可" };
const statusNames = {
  open: "寻找中",
  found: "已找到",
  withdrawn: "已撤回",
  expired: "已到期",
};
const message = (err: unknown) =>
  err instanceof Error ? err.message : "暂时无法读取求购信息";

function WantedFields({ post }: { post: WantedPost | WantedBody }) {
  return (
    <>
      <h3>{post.title}</h3>
      {post.condition && <p>成色要求 · {post.condition}</p>}
      <div className="wanted-terms">
        {post.area && <span>交接区域 · {areaNames[post.area]}</span>}
        {post.deadline && (
          <span>
            截止日期 · <time dateTime={post.deadline}>{post.deadline}</time>
          </span>
        )}
        {post.budget_cents != null && (
          <span>公开预算 · MOP {money(post.budget_cents)}</span>
        )}
      </div>
    </>
  );
}

export function WantedPreview({
  body,
  onBack,
  onConfirm,
}: {
  body: WantedBody;
  onBack: () => void;
  onConfirm: () => void;
}) {
  return (
    <section className="wanted-panel" aria-label="求购预览">
      <h2>求购预览</h2>
      <WantedFields post={body} />
      <p className="muted">
        确认后，同学可以看到上面的内容并用自己的物品回应。
      </p>
      <div className="actions">
        <button className="primary" onClick={onConfirm}>
          确认发布
        </button>
        <button className="secondary" onClick={onBack}>
          返回修改
        </button>
      </div>
    </section>
  );
}

function WantedComposer({
  wish,
  onConfirm,
  onCancel,
}: {
  wish: WishSource;
  onConfirm: (body: WantedBody) => void;
  onCancel: () => void;
}) {
  const [draft, setDraft] = useState(() => newWantedDraft(wish));
  const [preview, setPreview] = useState<WantedBody | null>(null);
  const [error, setError] = useState("");
  if (preview)
    return (
      <WantedPreview
        body={preview}
        onBack={() => setPreview(null)}
        onConfirm={() => onConfirm(preview)}
      />
    );
  return (
    <form
      className="wanted-panel wanted-form"
      onSubmit={(e) => {
        e.preventDefault();
        try {
          setPreview(publicFields(draft));
          setError("");
        } catch (err) {
          setError(message(err));
        }
      }}
    >
      <button type="button" className="text-button parent-link" onClick={onCancel}>‹ 返回我的心愿</button>
      <h2>发布求购</h2>
      <p className="muted">
        只填愿意公开的内容。原来的到货提醒不变。
      </p>
      <label className="field">
        物品名称
        <input
          required
          value={draft.title}
          onChange={(e) => setDraft({ ...draft, title: e.target.value })}
        />
      </label>
      <label className="field">
        成色要求
        <input
          value={draft.condition}
          onChange={(e) => setDraft({ ...draft, condition: e.target.value })}
        />
      </label>
      <label className="field">
        交接区域
        <select
          value={draft.area}
          onChange={(e) =>
            setDraft({ ...draft, area: e.target.value as WantedArea | "" })
          }
        >
          <option value="">留空</option>
          {Object.entries(areaNames).map(([key, name]) => (
            <option key={key} value={key}>
              {name}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        截止日期
        <input
          type="date"
          value={draft.deadline}
          onChange={(e) => setDraft({ ...draft, deadline: e.target.value })}
        />
      </label>
      <label className="field">
        公开预算（MOP）
        <input
          inputMode="decimal"
          placeholder="选填"
          value={draft.budget}
          onChange={(e) => setDraft({ ...draft, budget: e.target.value })}
        />
      </label>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <div className="actions">
        <button className="primary">预览求购</button>
        <button type="button" className="secondary" onClick={onCancel}>
          取消
        </button>
      </div>
    </form>
  );
}

type FeedFilters = { mine: boolean; area: WantedFilter; pages: number[] };
function WantedList({
  onOpen,
  personal = false,
  onCreate,
  onError,
  filters,
  onFilters,
}: {
  onOpen: (id: number) => void;
  personal?: boolean;
  onCreate?: () => void;
  onError: (err: unknown) => void;
  filters: FeedFilters;
  onFilters: (value: FeedFilters) => void;
}) {
  const { mine, area, pages } = filters;
  const cardsRef=useCardReorder();
  const [reload, setReload] = useState(0);
  const [result, setResult] = useState<{
    posts: WantedPost[];
    next_before: number;
  } | null>(null);
  const [failed, setFailed] = useState(false);
  const before = pages[pages.length - 1];
  useEffect(() => {
    let current = true;
    setResult(null);
    setFailed(false);
    api<{ posts: WantedPost[]; next_before: number }>(
      wantedPath(area, mine, before),
    )
      .then((page) => {
        if (current) setResult(page);
      })
      .catch((err) => {
        if (current) {
          setFailed(true);
          onError(err);
        }
      });
    return () => {
      current = false;
    };
  }, [area, mine, before, reload, onError]);
  return (
    <div className={personal ? "personal-wanted" : "market-layout"}>
      {!personal && <><WantedTicker posts={result?.posts.filter(p=>p.status==="open")??[]} onList={()=>onFilters({...filters,mine:false,pages:[0]})} onPost={onOpen}/><div className="controls"><div className="region" role="group" aria-label="求购范围">
        {[false,true].map(own=><button key={String(own)} aria-pressed={mine===own} onClick={()=>onFilters({...filters,mine:own,pages:[0]})}>{own?"我的求购":"全部"}</button>)}</div>
        {onCreate && <button className="white-button" onClick={onCreate}>＋ 发布求购</button>}</div>
        <div className="bar"><div className="region" role="group" aria-label="交接区域">{(["all","macau","macau_campus","macau_offcampus","zhuhai"] as const).map(a=>
          <button key={a} aria-pressed={a===area} onClick={()=>onFilters({...filters,area:a,pages:[0]})}>{a==="all"?"全部":cityLabel(a)}</button>)}</div></div></>}
      <section className="pane" aria-label="求购列表"><div className="bar"><h2>{mine?"我的求购":"公开求购"}</h2>
        <button className="small-link" onClick={()=>setReload(r=>r+1)}>刷新</button></div>
        {!result && !failed && <p role="status">正在读取求购…</p>}
        {result?.posts.length === 0 && (
          <p className="muted">
            {mine
              ? "还没有符合条件的求购。可从“我的心愿”发布。"
              : "当前区域暂无公开求购。"}
          </p>
        )}
        <div className="wanted-list" ref={cardsRef}>
          {result?.posts.map((post) => (
            <article className="row" data-key={post.id} key={post.id}>
              <div className="name-price"><strong>{post.title}</strong><span className="amount">{post.budget_cents?<><small>MOP</small> {post.budget_cents/100}</>:"预算面议"}</span></div>
              <div className="bar"><span className="meta">{post.city?cityLabel(post.city):post.area?areaNames[post.area]:"地区不限"}{post.own?" · 我发布的":""} · {statusNames[post.status]}</span>
                <button className="small-link" onClick={()=>onOpen(post.id)}>{post.own?"管理求购":"查看求购"}</button></div>
            </article>
          ))}
        </div>
        {(pages.length > 1 || !!result?.next_before) && (
          <div className="catalog-pages" aria-label="求购翻页">
            <button
              className="secondary"
              disabled={pages.length === 1}
              onClick={() =>
                onFilters({ ...filters, pages: pages.slice(0, -1) })
              }
            >
              上一页
            </button>
            <span>第 {pages.length} 页</span>
            <button
              className="secondary"
              disabled={!result?.next_before}
              onClick={() =>
                result &&
                onFilters({ ...filters, pages: [...pages, result.next_before] })
              }
            >
              下一页
            </button>
          </div>
        )}
      </section>
    </div>
  );
}

export function WantedResponseRow({
  response,
  own,
  open,
  onChat,
  onViewItem,
}: {
  response: WantedResponse;
  own: boolean;
  open: boolean;
  onChat: () => void;
  onViewItem: () => void;
}) {
  return (
    <article className="transaction">
      <div>
        <h3>{response.title}</h3>
        <p className="muted">
          {"商品 #" + response.item_id} ·{" "}
          {own ? "卖家 #" + response.seller_id : "我的回应"} ·{" "}
          {response.offer_id ? "已开启对话" : "等待买家选择"}
        </p>
      </div>
      <div className="actions">
        <button className="text-button" onClick={onViewItem}>
          查看商品
        </button>
        {(response.offer_id > 0 || (own && open)) && (
          <button className="secondary" onClick={onChat}>
            继续聊
          </button>
        )}
      </div>
    </article>
  );
}

type Write = (path: string, body: unknown) => Promise<void>;
function Respond({
  postId,
  userId,
  refreshKey,
  write,
  onNew,
  onError,
}: {
  postId: number;
  userId: number;
  refreshKey: number;
  write: Write;
  onNew: () => void;
  onError: (err: unknown) => void;
}) {
  const [items, setItems] = useState<Item[]>([]);
  const [reply,setReply]=useState("");
  const [chosen, setChosen] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let live = true;
    async function loadOwn() {
      setLoading(true);
      setError("");
      const available: Item[] = [];
      let before = 0;
      do {
        const page = await readCatalog(
          { city: "all", scope: "mine", before, query: "", maxPrice: 0 },
          userId,
          true,
        );
        if (!live) return;
        available.push(
          ...page.items.filter((i) => i.state === 1 && i.seller_id === userId),
        );
        before = page.next_before;
      } while (before);
      setItems(available);
      setChosen((previous) =>
        available.some((item) => String(item.item_id) === previous)
          ? previous
          : "",
      );
      setLoading(false);
    }
    void loadOwn().catch((err) => {
      if (!live) return;
      setLoading(false);
      setError(message(err));
      if (err instanceof ApiError && err.status === 401) onError(err);
    });
    return () => {
      live = false;
    };
  }, [userId, refreshKey, retry, onError]);
  return (
    <section className="reply-form"><h2>回应这条求购</h2>
      <label className="field">写给发布同学<textarea rows={3} value={reply} onChange={e=>setReply(e.target.value)} /></label>
      <label className="field">
        随附我的物品（可选）
        <select
          value={chosen}
          disabled={loading || !!error}
          onChange={(e) => setChosen(e.target.value)}
        >
          <option value="">只发文字</option>
          {items.map((i) => (
            <option key={i.item_id} value={i.item_id}>
              {i.title} · #{i.item_id}
            </option>
          ))}
        </select>
      </label>
      {error && (
        <div>
          <p role="alert" className="error">
            在售商品读取失败 · {error}
          </p>
          <button
            className="text-button"
            onClick={() => setRetry((n) => n + 1)}
          >
            重新读取在售商品
          </button>
        </div>
      )}
      <div className="actions">
        <button
          className="primary"
          disabled={(!reply.trim()&&!chosen)||bytes(reply.trim())>255}
          onClick={()=>void (reply.trim()?write("/wanted/"+postId+"/notes",{message:reply.trim(),item_id:Number(chosen)}):
            write("/wanted/"+postId+"/responses",{item_id:Number(chosen)}))}>
          发送回应
        </button>
        <button className="secondary" onClick={onNew}>
          补拍并发布商品
        </button>
      </div>
    </section>
  );
}

function WantedDetails({
  id,
  userId,
  write,
  onNew,
  onOpenChat,
  onViewItem,
  onBack,
  parentLabel,
  onEdit,
  onError,
}: {
  id: number;
  userId: number;
  write: Write;
  onNew: () => void;
  onOpenChat: (offer: number, item: number) => void;
  onViewItem: (item: number) => void;
  onBack: () => void;
  parentLabel: string;
  onEdit?:(id:number,convert?:boolean)=>void;
  onError: (err: unknown) => void;
}) {
  const [post, setPost] = useState<WantedPost | null>(null);
  type Note={id:number;mine:boolean;message:string;item_id:number};
  const [notes,setNotes]=useState<Note[]>([]);
  const [rows, setRows] = useState<WantedResponse[]>([]);
  const [reload, setReload] = useState(0);
  const [readError, setReadError] = useState("");
  useEffect(() => {
    let live = true;
    setReadError("");
    async function read() {
      const fresh = await api<WantedPost>("/wanted/" + id);
      if (!live) return;
      const responses: WantedResponse[] = [];
      let before = 0;
      do {
        const page = await api<{
          responses: WantedResponse[];
          next_before: number;
        }>("/wanted/" + id + "/responses?before=" + before);
        if (!live) return;
        responses.push(...page.responses);
        before = page.next_before;
      } while (before);
      const written:Note[]=[];
      let after=0;
      do {
        const batch=await api<{notes:Note[];next_after:number}>("/wanted/"+id+"/notes?after="+after);
        if(!live)return;
        written.push(...batch.notes);after=batch.next_after;
      }while(after);
      setNotes(written);setPost(fresh);
      setRows(responses);
    }
    void read().catch((err) => {
      if (!live) return;
      if (
        err instanceof ApiError &&
        (err.status === 403 || err.status === 404)
      ) {
        setPost(null);
        setRows([]);
        setReadError("当前无法查看这条求购。你可以返回列表查看其他求购。");
      } else {
        setReadError(message(err));
        if (err instanceof ApiError && err.status === 401) onError(err);
      }
    });
    return () => {
      live = false;
    };
  }, [id, reload, onError]);
  return (
    <section className="wanted-detail" aria-label="求购详情">
      <div className="section-heading">
        <button className="back-btn" onClick={onBack}>
          ‹ 返回{parentLabel}
        </button>
        <button className="text-button" onClick={() => setReload((r) => r + 1)}>
          刷新
        </button>
      </div>
      {readError && (
        <p role="alert" className="error">
          {readError}
        </p>
      )}
      {!post && !readError && <p role="status">正在读取求购…</p>}
      {post && (
        <><CampusHeading><h1>{post.title}</h1></CampusHeading><div className="pair">
          <article className="pane"><h2>求购信息</h2>
            <span className="mint-tag">{post.own?"我的公开求购":"公开求购"}</span> {post.status!=="open" && statusNames[post.status]}
            <dl className="details"><dt>地区</dt><dd>{post.city?cityLabel(post.city):post.area?areaNames[post.area]:"地区不限"}</dd>
              <dt>公开预算</dt><dd>{post.budget_cents?"MOP "+post.budget_cents/100:"未填写"}</dd>
              <dt>具体需求</dt><dd>{post.condition||"尚未填写"}</dd>{post.deadline && <><dt>截止日期</dt><dd>{post.deadline}</dd></>}</dl>
            {post.own && onEdit && <div className="actions"><button className="white-button" onClick={()=>onEdit(id)}>编辑求购</button>
              <button className="white-button" onClick={()=>onEdit(id,true)}>转为私人心愿</button></div>}
            {post.own && post.status === "open" && (
              <div className="actions">
                <button
                  className="secondary"
                  onClick={() =>
                    void write("/wanted/" + id + "/close", { status: "found" })
                  }
                >
                  标记已找到
                </button>
                <button
                  className="text-button"
                  onClick={() =>
                    void write("/wanted/" + id + "/close", {
                      status: "withdrawn",
                    })
                  }
                >
                  撤回求购
                </button>
              </div>
            )}
          </article>
          <section className="pane" aria-label="求购回应">
          {!post.own && post.status === "open" && (
            <Respond
              postId={id}
              userId={userId}
              refreshKey={reload}
              write={write}
              onNew={onNew}
              onError={onError}
            />
          )}
          {(post.own || notes.length+rows.length>0) && <h2>{post.own ? "收到的回应" : "我的回应"}</h2>}
            {notes.map(n=><article className="row" key={n.id}><h3>{n.mine?"我的回应":"同学的回应"}</h3><p>{n.message}</p>{n.item_id>0 && <button className="small-link" onClick={()=>onViewItem(n.item_id)}>查看随附物品</button>}</article>)}
            {rows.length ? (
              <div className="panel">
                {rows.map((r) => (
                  <WantedResponseRow
                    key={r.id}
                    response={r}
                    own={post.own}
                    open={post.status === "open"}
                    onViewItem={() => onViewItem(r.item_id)}
                    onChat={() =>
                      // An existing product order gets a durable response link when its buyer selects it.
                      post.own
                        ? void write(
                            "/wanted/" + id + "/responses/" + r.id + "/chat",
                            {},
                          )
                        : onOpenChat(r.offer_id, r.item_id)
                    }
                  />
                ))}
              </div>
            ) : post.own && !notes.length && (
              <p className="muted">
                {post.own ? "还没有同学回应。" : "你还没有回应这条求购。"}
              </p>
            )}
          </section></div>
        </>
      )}
    </section>
  );
}

export function Wanted({
  initialId = 0,
  fromWishes=false,
  fromHome=false,
  onHome,
  parentLink,
  privateWishes,
  onBackToWishes,
  navigation,
  userId,
  wish,
  onExpired,
  onOpenChat,
  onViewItem,
}: {
  navigation: React.ReactNode;
  parentLink?: React.ReactNode;
  initialId?: number;
  fromWishes?:boolean;
  fromHome?:boolean;
  onHome:()=>void;
  privateWishes?: React.ReactNode;
  onBackToWishes: () => void;
  userId: number;
  wish: WishSource | null;
  onExpired: () => void;
  onOpenChat: (offer: number, item: number) => void;
  onViewItem: (item: number) => void;
}) {
  const [composing, setComposing] = useState(!!wish);
  const [id, setId] = useState(initialId);
  const [editor,setEditor]=useState<WishSeed|null>(null);
  const onCreate=()=>setEditor({title:"",public:true,parent:"同学在找"});
  const [wishFilter, setWishFilter] = useState("全部心愿");
  const [filters, setFilters] = useState<FeedFilters>({
    area: "all",
    mine: privateWishes != null,
    pages: [0],
  });
  const [newItem, setNewItem] = useState(false);
  const [revision, setRevision] = useState(0);
  const [pending, setPending] = useState<WantedOperation | null>(() => {
    try {
      return loadWantedOperation(localStorage, userId);
    } catch {
      return null;
    }
  });
  const [missing, setMissing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const active = useRef(true);
  const working = useRef(false);
  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
    };
  }, []);
  const onError = useCallback(
    (err: unknown) => {
      if (!active.current) return;
      setError(message(err));
      if (err instanceof ApiError && err.status === 401) onExpired();
    },
    [onExpired],
  );

  function finish(op: WantedOperation, receipt: Receipt) {
    forgetWantedOperation(localStorage, userId, op.id);
    if (!active.current) return;
    setPending(loadWantedOperation(localStorage, userId));
    setMissing(false);
    setComposing(false);
    setNewItem(false);
    setId(receipt.post_id);
    if (op.path === "/wanted" || op.path === "/wish-cards")
      setFilters({ area: "all", mine: true, pages: [0] });
    setRevision((r) => r + 1);
    setNotice(
      (op.path === "/wanted" || op.path === "/wish-cards")
        ? "求购已发布"
        : op.path.endsWith("/close")
          ? "求购已结帖"
          : op.path.endsWith("/chat")
            ? ""
            : "回应已提交",
    );
    if (op.path.endsWith("/chat") && receipt.offer_id)
      onOpenChat(receipt.offer_id, receipt.item_id);
  }

  async function run(op: WantedOperation, query: boolean) {
    if (working.current) return;
    working.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    setMissing(false);
    try {
      const receipt = query
        ? await recoverWantedOperation(op)
        : await submitWantedOperation(op);
      if (receipt) finish(op, receipt);
      else if (active.current) setMissing(true);
    } catch (err) {
      if (!query && definitivePublishFailure(err)) {
        forgetWantedOperation(localStorage, userId, op.id);
        if (active.current) {
          setPending(loadWantedOperation(localStorage, userId));
          const target = op.path.split("/")[2];
          if (
            target &&
            err instanceof ApiError &&
            [403, 404, 409].includes(err.status)
          ) {
            setId(Number(target));
            setNewItem(false);
            setComposing(false);
            setRevision((r) => r + 1);
          }
        }
      }
      onError(err);
    } finally {
      working.current = false;
      if (active.current) setBusy(false);
    }
  }

  async function write(path: string, body: unknown) {
    if (working.current || pending) return;
    try {
      const op = rememberWantedOperation(localStorage, userId, path, body);
      setPending(op);
      await run(op, false);
    } catch (err) {
      onError(err);
      try {
        setPending(loadWantedOperation(localStorage, userId));
      } catch {
        /* onError reports the storage failure. */
      }
    }
  }

  if(editor)return <WishBook userId={userId} onPending={()=>{setPending(loadWantedOperation(localStorage,userId));setEditor(null);}} seed={editor} back={onBackToWishes} backToSource={()=>setEditor(null)} onExpired={onExpired}
    onPublic={setId} onSaved={card=>{setEditor(null);setRevision(r=>r+1);if(!card.public)onBackToWishes();}}/>;
  return (
    <>
      {!id && !composing && !newItem && parentLink}
      {!id && !newItem && (
        <CampusHeading masthead className={privateWishes ? "exchange-heading" : undefined}>
          <h1>{privateWishes ? "我的心愿" : "同学在找"}</h1>
        </CampusHeading>
      )}
      {navigation}
      {privateWishes && !id && <>
        <div className="segment-bar wish-filters" role="group" aria-label="心愿类型">
          {["全部心愿", "私人心愿", "公开求购"].map(label =>
            <button key={label} aria-pressed={label === wishFilter} onClick={() => setWishFilter(label)}>{label}</button>
          )}
        </div>
        {wishFilter !== "公开求购" && privateWishes}
      </>}
      {error && (
        <p className="error-banner" role="alert">
          {error}
        </p>
      )}
      {notice && <div className="notice"><span role="status">{notice}</span><button className="dismiss" aria-label="关闭提示" onClick={()=>setNotice("")}>×</button></div>}
      {pending && (
        <section className="wanted-panel" aria-label="求购操作核对">
          <h2>{busy ? "正在处理求购操作…" : "待核对的求购操作"}</h2>
          {!busy && (
            <>
              <p>
                {missing
                  ? "暂未查到结果。内容已保留，可以重新提交。"
                  : "核对上一次操作的结果后可继续。"}
              </p>
              <div className="actions">
                <button
                  className="secondary"
                  onClick={() => void run(pending, true)}
                >
                  核对求购结果
                </button>
                {missing && (
                  <button
                    className="primary"
                    onClick={() => void run(pending, false)}
                  >
                    重新提交
                  </button>
                )}
              </div>
            </>
          )}
        </section>
      )}
      <fieldset className="wanted-workspace" disabled={!!pending || busy}>
        {composing && wish ? (
          <WantedComposer
            wish={wish}
            onConfirm={(body) => void write("/wanted", body)}
            onCancel={onBackToWishes}
          />
        ) : newItem && id ? (
          <Publish
            durable
            userId={userId}
            onExpired={onExpired}
            onWantedResponse={(body) =>
              write("/wanted/" + id + "/responses", { item: body })
            }
            onCancel={() => setNewItem(false)}
          />
        ) : id ? (
          <WantedDetails
            key={id + "-" + revision}
            id={id}
            userId={userId}
            write={write}
            onOpenChat={onOpenChat}
            onViewItem={onViewItem}
            onEdit={(postId,convert)=>setEditor({title:"",public:true,postId,convert,parent:"求购详情"})} parentLabel={fromHome && id===initialId?"首页":fromWishes || privateWishes ? "我的心愿" : filters.mine ? "我的求购" : "同学在找"}
            onBack={() => {
              if(fromHome && id===initialId){onHome();return;}
              if(fromWishes){onBackToWishes();return;}
              setId(0);
              setError("");
              setNotice("");
            }}
            onNew={() => {
              setNewItem(true);
              setError("");
              setNotice("");
            }}
            onError={onError}
          />
        ) : (!privateWishes || wishFilter !== "私人心愿") && (
          <WantedList
            onCreate={onCreate} personal={!!privateWishes}
            filters={filters}
            onFilters={setFilters}
            onOpen={(postId) => {
              setId(postId);
              setError("");
              setNotice("");
            }}
            onError={onError}
          />
        )}
      </fieldset>
    </>
  );
}
