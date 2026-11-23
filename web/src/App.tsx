import { ExchangeStamp } from "./ExchangeStamp";
import campusExchange from "./assets/must-campus-exchange.png";
import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useAutoAnimate } from "@formkit/auto-animate/react";
import { Toaster, toast } from "sonner";
import {
  Bell,
  Heart,
  LogOut,
  Package,
  Plus,
  RefreshCw,
  Search,
  UserRound,
  X,
  ZoomIn,
} from "lucide-react";
import { api, post, ApiError, EMPTY, money, cents, imageUrl } from "./api";
import type { User, Item, Market, Offer, Trade } from "./api";
import { DealConversation } from "./DealConversation";
import { Publish } from "./Publish";

const PhotoViewer = lazy(() => import("./PhotoViewer"));

const itemStateName: Record<number, string> = {
  1: "可交易",
  2: "已预留",
  3: "已售出",
  4: "已下架",
};
const tradeStateName: Record<number, string> = {
  2: "待交接",
  3: "已完成",
  4: "已取消交接",
};
const offerName: Record<number, string> = {
  1: "沟通中",
  2: "已预留",
  3: "已拒绝",
  4: "商品已有其他交易",
  5: "咨询中",
};
function CampusHeading({ className, children }: { className: string; children: React.ReactNode }) {
  return (
    <section className={`campus-heading ${className}`}>
      <div>{children}</div>
      <img className="campus-scene" src={campusExchange} width={196} height={73} alt="" />
    </section>
  );
}

function Modal({
  open,
  onOpenChange,
  title,
  description,
  children,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  title: string;
  description?: string;
  children: React.ReactNode;
}) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="dialog">
          <div className="section-heading">
            <Dialog.Title>{title}</Dialog.Title>
            <Dialog.Close className="icon-button" aria-label="关闭">
              <X />
            </Dialog.Close>
          </div>
          {description && (
            <Dialog.Description className="muted">{description}</Dialog.Description>
          )}
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
function Empty({ title, detail }: { title: string; detail: string }) {
  return (
    <div className="empty">
      <Package size={36} />
      <h3>{title}</h3>
      <p>{detail}</p>
    </div>
  );
}
function ProductImage({ item }: { item: Item }) {
  const [failed, setFailed] = useState(false);
  return item.images.length && !failed ? (
    <img
      className="product-image"
      src={imageUrl(item.images[0])}
      alt={item.title}
      onError={() => setFailed(true)}
    />
  ) : (
    <div className={"product-placeholder tone-" + (item.item_id % 3)}>
      <Package size={36} strokeWidth={1.25} />
      <span>{item.images.length ? "照片暂时缺失" : "暂无照片"}</span>
    </div>
  );
}
export default function App() {
  const [user, setUser] = useState<User | null>(null),
    [checked, setChecked] = useState(false),
    [page, setPage] = useState("market"),
    [data, setData] = useState<Market>(EMPTY);
  const [query, setQuery] = useState(""),
    [maxPrice, setMaxPrice] = useState(""),
    [filter, setFilter] = useState<"available" | "mine">("available"),
    [shownIds, setShownIds] = useState<Set<number> | null>(null);
  const [loginOpen, setLoginOpen] = useState(false),
    [noticesOpen, setNoticesOpen] = useState(false),
    [selected, setSelected] = useState<Item | null>(null),
    [bid, setBid] = useState("");
  const [conversation, setConversation] = useState<number | null>(null);
  const [wishHintVisible, setWishHintVisible] = useState(true);
  const [viewer, setViewer] = useState<{
    item: Item;
    index: number;
    returnToDetail: boolean;
  } | null>(null);
  const [registering, setRegistering] = useState(false);
  const [authError, setAuthError] = useState("");
  const [username, setUsername] = useState(""),
    [password, setPassword] = useState(""),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(false),
    [busy, setBusy] = useState(false);
  const working = useRef(false),
    refreshing = useRef(false),
    latestRefresh = useRef(0),
    currentUser = useRef<User | null>(null);
  const [gridRef] = useAutoAnimate<HTMLDivElement>({ duration: 180 }),
    [noticeRef] = useAutoAnimate<HTMLDivElement>({ duration: 180 });
  useEffect(() => {
    window.scrollTo({ top: 0, behavior: "auto" });
  }, [page]);
  const refresh = useCallback(async (silent = false) => {
    if (!currentUser.current || (silent && refreshing.current)) return;
    const request = ++latestRefresh.current;
    refreshing.current = true;
    const identity = currentUser.current;
    try {
      const result = await api<Market>("/market");
      if (currentUser.current !== identity || request !== latestRefresh.current) return;
      setError("");
      setData(result);
      setShownIds(previous => silent && previous?.size
        ? previous : new Set(result.items.map(i => i.item_id)));
    } catch (e) {
      if (currentUser.current !== identity || request !== latestRefresh.current) return;
      if (e instanceof ApiError && e.status === 401) {
        currentUser.current = null;
        setUser(null);
        setConversation(null);
        setData(EMPTY);
        setShownIds(null);
        setFilter("available");
        setQuery("");
        setMaxPrice("");
        setError("连接已结束，请重新登录后查询最新交易。");
      } else if (!silent) setError(e instanceof Error ? e.message : "刷新失败");
    } finally {
      if (request === latestRefresh.current) refreshing.current = false;
    }
  }, []);
  useEffect(() => {
    api<User>("/me")
      .then((u) => {
        currentUser.current = u;
        setUser(u);
        void refresh();
      })
      .catch(() => {})
      .finally(() => setChecked(true));
  }, [refresh]);
  useEffect(() => {
    if (!user) return;
    const timer = setInterval(() => void refresh(true), 12000);
    return () => clearInterval(timer);
  }, [user, refresh]);
  async function act(
    fn: () => Promise<unknown>,
    message: string,
    refreshAfter = true,
  ) {
    if (working.current) return;
    working.current = true;
    setBusy(true);
    try {
      await fn();
      toast.success(message);
      if (refreshAfter) await refresh();
      return true;
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "操作失败");
      if (refreshAfter) await refresh();
      return false;
    } finally {
      working.current = false;
      setBusy(false);
    }
  }
  function resetAuth() {
    setRegistering(false);
    setPassword("");
    setAuthError("");
  }
  async function login(e: React.FormEvent) {
    e.preventDefault();
    if (working.current) return;
    working.current = true;
    setLoading(true);
    try {
      setAuthError("");
      const u = await post<User>(registering ? "/register" : "/login", { username, password });
      currentUser.current = u;
      setUser(u);
      resetAuth();
      setLoginOpen(false);
      setError("");
      await refresh();
    } catch (e) {
      setAuthError(e instanceof Error ? e.message : "账号操作失败");
    } finally {
      working.current = false;
      setLoading(false);
    }
  }
  async function logout() {
    if (await act(() => post("/logout"), "已退出账号", false)) {
      currentUser.current = null;
      setUser(null);
      setData(EMPTY);
      setShownIds(null);
      setFilter("available");
      setQuery("");
      setMaxPrice("");
      setPage("market");
      setSelected(null);
      setViewer(null);
      setConversation(null);
      setError("");
    }
  }
  function openPublish() {
    if (!user) {
      setLoginOpen(true);
      return;
    }
    setPage("publish");
  }
  const priceLimit = (() => {
    try {
      return cents(maxPrice, true);
    } catch {
      return null;
    }
  })();
  const available = data.items.filter(i => i.state === 1);
  const mine = data.items.filter(i => i.seller_id === user?.user_id);
  const searchTerms = query.toLowerCase().trim().split(/\s+/);
  const matches = (i: Item) => searchTerms.every(term =>
    (i.title + " " + i.description).toLowerCase().includes(term)
  ) && (!priceLimit || i.price_cents <= priceLimit);
  const shown = (i: Item) => !shownIds || shownIds.has(i.item_id) || i.seller_id === user?.user_id;
  const items = (filter === "mine" ? mine : available.filter(shown))
    .filter(matches).sort((a, b) => b.item_id - a.item_id);
  const hasNewItems = filter === "available" && available.some(i => !shown(i) && matches(i));
  function openScope(scope: "available" | "mine") {
    setPage("market");
    if (scope !== filter) {
      setFilter(scope);
      setQuery("");
      setMaxPrice("");
    }
  }
  const activeItem = selected
    ? data.items.find((i) => i.item_id === selected.item_id) || selected
    : null;
  const selectedOffers = activeItem
    ? data.outgoing.filter((o) => o.item_id === activeItem.item_id)
    : [];
  const openOffer = selectedOffers.find(o => o.state === 1 || o.state === 5);
  async function openInquiry(itemId: number) {
    if (!user) { setLoginOpen(true); return; }
    if (openOffer) { setSelected(null); setConversation(openOffer.offer_id); return; }
    await act(async () => {
      const result = await post<Offer>("/items/" + itemId + "/inquiry");
      setSelected(null);
      setConversation(result.offer_id);
    }, "已打开咨询");
  }
  function getItem(id: number) {
    return data.items.find(i => i.item_id === id);
  }
  async function subscribe() {
    try {
      if (!query.trim()) throw new Error("先输入想找的物品，例如“台灯”");
      const max_price = cents(maxPrice, true);
      await act(
        () => post("/wishes", { keywords: query.trim(), max_price }),
        "心愿已保存，有新货会提醒你",
      );
    } catch (e) {
      toast.error((e as Error).message);
    }
  }
  const showTradeClosed = useCallback((tradeId: number, state: number) => {
    setConversation(null);
    setPage("trades");
    setData(current => ({
      ...current,
      trades: current.trades.map(t => t.trade_id === tradeId ? { ...t, state } : t),
    }));
    void refresh();
  }, [refresh]);
  // Accepted offers have their own transaction card above the offer lists.
  const incomingOffers = data.incoming.filter(o => o.state !== 2);
  const outgoingOffers = data.outgoing.filter(o => o.state !== 2);
  function offerRows(offers: Offer[], incoming: boolean) {
    return offers.map((o) => (
      <article className="transaction" key={o.offer_id}>
        <div>
          <span className="tag">{o.price_cents ? (incoming ? "收到报价" : "我的报价") : "商品咨询"}</span>
          <h3>{getItem(o.item_id)?.title || "商品 #" + o.item_id}</h3>
          <p>
            {o.price_cents ? "MOP " + money(o.price_cents) : "尚未报价"}{" "}
            <span className="muted">· {offerName[o.state]}</span>
          </p>
        </div>
        <div className="actions">
          <button className="secondary" onClick={() => setConversation(o.offer_id)}>
            {o.state === 1 || o.state === 5 ? "聊一聊" : "查看对话"}
          </button>
          {incoming && o.state === 1 && (
            <button className="text-button" disabled={busy} onClick={() =>
              void act(() => post("/offers/" + o.offer_id + "/reject"), "已拒绝报价")
            }>拒绝报价</button>
          )}
        </div>
      </article>
    ));
  }
  function tradeRows(trades: Trade[]) {
    return trades.map((t) => {
      return (
        <article className="transaction" key={t.trade_id}>
          <div>
            <span className={"tag state-" + t.state}>{tradeStateName[t.state]}</span>
            <h3>{getItem(t.item_id)?.title || "商品 #" + t.item_id}</h3>
            <p>
              MOP {money(t.price_cents)} ·{" "}
              {user?.user_id === t.seller_id ? "我是卖家" : "我是买家"}
            </p>
          </div>
          {t.state === 4 && t.seller_id === user?.user_id && getItem(t.item_id)?.state === 4 &&
            !trades.some(later => later.item_id === t.item_id && later.trade_id > t.trade_id) && (
              <button className="secondary" disabled={busy} onClick={() =>
                void act(() => post("/trades/" + t.trade_id + "/relist"), "商品已重新上架")
              }>重新上架</button>
            )}
          {t.state === 2 && (
            <button className="secondary" onClick={() => setConversation(t.offer_id)}>交接对话</button>
          )}
        </article>
      );
    });
  }
  return (
    <>
      <Toaster position="bottom-center" richColors />
      <header className="site-header">
        <button
          className="brand"
          onClick={() => openScope("available")}
          aria-label="返回集市"
        >
          <span className="wordmark">
            MUST<span className="wordmark-dot">.</span>
          </span>
          <span className="brand-sub">校园集市</span>
        </button>
        <form
          className="search-box header-search"
          role="search"
          onSubmit={(e) => {
            e.preventDefault();
            if (page !== "market") setFilter("available");
            setPage("market");
          }}
        >
          <Search size={20} strokeWidth={1.6} />
          <input
            aria-label="搜索物品"
            placeholder={filter === "mine" && page === "market" ? "搜索我的发布…" : "搜索同学的闲置…"}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          {query && (
            <button
              type="button"
              className="icon-button"
              aria-label="清空搜索"
              onClick={() => setQuery("")}
            >
              <X size={16} />
            </button>
          )}
          <button type="submit" className="search-submit">
            搜索
          </button>
        </form>
        <div className="header-actions">
          {user && (
            <button
              className="icon-button notification-button"
              aria-label={"通知与心愿，" + data.notices.length + "条提醒"}
              onClick={() => setNoticesOpen(true)}
            >
              <Bell size={21} />
              {data.notices.length > 0 && (
                <span className="badge">{data.notices.length}</span>
              )}
            </button>
          )}
          <button className="primary publish-button" onClick={openPublish}>
            <Plus size={18} />
            发布闲置
          </button>
        </div>
        <nav aria-label="主导航">
          <button
            className={page === "market" ? "active" : ""}
            onClick={() => openScope("available")}
          >
            校园集市
          </button>
          <button
            className={page === "trades" ? "active" : ""}
            onClick={() => (user ? setPage("trades") : setLoginOpen(true))}
          >
            我的交易
          </button>
          <div className="account-actions">
            {user ? (
              <>
                <span className="account">{user.username}</span>
                <button disabled={busy} onClick={() => void logout()}>
                  <LogOut size={16} aria-hidden="true" />
                  退出登录
                </button>
              </>
            ) : (
              <button disabled={!checked} onClick={() => setLoginOpen(true)}>
                <UserRound size={16} aria-hidden="true" />
                {checked ? "登录" : "连接中"}
              </button>
            )}
          </div>
        </nav>
      </header>
      <main>
        {error && (
          <div className="error-banner" role="alert">
            {error}
            <button
              onClick={() => (user ? void refresh() : setLoginOpen(true))}
            >
              {user ? "重试" : "重新登录"}
            </button>
          </div>
        )}
        {page === "publish" && user ? (
          <Publish
            key={user.user_id}
            onCancel={() => setPage("market")}
            onPublished={(item) => {
              if (item) {
                setData(old => ({ ...old, items: [...old.items.filter(i => i.item_id !== item.item_id), item] }));
              }
              setPage("market");
              setFilter("mine");
              setQuery("");
              setMaxPrice("");
              void refresh();
            }}
          />
        ) : page === "trades" && user ? (
          <>
            <CampusHeading className="page-heading">
              <div className="eyebrow">YOUR EXCHANGES</div>
              <h1>每一次流转，都有记录。</h1>
              <p className="lead">聊好后双方点成交，当面交接后由买家确认完成。</p>
            </CampusHeading>
            <div className="section-heading">
              <h2>交易记录</h2>
              <button className="text-button" onClick={() => void refresh()}>
                <RefreshCw size={16} />
                刷新
              </button>
            </div>
            <div className="panel transaction-list">
              {data.trades.length ? (
                tradeRows(data.trades)
              ) : (
                <Empty
                  title="还没有交易"
                  detail="双方都点成交后，交易会出现在这里。"
                />
              )}
            </div>
            <div className="trade-columns">
              <section>
                <h2>收到的咨询与报价</h2>
                <div className="panel transaction-list">
                  {incomingOffers.length ? (
                    offerRows(incomingOffers, true)
                  ) : (
                    <Empty
                      title="等待好消息"
                      detail="同学来咨询或报价时，会出现在这里。"
                    />
                  )}
                </div>
              </section>
              <section>
                <h2>发出的咨询与报价</h2>
                <div className="panel transaction-list">
                  {outgoingOffers.length ? (
                    offerRows(outgoingOffers, false)
                  ) : (
                    <Empty
                      title="还没有报价"
                      detail="去集市看看有没有需要的物品。"
                    />
                  )}
                </div>
              </section>
            </div>
          </>
        ) : (
          <>
            <CampusHeading className="market-intro">
              <h1>校园闲置，接着用。</h1>
              <p>澳门科技大学 · 同学之间的好物交换</p>
            </CampusHeading>
            <div className="market-layout">
              <aside className="market-sidebar" aria-label="商品筛选">
                <h2>逛逛集市</h2>
                <div className="tabs" role="group" aria-label="商品范围">
                  {(["available", "mine"] as const).map(scope => (
                    <button
                      key={scope}
                      className={filter === scope ? "selected" : ""}
                      aria-pressed={filter === scope}
                      onClick={() => {
                        if (scope === "mine" && !user) setLoginOpen(true);
                        else openScope(scope);
                      }}
                    >
                      {scope === "mine" ? "我的发布" : "在售闲置"}
                      {user && <span aria-hidden="true">{scope === "mine" ? mine.length : available.length}</span>}
                    </button>
                  ))}
                </div>
                {filter === "available" && <>
                  <div className="budget-section">
                    <label htmlFor="max-price">预算上限</label>
                    <div className="price-filter">
                      <span>MOP</span>
                      <input
                        id="max-price"
                        aria-label="最高价格"
                        inputMode="decimal"
                        placeholder="不限"
                        value={maxPrice}
                        onChange={(e) => setMaxPrice(e.target.value)}
                      />
                    </div>
                    {priceLimit === null && (
                      <p className="error">请输入有效的最高价格</p>
                    )}
                  </div>
                  {wishHintVisible ? (
                    <div className="wish-note">
                      <button
                        className="note-dismiss"
                        aria-label="收起心愿提醒提示"
                        onClick={() => setWishHintVisible(false)}
                      >
                        <X size={15} />
                      </button>
                      <Heart size={23} strokeWidth={1.5} />
                      <h3>想找的东西，帮你留意。</h3>
                      <p>
                        {query.trim()
                          ? `有新的“${query.trim()}”时提醒你。`
                          : "搜一下想找的物品，有新货时告诉你。"}
                      </p>
                      <button
                        className="wish-button"
                        onClick={() =>
                          user ? void subscribe() : setLoginOpen(true)
                        }
                        disabled={busy}
                      >
                        有新货提醒我
                      </button>
                    </div>
                  ) : (
                    <button
                      className="text-button wish-restore"
                      onClick={() => setWishHintVisible(true)}
                    >
                      <Heart size={16} />
                      有新货提醒我
                    </button>
                  )}
                </>}
              </aside>
              <section className="catalogue" aria-label="商品列表">
                <div className="section-heading market-heading">
                  <h2>
                    {query.trim()
                      ? `“${query.trim()}”的搜索结果`
                      : filter === "mine"
                        ? "我的发布"
                        : "在售闲置"}
                    {user && <span className="item-count">{items.length} 件</span>}
                  </h2>
                  {user && (
                    <button className="text-button" onClick={() => void refresh()}>
                      <RefreshCw size={15} />
                      刷新
                    </button>
                  )}
                </div>
                {hasNewItems && (
                  <button
                    className="new-items"
                    onClick={() => setShownIds(new Set(data.items.map(i => i.item_id)))}
                  >
                    有新商品，点击查看
                  </button>
                )}
                {!user ? (
                  <div className="welcome">
                    <div>
                      <h3>登录后查看商品</h3>
                      <p>登录之后逛集市、向同学报价，或发布自己的闲置。</p>
                    </div>
                    <button
                      className="primary"
                      onClick={() => setLoginOpen(true)}
                    >
                      登录逛逛
                    </button>
                  </div>
                ) : (
                  <div className="product-grid" ref={gridRef}>
                    {items.map((i) => (
                      <article className="product-card" key={i.item_id}>
                        <div className="product-visual">
                          <button
                            className="product-photo"
                            aria-label={
                              i.images.length
                                ? `查看${i.title}的大图`
                                : `查看${i.title}的详情`
                            }
                            onClick={() => {
                              if (i.images.length)
                                setViewer({
                                  item: i,
                                  index: 0,
                                  returnToDetail: false,
                                });
                              else {
                                setSelected(i);
                                setBid(money(i.price_cents));
                              }
                            }}
                          >
                            <ProductImage item={i} />
                            {i.images.length > 0 && (
                              <span className="photo-zoom">
                                <ZoomIn size={16} />
                              </span>
                            )}
                          </button>
                          <span className={"product-status state-" + i.state}>
                            {itemStateName[i.state]}
                          </span>
                        </div>
                        <button
                          className="product-body"
                          aria-label={`${i.title}，MOP ${money(i.price_cents)}，${itemStateName[i.state]}，查看详情`}
                          onClick={() => {
                            setSelected(i);
                            setBid(money(i.price_cents));
                          }}
                        >
                          <div className="product-heading">
                            <h3>{i.title}</h3>
                            <strong className="price-tag">
                              <small>MOP</small> {money(i.price_cents)}
                            </strong>
                          </div>
                          <p>{i.description || "点开看看这件物品"}</p>
                          <span className="product-meta">
                            {i.seller_id === user.user_id
                              ? "我的发布"
                              : "同学发布"}
                          </span>
                        </button>
                      </article>
                    ))}
                  </div>
                )}
                {user && !items.length && (
                  <Empty
                    title={query.trim() ? "暂时没有找到" : filter === "mine" ? "还没有发布过闲置" : "暂无在售闲置"}
                    detail={
                      filter === "mine"
                        ? query.trim() ? "试试其他关键词。" : "点「发布闲置」上架自己的物品。"
                        : "搜一下想找的物品，可以留下到货提醒。"
                    }
                  />
                )}
              </section>
            </div>
          </>
        )}
        {!(page === "publish" && user) && (
          <footer className="bottom-note">
            <span>MUST CAMPUS MARKET</span>
            <p>闲置流转，校园见。</p>
            <span className="footer-postmark">
              澳门 · 氹仔
              <ExchangeStamp />
            </span>
          </footer>
        )}
      </main>
      <Modal
        open={loginOpen}
        onOpenChange={open => { if (!loading) { setLoginOpen(open); if (!open) resetAuth(); } }}
        title={registering ? "注册校园集市账号" : "欢迎回到校园集市"}
      >
        <form onSubmit={login} className="login-form">
          <label className="field">
            账号
            <input
              autoComplete="username"
              pattern={registering ? "[A-Za-z0-9_\\-]{1,15}" : undefined}
              maxLength={15}
              title={registering ? "1 至 15 位英文字母、数字、下划线或短横线" : undefined}
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
          </label>
          <label className="field">
            密码
            <input
              type="password"
              autoComplete={registering ? "new-password" : "current-password"}
              minLength={registering ? 8 : undefined}
              maxLength={31}
              pattern={registering ? "[!-~]{8,31}" : undefined}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </label>
          {registering && <p className="muted">账号可用 1–15 位英文字母、数字、下划线或短横线。密码可用 8–31 位可见 ASCII 字符。</p>}
          {authError && <p className="error" role="alert">{authError}</p>}
          <button className="primary full" disabled={loading}>
            {loading ? "请稍候…" : registering ? "注册并进入集市" : "进入集市"}
          </button>
          <button className="text-button" type="button" disabled={loading} onClick={() => {
            setRegistering(!registering); setAuthError(""); setPassword("");
          }}>{registering ? "已有账号，去登录" : "注册账号"}</button>
        </form>
      </Modal>
      <Modal
        open={!!activeItem}
        onOpenChange={(v) => !v && setSelected(null)}
        title={activeItem?.title || "商品详情"}
        description="价格与物品信息由卖家填写，请在交接时确认实际情况。"
      >
        {activeItem && (
          <div className="detail-content">
            <div className="detail-photos">
              {activeItem.images.length ? (
                activeItem.images.map((ref, index) => (
                  <button
                    className="detail-photo-button"
                    key={ref}
                    aria-label={`查看${activeItem.title}的第${index + 1}张大图`}
                    onClick={() => {
                      setSelected(null);
                      setViewer({
                        item: activeItem,
                        index,
                        returnToDetail: true,
                      });
                    }}
                  >
                    <img src={imageUrl(ref)} alt={activeItem.title} />
                    <span className="photo-zoom">
                      <ZoomIn size={16} />
                    </span>
                  </button>
                ))
              ) : (
                <ProductImage item={activeItem} />
              )}
            </div>
            <div className="section-heading">
              <strong className="detail-price">
                MOP {money(activeItem.price_cents)}
              </strong>
              <span className={"tag state-" + activeItem.state}>
                {itemStateName[activeItem.state]}
              </span>
            </div>
            <p className="description">
              {activeItem.description || "卖家暂未填写描述。"}
            </p>
            {activeItem.seller_id === user?.user_id ? (
              <p className="muted">
                {activeItem.state === 3 ? "这件物品已售出，可在“我的交易”查看交易记录。" : "这是你的发布。收到的报价会出现在“我的交易”。"}
              </p>
            ) : activeItem.state === 1 ? (
              <div className="detail-deal">
                <button className="secondary full" disabled={busy} onClick={() => void openInquiry(activeItem.item_id)}>
                  {openOffer ? "继续对话" : "先问问卖家"}
                </button>
                {!openOffer && <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  try {
                    const amount = cents(bid);
                    if (
                      await act(
                        () =>
                          post("/items/" + activeItem.item_id + "/offers", {
                            price_cents: amount,
                          }),
                        "报价已发出，可在我的交易里与对方聊一聊",
                      )
                    )
                      setSelected(null);
                  } catch (e) {
                    toast.error((e as Error).message);
                  }
                }}
              >
                <label className="field">
                  我的报价
                  <div className="money-input">
                    <span>MOP</span>
                    <input
                      aria-label="我的报价金额"
                      value={bid}
                      inputMode="decimal"
                      onChange={(e) => setBid(e.target.value)}
                    />
                  </div>
                </label>
                <button
                  className="primary full"
                  disabled={busy}
                >
                  发送报价
                </button>
              </form>}
              </div>
            ) : (
              <p className="muted">这件物品暂时不能报价，可以看看其他闲置。</p>
            )}
          </div>
        )}
      </Modal>
      <Modal
        open={noticesOpen}
        onOpenChange={setNoticesOpen}
        title="心愿有回音"
        description="关闭一条提醒不会停止订阅；停用请在下方心愿列表操作。"
      >
        <div className="notice-list" ref={noticeRef}>
          {data.notices.length ? (
            data.notices.map((n) => {
              const i = getItem(n.item_id);
              return (
                <article className="notice" key={n.notification_id}>
                  <div className="notice-icon">
                    <Bell size={19} />
                  </div>
                  <button
                    className="notice-main"
                    onClick={() => {
                      if (i) {
                        setSelected(i);
                        setNoticesOpen(false);
                      }
                    }}
                  >
                    <strong>{i?.title || "有新商品命中心愿"}</strong>
                    <span>
                      {i
                        ? "MOP " +
                          money(i.price_cents) +
                          " · " +
                          itemStateName[i.state]
                        : "刷新列表查看商品"}
                    </span>
                  </button>
                  <button
                    className="icon-button"
                    aria-label="关闭这条提醒"
                    disabled={busy}
                    onClick={() =>
                      void act(
                        () => post("/notices/" + n.notification_id + "/close"),
                        "这条提醒已关闭",
                      )
                    }
                  >
                    <X size={18} />
                  </button>
                </article>
              );
            })
          ) : (
            <Empty
              title="好消息会在这里出现"
              detail="先保存一个心愿，匹配的新物品发布后会提醒你。"
            />
          )}
        </div>
        <h3>我的心愿</h3>
        <div className="wish-list">
          {data.wishes.map((w) => (
            <div className="wish-row" key={w.rule_id}>
              <div>
                <strong>{w.keywords}</strong>
                <span>
                  {w.max_price ? "最高 MOP " + money(w.max_price) : "不限价格"}{" "}
                  · {w.enabled ? "正在留意" : "已停用"}
                </span>
              </div>
              <button
                className="text-button"
                disabled={busy}
                onClick={() =>
                  void act(
                    () => post("/wishes/" + w.rule_id, { enabled: !w.enabled }),
                    w.enabled ? "已停止后续提醒" : "已开始留意之后的新商品",
                  )
                }
              >
                {w.enabled ? "停止订阅" : "重新启用"}
              </button>
            </div>
          ))}
          {!data.wishes.length && (
            <p className="muted">在集市搜索物品后，点击“有新货提醒我”。</p>
          )}
        </div>
      </Modal>
      {user && conversation !== null && (
        <Modal open onOpenChange={(open) => { if (!open) setConversation(null); }}
          title={getItem([...data.incoming, ...data.outgoing].find(o => o.offer_id === conversation)?.item_id || 0)?.title || "交接对话"}>
          <DealConversation key={user.user_id + "-" + conversation} offerId={conversation}
            userId={user.user_id} onChange={refresh} onTradeClosed={showTradeClosed} />
        </Modal>
      )}
      {viewer && (
        <Suspense fallback={null}>
          <PhotoViewer
            images={viewer.item.images}
            title={viewer.item.title}
            index={viewer.index}
            onClose={() => {
              if (viewer.returnToDetail) setSelected(viewer.item);
              setViewer(null);
            }}
          />
        </Suspense>
      )}
    </>
  );
}
