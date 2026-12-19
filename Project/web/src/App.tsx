import { SearchWishButton } from "./SearchWishButton";
import { ProductImage, itemStatusLabel } from "./ProductCard";
import { disclosureLabels, readDisclosure } from "./disclosure";
import { amountText, priceLabel } from "./pricing";
import { MediaVerification } from "./MediaVerification";
import { DetailPhoto } from "./DetailPhoto";
import { useCardReorder } from "./useCardReorder";
import { MarketLanding, MarketTile } from "./MarketLanding";
import school from "./assets/campus-masthead.webp";
import footerMark from "./assets/campus-footer.webp";
import { MarketMark } from "./CampusMarks";
import { CampusHeading } from "./CampusHeading";
import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Toaster, toast } from "sonner";
import {
  Bell,
  Filter,
  Package,
  RefreshCw,
  X,
} from "lucide-react";
import { api, post, ApiError, EMPTY, money, cents, imageUrl } from "./api";
import type { User, Item, Market, Offer, Trade } from "./api";
import { DealConversation } from "./DealConversation";
import { NicknameSettings } from "./PasswordSettings";
import { PhotoDraftAvailable, Publish } from "./Publish";
import { RentalMarket, RentalOrders, RentalPublish } from "./Rentals";
import { Wanted } from "./Wanted";
import { ConfirmAction } from "./ConfirmAction";
import { WishPrompts } from "./WishPrompts";
import { loadWantedOperation } from "./wantedData";
import type { WishSource } from "./wantedData";
import { PasswordSettings } from "./PasswordSettings";
import { AuthForm } from "./AuthForm";
import { SupportCases } from "./SupportCases";
import { BatchForm, BatchDetails } from "./MoveBatch";
import { MoveRecovery } from "./MoveRecovery";
import { MoveInquiryButton, PublicSchedule } from "./MovePickup";
import { caseEventLabels } from "./IncidentEvidence";
import { IncidentDetail, IncidentPanel, type CaseNotice } from "./IncidentPanel";
import { WishBook, type WishSeed } from "./WishBook";
import { OrderDetails, type OrderView } from "./OrderDetails";
import { loadPublication } from "./publication";
import { readCatalog, readInbox, readExchanges, cityLabel, studentLoginMode, linkedItem, setItemLink, categoryLabels, readCatalogPreferences } from "./marketViews";
import type { City, ItemCategory } from "./marketViews";

const PhotoViewer = lazy(() => import("./PhotoViewer"));

const tradeStateName: Record<number, string> = {
  2: "待交接",
  3: "已完成",
  4: "已取消交接",
};
const offerName: Record<number, string> = {
  1: "沟通中",
  2: "已预留",
  3: "已拒绝",
  4: "本次协商已结束",
  5: "咨询中",
};
function ParentLink({label, onClick, disabled}: {label: string; onClick: () => void; disabled?: boolean}) {
  return <button type="button" className="back-btn" onClick={onClick} disabled={disabled}>
    ‹ 返回{label}
  </button>;
}

type PageDialogProps = {
  open: boolean; onOpenChange: (open: boolean) => void; title: string;
  header: React.ReactNode; parentLink?: React.ReactNode; account?: boolean;
  description?: string; children: React.ReactNode;
};
function Modal({open,onOpenChange,title,header,parentLink,account,description,children}: PageDialogProps) {
  const content=<><div className="page-actions">{parentLink}<Dialog.Close aria-label="关闭" className="close-page">×</Dialog.Close></div>
    {account ? <section className="account-paper"><header><Dialog.Title>{title}</Dialog.Title><img src={footerMark} alt=""/></header>{children}</section>
    : <><div className="page-head"><div><Dialog.Title asChild><h1>{title}</h1></Dialog.Title>
        {description && <p className="meta">{description}</p>}</div><img src={school} alt=""/></div>{children}</>}</>;
  return <Dialog.Root open={open} onOpenChange={onOpenChange}><Dialog.Portal>
    <Dialog.Content className="page-dialog" aria-describedby={undefined}>
      <div className="campus-site">{header}<main className="screen">{content}</main><MarketFooter/></div>
    </Dialog.Content>
  </Dialog.Portal></Dialog.Root>;
}
function TradeWorkspace({header,title,role,parentLabel="我的交易",onUp,onClose,children}: {
  header: React.ReactNode; role?: string; parentLabel?: string; title: string;
  onUp: () => void; onClose: () => void; children: React.ReactNode;
}) {
  return <Modal open onOpenChange={open=>{if(!open)onClose();}} header={header} title={title} description={role}
    parentLink={<ParentLink label={parentLabel} onClick={onUp}/>}>{children}</Modal>;
}
function ExchangeRow({ title, price, tag, state, detail, children }: {
  title: string;
  price: number;
  tag: string;
  state?: number;
  detail: string;
  children: React.ReactNode;
}) {
  return (
    <article className="row">
      <div className="name-price"><strong>{title}</strong>{price > 0
        ? <span className="amount"><small>MOP</small> {amountText(price)}</span> : <span>尚未报价</span>}</div>
      <div className="bar"><span className={state===2 ? "mint-tag" : "meta"} title={detail}>{tag}</span>
        <div className="actions">{children}</div></div>
    </article>
  );
}

function MarketFooter() {
  return <footer><span>MUST CAMPUS MARKET</span><span>澳门 · 珠海 <img src={footerMark} alt=""/></span></footer>;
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
type ItemDetail = Item & { origin?: "market" | "mine" | "notices" | "wanted" | "batch" };
export default function App() {
  const [user, setUser] = useState<User | null>(null),
    [checked, setChecked] = useState(false),
    [page, setPage] = useState("market"),
    [data, setData] = useState<Market>(EMPTY);
  const [initialCatalog] = useState(readCatalogPreferences);
  const publicCatalog = useRef({...initialCatalog,pickupDate:""});
  const [category, setCategory] = useState<ItemCategory | "">(initialCatalog.category);
  const [query, setQuery] = useState(initialCatalog.query),
    [maxPrice, setMaxPrice] = useState(initialCatalog.maxPrice),
    [includeUnpriced, setIncludeUnpriced] = useState(initialCatalog.includeUnpriced),
    [filter, setFilter] = useState<"public" | "mine">("public"),
    [hasNewItems, setHasNewItems] = useState(false);
  const firstPageMaxId = useRef<number | null>(null);
  const [loginOpen, setLoginOpen] = useState(false),
    [noticesOpen, setNoticesOpen] = useState(false),
    [selected, setSelected] = useState<ItemDetail | null>(null);
  const [conversation, setConversation] = useState<{id: number; item?: ItemDetail; fromItem?: boolean; fromHome?:boolean; fromNotice?:boolean; quote?:boolean; wantedHistory?: boolean} | null>(null);
  const [wantedEntry, setWantedEntry] = useState<{ wish: WishSource | null; sequence: number; postId?: number; fromWishes?:boolean;fromHome?:boolean }>({wish:null,sequence:0});
  const afterLogin = useRef<"wishes" | "wanted" | "mine" | null>(null);
  const [editingItem,setEditingItem]=useState<import("./Publish").EditableListing | null>(null);
  const [hasRentals,setHasRentals]=useState(false);
  const editSource=useRef<ItemDetail | null>(null);
  const restoreListing=useRef<number | null>(null);
  const scrollTarget=useRef(0), listingScroll=useRef(0), draftScroll=useRef(0);
  const [ownState,setOwnState] = useState("全部");
  const [accountOpen,setAccountOpen] = useState(false);
  const [wishSeed,setWishSeed]=useState<WishSeed|null>(null);
  const [wishRevision, setWishRevision] = useState(0);
  const [viewer, setViewer] = useState<{
    item: Item;
    index: number;
    returnToDetail: boolean;
  } | null>(null);
  const [visionEnabled,setVisionEnabled] = useState(false);
  const [testMode,setTestMode] = useState(false);
  const [mode, setMode] = useState<boolean | null>(null);
  const [city, setCity] = useState<City>(initialCatalog.city);
  const [rentalOrder,setRentalOrder]=useState<number|null>(null);
  const [pickupDate,setPickupDate] = useState("");
  const [publishParent,setPublishParent]=useState("首页");
  const [batchParent,setBatchParent]=useState("发布闲置");
  const [renewBatch,setRenewBatch] = useState<number|null>(null);
  const [reminders,setReminders] = useState<number[]>([]);
  const [before, setBefore] = useState(0);
  const [history, setHistory] = useState<number[]>([]);
  const [nextBefore, setNextBefore] = useState(0);
  const [noticeCount, setNoticeCount] = useState<number | null>(null);
  const [caseNotes,setCaseNotes]=useState<CaseNotice[]>([]);
  type ExchangeNotice={id:number;kind:number;price:number;closed:number;thread:number;item:number;title:string};
  const [exchangeNotes,setExchangeNotes]=useState<ExchangeNotice[]>([]);
  const [noticeCase,setNoticeCase]=useState<number|null>(null);
  const [noticeRevision,reloadNotices]=useState(0);
  const [caseUnread, setCaseUnread] = useState(0);
  const totalNotices = (noticeCount ?? 0) + caseUnread;
  useEffect(() => {
    if (!user || !mode || user.can_review) { setCaseUnread(0);setCaseNotes([]);setExchangeNotes([]);setNoticeCase(null);return; }
    let active = true;
    async function readBadge() {
      try {
        if(noticesOpen){
          const [cases,trades]=await Promise.all([api<{notices:CaseNotice[]}>("/case-notices"),api<{notices:ExchangeNotice[]}>("/exchange-notices")]);
          if(active){setCaseNotes(cases.notices);setExchangeNotes(trades.notices);setCaseUnread(cases.notices.filter(n=>!n.read_at).length+trades.notices.filter(n=>!n.closed).length);}
        }else{
          const [cases,trades]=await Promise.all([api<{count:number}>("/case-notices/unread"),api<{count:number}>("/exchange-notices/unread")]);
          if(active)setCaseUnread(cases.count+trades.count);
        }
      } catch { /* The inbox remains available during a temporary loss of connectivity. */ }
    }
    void readBadge();
    const timer = setInterval(() => void readBadge(), 12000);
    return () => { active = false; clearInterval(timer); };
  }, [user?.user_id, mode, noticesOpen,noticeRevision]);
  const [orderView,setOrderView]=useState<OrderView>("order");
  const [order, setOrder] = useState<Trade | null>(null);
  const [fetching, setFetching] = useState(false);
  const [error, setError] = useState(""),
    [loading, setLoading] = useState(false),
    [busy, setBusy] = useState(false);
  const working = useRef(false),
    refreshing = useRef(false),
    latestRefresh = useRef(0),
    currentUser = useRef<User | null>(null);
  useEffect(() => {
    window.scrollTo({ top: scrollTarget.current, behavior: "auto" });
    scrollTarget.current=0;
  }, [page]);
  useLayoutEffect(() => {
    if(page!=="market" || restoreListing.current===null || fetching || !data.items.length) return;
    window.scrollTo(0,restoreListing.current);
    restoreListing.current=null;
  },[page,fetching,data.items]);
  useEffect(() => {
    if (filter !== "public") return;
    publicCatalog.current = {city,category,query,maxPrice,includeUnpriced,pickupDate};
    try {
      sessionStorage.setItem("mcm.catalog-filters", JSON.stringify({ city, category, query, maxPrice, includeUnpriced }));
    } catch { /* Storage may be disabled. */ }
  }, [filter, city, category, query, maxPrice, includeUnpriced, pickupDate]);
  const priceLimit = (() => {
    try { return cents(maxPrice,true); } catch { return null; }
  })();
  function firstPage() {
    setBefore(0);
    setHistory([]);
    setNextBefore(0);
  }
  const clearSession = useCallback(() => {
    currentUser.current = null; afterLogin.current = null; ++latestRefresh.current;
    restoreListing.current=null; editSource.current=null;
    scrollTarget.current=0;listingScroll.current=0;draftScroll.current=0;
    setEditingItem(null); setHasRentals(false);setOwnState("全部");setUser(null); setWantedEntry({wish:null,sequence:0}); setConversation(null); setOrder(null); setViewer(null); setNoticesOpen(false);
    setSelected(null); setData(EMPTY); firstPageMaxId.current = null; setHasNewItems(false); setNoticeCount(null);
    setFilter("public"); setCity("all"); setPickupDate(""); setRenewBatch(null); setReminders([]); setCategory(""); setQuery(""); setMaxPrice(""); setIncludeUnpriced(false); setPage("market");
    setBefore(0); setHistory([]); setNextBefore(0); setFetching(false); refreshing.current = false;
  }, []);
  const enter = useCallback((u: User) => {
    currentUser.current = u; setUser(u); setError(""); setLoginOpen(false);
    if(u.can_review){setPage("support");return;}
    const destination = afterLogin.current;
    afterLogin.current = null;
    try {
      if (loadWantedOperation(localStorage,u.user_id)) setPage("wanted");
      else if (loadPublication(localStorage,u.user_id)) setPage("publish");
      else if (destination === "mine") { setPage("market"); setFilter("mine"); setCategory(""); setQuery(""); setMaxPrice(""); setIncludeUnpriced(false); setPickupDate(""); setBefore(0); setHistory([]); }
      else if (destination) setPage(destination);
    }
    catch { setError("浏览器无法读取待核对的发布记录。"); }
  }, []);
  function signalAccountChange() {
    try { localStorage.setItem("mcm.account-change",crypto.randomUUID()); } catch { /* Storage may be disabled. */ }
  }
  useEffect(() => {
    const change = (e: StorageEvent) => {
      if (e.key === "mcm.account-change") window.location.reload();
    };
    window.addEventListener("storage",change);
    return () => window.removeEventListener("storage",change);
  },[]);
  const expireWanted = useCallback(() => { clearSession(); setLoginOpen(true); }, [clearSession]);
  function requestLogin(destination: "wishes" | "wanted" | "mine") {
    afterLogin.current = destination;
    setLoginOpen(true);
  }
  function startWish(pub:boolean,title=""){
    setWishSeed({public:pub,title,parent:page==="market"?"首页":"我的心愿",city:city==="all"?undefined:city,budget:pub ? 0 : priceLimit??0});
    if(user)setPage("wishes");else requestLogin("wishes");
  }
  function openWanted(wish: WishSource | null = null, postId?: number) {
    if (!user) { requestLogin("wanted"); return; }
    setNoticesOpen(false);
    setWantedEntry(old => ({wish,postId,fromWishes:page==="wishes",fromHome:page==="market" && !!postId,sequence:old.sequence+1})); setPage("wanted");
  }
  async function openNoticeThread(n:ExchangeNotice){
    const actor=currentUser.current;
    try{
      const item=await api<Item>("/items/"+n.item);
      if(actor!==currentUser.current)return;
      setNoticesOpen(false);setConversation({id:n.thread,item,fromNotice:true});
    }catch(e){toast.error(e instanceof Error?e.message:"交易暂时无法打开");}
  }
  async function openWantedChat(offer: number, itemId: number) {
    const identity = currentUser.current;
    const request = ++detailRequest.current;
    const opening = {id: offer, wantedHistory: true};
    setConversation(opening);
    // Catalog details enrich the chat. Only update the exact chat the user opened.
    try {
      const item = await api<Item>("/items/" + itemId);
      if (currentUser.current === identity && detailRequest.current === request)
        setConversation(current => current === opening ? {...opening, item} : current);
    } catch (err) {
      if (currentUser.current === identity && detailRequest.current === request &&
          err instanceof ApiError && err.status === 401) expireWanted();
    }
  }
  const reloadMode = useCallback(async () => {
    const value = await api<{student_login?: unknown;test_mode?:boolean;vision_configured?:boolean}>("/health");
    setTestMode(value.test_mode===true);
    setVisionEnabled(value.vision_configured===true);
    setMode(studentLoginMode(value));
  }, []);
  useEffect(() => {
    let active = true;
    Promise.allSettled([reloadMode(),api<User>("/me")]).then(([health, me]) => {
      if (!active) return;
      if (me.status === "fulfilled") enter(me.value);
      if (health.status === "rejected") setError("暂时连不上集市，请重试。");
      setChecked(true);
    });
    return () => { active = false; };
  }, [reloadMode,enter]);
  const refresh = useCallback(async (silent = false) => {
    const identity = currentUser.current;
    if (!identity || mode === null || (silent && refreshing.current)) return;
    const request = ++latestRefresh.current;
    refreshing.current = true;
    if (!silent) setFetching(true);
    function current() { return currentUser.current === identity && request === latestRefresh.current; }
    try {
      if (noticesOpen || page === "wishes") {
        const view = await readInbox(mode);
        if (!current()) return;
        setData(d => ({...d, notices:view.notices, wishes:view.wishes, items:view.items}));
        setNoticeCount(view.notices.filter(n=>!n.closed).length);
      } else if (page === "trades") {
        const view = await readExchanges(mode);
        if (!current()) return;
        setData(d => ({...d, incoming:view.incoming, outgoing:view.outgoing, trades:view.trades, items:view.items}));
        if (typeof view.notice_count === "number") setNoticeCount(view.notice_count);
      } else if (page === "market") {
        const filters = {city, scope:filter, before, query, category:mode && filter==="public" ? category : "" as const, maxPrice:priceLimit ?? 0, includeUnpriced, pickupDate:filter==="public" ? pickupDate : ""};
        let view = await readCatalog(filters, identity.user_id, mode);
        if (!current()) return;

        const newestId = Math.max(0,...view.items.map(row=>row.item_id));
        const ceiling = firstPageMaxId.current;
        const publicFirstPage = filter === "public" && before === 0;
        const deferArrivals = silent && publicFirstPage && ceiling !== null && newestId > ceiling;
        if (deferArrivals) {
          // Keep the accepted ID range live even when new listings displace the entire page.
          view = ceiling === 0
            ? {...view, items:[], next_before:0}
            : await readCatalog({...filters, before:ceiling + 1}, identity.user_id, mode);
          if (!current()) return;
        } else if (publicFirstPage && (!silent || ceiling === null)) {
          firstPageMaxId.current = newestId;
        }
        if (typeof view.notice_count === "number") setNoticeCount(view.notice_count);
        setHasNewItems(deferArrivals);
        setData(d => ({...d, items:view.items, outgoing:view.courseOffers ?? d.outgoing}));
        setNextBefore(view.next_before);
      }
      if (current()) setError("");
    } catch (e) {
      if (!current()) return;
      if (e instanceof ApiError && e.status === 401) {
        clearSession(); setError("连接已结束，请重新登录后查询最新交易。");
      } else if (!silent) setError(e instanceof Error ? e.message : "刷新失败");
    } finally {
      if (current()) { refreshing.current = false; setFetching(false); }
    }
  }, [mode,page,noticesOpen,filter,city,before,query,category,priceLimit,includeUnpriced,pickupDate,clearSession]);
  useEffect(() => {
    if (!user || mode === null) return;
    firstPageMaxId.current = null; setHasNewItems(false); setNextBefore(0);
    setData(EMPTY);
    void refresh();
    const timer = setInterval(() => void refresh(true), 12000);
    return () => { ++latestRefresh.current; refreshing.current = false; clearInterval(timer); };
  }, [user,mode,refresh]);
  useEffect(() => {
    if (!user || !mode) return;
    let live=true;
    const load = async () => {
      try {
        const result=await api<{batch_ids:number[]}>("/move-reminders");
        if(live) setReminders(result.batch_ids);
      } catch { /* The seller can also renew directly from an expired listing. */ }
    };
    void load();
    const timer=setInterval(()=>void load(),12000);
    return ()=>{live=false;clearInterval(timer);};
  },[user,mode,page]);
  const currentViewRefresh = useRef(refresh);
  useEffect(() => { currentViewRefresh.current = refresh; }, [refresh]);
  async function act(
    fn: () => Promise<unknown>,
    message: string,
    refreshAfter = true,
  ) {
    if (working.current) return;
    const identity = currentUser.current;
    working.current = true;
    setBusy(true);
    try {
      await fn();
      if (identity !== currentUser.current) return false;
      if(message) toast.success(message);
      if (refreshAfter) await currentViewRefresh.current();
      return true;
    } catch (e) {
      if (identity !== currentUser.current) return false;
      toast.error(e instanceof Error ? e.message : "操作失败");
      if (refreshAfter) await currentViewRefresh.current();
      return false;
    } finally {
      working.current = false;
      setBusy(false);
    }
  }
  async function logout() {
    if (await act(() => post("/logout"), "已退出账号", false)) {
      clearSession(); setError(""); signalAccountChange();
    }
  }
  async function startEdit(row: Item) {
    const identity=currentUser.current;
    if(!identity || busy) return;
    const request=++detailRequest.current;
    try {
      const data=await api<import("./Publish").EditableListing>("/items/"+row.item_id+"?editing=true");
      if(identity!==currentUser.current || request!==detailRequest.current) return;
      listingScroll.current=window.scrollY;
      editSource.current=selected;
      closeDetail();setEditingItem(data);
      setPublishParent(filter==="mine"?"我的发布":"首页");setPage("publish");
    } catch(err) {toast.error(err instanceof Error?err.message:"暂时无法编辑商品");}
  }
  function backToListing() {
    const source=editSource.current;
    editSource.current=null;
    restoreListing.current=listingScroll.current;
    setEditingItem(null);
    openScope(publishParent==="我的发布"?"mine":"public");
    if(source) void readItemDetail(source.item_id,source.origin);
  }
  function returnToDraft() {
    scrollTarget.current=draftScroll.current;
    setPage("publish");
  }
  function openPublish() {
    if(page==="publish")return;
    if(page==="rental-publish" || (batchParent==="发布闲置" && ["batch","batch-new","renew"].includes(page))) {returnToDraft();return;}
    editSource.current=null;
    listingScroll.current=page==="market"?window.scrollY:0;setEditingItem(null);
    setPublishParent(page==="market" && filter==="mine"?"我的发布":"首页");
    if (!user) {
      setLoginOpen(true);
      return;
    }
    if (mode === null) {
      void reloadMode().then(() => setPage("publish")).catch(() => setError("暂时连不上集市，请重试。"));
      return;
    }
    setPage("publish");
  }
  function clearFilters() {
    firstPage(); setCity("all"); setPickupDate(""); setCategory(""); setQuery(""); setMaxPrice(""); setIncludeUnpriced(false); setOwnState("全部");
  }
  function showMyListings() {
    clearFilters(); setRenewBatch(null); setPage("market"); setFilter("mine");
  }
  function openRenew(id:number) {
    closeDetail();setBatchParent("我的发布");setRenewBatch(id);setPage("batch");
  }
  const cardsRef=useCardReorder();
  const items = filter === "mine" ? data.items : data.items.filter(i => i.state === 1 || i.state === 2);
  function openScope(scope: "public" | "mine") {
    setPage("market");
    if (scope === filter) return;
    if (scope === "mine") { showMyListings(); return; }
    firstPage();
    const saved = publicCatalog.current;
    setFilter("public"); setCity(saved.city); setCategory(saved.category); setQuery(saved.query);
    setPickupDate(saved.pickupDate); setMaxPrice(saved.maxPrice); setIncludeUnpriced(saved.includeUnpriced);
  }
  const filtered = !!(query.trim() || city !== "all" || category || maxPrice || pickupDate);
  const emptyInventory = filter==="mine" && !filtered && !before && !items.length && !nextBefore && !fetching && !error;
  const [detailOffer, setDetailOffer] = useState<number | null>(null);
  const detailRequest = useRef(0);
  async function openDetail(item: Item, origin: ItemDetail["origin"] = filter === "mine" ? "mine" : "market") {
    if (mode === null) return;
    if (mode === false) {
      const offer = data.outgoing.find(o => o.item_id === item.item_id && [1,5].includes(o.state));
      setSelected({...item, origin}); setDetailOffer(offer?.offer_id ?? null); return;
    }
    await readItemDetail(item.item_id, origin);
  }
  function closeDetail() {
    ++detailRequest.current; setSelected(null); setDetailOffer(null);
    if(mode) setItemLink(null);
  }
  const readItemDetail = useCallback(async (itemId: number, origin?: ItemDetail["origin"]) => {
    const request = ++detailRequest.current;
    const identity = currentUser.current;
    try {
      const fresh = await api<Item & {active_offer_id?: number}>("/items/" + itemId);
      if (identity !== currentUser.current || request !== detailRequest.current) return;
      setSelected({...fresh,origin}); setDetailOffer(fresh.active_offer_id || null); setItemLink(itemId);
    } catch (e) {
      if (identity === currentUser.current && request === detailRequest.current) toast.error(e instanceof Error ? e.message : "商品暂不可用");
    }
  }, []);
  useEffect(()=>{
    if(!checked || !mode) return;
    const followLink=()=>{
      const id=linkedItem(window.location.search);
      if(id && user) void readItemDetail(id);
      else if(id) setLoginOpen(true);
      else {++detailRequest.current; setSelected(null); setDetailOffer(null);}
    };
    if(linkedItem(window.location.search)) followLink();
    window.addEventListener("popstate",followLink);
    return ()=>window.removeEventListener("popstate",followLink);
  },[checked,mode,user,readItemDetail]);
  const selectedMoveId = selected?.move_out ? selected.item_id : 0;
  useEffect(() => {
    if (!selectedMoveId || !user || !mode) return;
    let live=true;
    let timer:ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const fresh=await api<Item & {active_offer_id?:number}>("/items/"+selectedMoveId);
        if(live) {
          setSelected(old=>old?.item_id===selectedMoveId ? {...fresh,origin:old.origin} : old);
          setDetailOffer(fresh.active_offer_id || null);
        }
      } catch(e) {
        if(live && e instanceof ApiError && [403,404].includes(e.status)) {
          ++detailRequest.current; setSelected(null); setDetailOffer(null); setItemLink(null); toast.error(e.message);
        }
      } finally {if(live) timer=setTimeout(poll,2500);}
    }
    timer=setTimeout(poll,2500);
    return ()=>{live=false;clearTimeout(timer);};
  },[selectedMoveId,user,mode]);
  async function unlist(item: Item) {
    const identity = currentUser.current;
    function updateState(state: number, manually_unlisted: boolean) {
      if (identity !== currentUser.current) return;
      setSelected(old => old?.item_id === item.item_id ? { ...old, state, manually_unlisted } : old);
      setData(old => ({ ...old, items: old.items.map(row => row.item_id === item.item_id
        ? { ...row, state, manually_unlisted } : row) }));
    }
    await act(async () => {
      try {
        const result = await post<{state:number}>("/items/" + item.item_id + "/unlist");
        updateState(result.state, true);
      } catch (e) {
        // A reservation may win the race, or the response may be lost after unlisting.
        if (identity === currentUser.current) {
          const fresh = await api<Item>("/items/" + item.item_id).catch(() => null);
          if (fresh) {
            updateState(fresh.state, fresh.manually_unlisted === true);
            if (fresh.state === 4 && fresh.manually_unlisted === true) return;
          }
        }
        throw e;
      }
    }, "商品已下架");
  }
  async function cancelWish(ruleId: number) {
    const identity = currentUser.current;
    await act(async () => {
      try {
        await post("/wishes/" + ruleId + "/cancel");
        if (identity === currentUser.current)
          setData(old => ({...old, wishes:old.wishes.filter(w => w.rule_id !== ruleId)}));
      } finally {
        if (identity === currentUser.current) setWishRevision(rev => rev + 1);
      }
    }, "心愿已取消");
  }
  const activeItem = selected;
  const condition = activeItem && readDisclosure(activeItem.description);
  const openOffer = detailOffer;
  async function openInquiry(item: ItemDetail,quote=false) {
    if (!user) { setLoginOpen(true); return; }
    if (openOffer) { closeDetail(); setConversation({id:openOffer,item,fromItem:true,quote}); return; }
    await act(async () => {
      const result = await post<Offer>("/items/" + item.item_id + "/inquiry");
      closeDetail();
      setConversation({id:result.offer_id,item,fromItem:true,quote});
    }, "");
  }
  function getItem(id: number) {
    return data.items.find(i => i.item_id === id);
  }
  const showTradeClosed = useCallback((tradeId: number, state: number) => {
    setConversation(null);
    setOrder(null);
    setPage("trades");
    if (state === 3) setWishRevision(rev => rev + 1);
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
      <ExchangeRow key={o.offer_id} title={getItem(o.item_id)?.title || "商品 #" + o.item_id}
        price={o.price_cents} tag={o.price_cents ? (incoming ? "收到报价" : "我的报价") : "商品咨询"}
        detail={offerName[o.state]}>
        <button className="small-link" onClick={() => setConversation({id:o.offer_id,item:getItem(o.item_id)})}>
          进入对话
        </button>
        {incoming && o.state === 1 && (
          <button className="text-button" disabled={busy} onClick={() =>
            void act(() => post("/offers/" + o.offer_id + "/reject"), "已拒绝报价")
          }>拒绝报价</button>
        )}
      </ExchangeRow>
    ));
  }
  function tradeRows(trades: Trade[]) {
    return trades.map((t) => {
      return (
        <ExchangeRow key={t.trade_id} title={getItem(t.item_id)?.title || "商品 #" + t.item_id}
          price={t.price_cents} tag={tradeStateName[t.state]} state={t.state}
          detail={user?.user_id === t.seller_id ? "我是卖家" : "我是买家"}>
          {t.state === 4 && t.seller_id === user?.user_id && getItem(t.item_id)?.state === 4 &&
            !getItem(t.item_id)?.manually_unlisted && !getItem(t.item_id)?.move_out?.expired &&
            !trades.some(later => later.item_id === t.item_id && later.trade_id > t.trade_id) && (
              <button className="secondary" disabled={busy} onClick={() =>
                void act(() => post("/trades/" + t.trade_id + "/relist"), "商品已重新上架")
              }>重新上架</button>
            )}
          {mode && <button className="small-link" onClick={()=>{setOrderView("order");setOrder(t);}}>
            {t.state===4?"查看成交记录":"查看订单"}</button>}
          {mode && t.state===3 && <>
            <button className="small-link" onClick={()=>{setOrderView("chat");setOrder(t);}}>
              {t.buyer_id===user?.user_id?"联系卖家":"联系买家"}</button>
            <button className="white-button" onClick={()=>{setOrderView("after");setOrder(t);}}>订单售后</button>
          </>}
          {t.state===2 && <button className="white-button" onClick={()=>setConversation({id:t.offer_id,item:getItem(t.item_id)})}>进入对话</button>}
        </ExchangeRow>
      );
    });
  }
  const inWorkspace = user && (conversation || order);
  const navPage = inWorkspace ? "trades" : ["wanted","batch","renew","batch-new","publish","rental-publish","rentals"].includes(page) ? "market" : page;
  function leaveWorkspace() {
    if (conversation) { ++detailRequest.current; setConversation(null); }
    if (order) setOrder(null);
  }
  function goToTradeList() {
    leaveWorkspace();
    setPage("trades");
  }
  const itemParent = activeItem?.origin ?? (activeItem?.seller_id === user?.user_id ? "mine" : "market");
  function leaveItemForParent() {
    closeDetail();
    if (itemParent === "notices") setNoticesOpen(true);
    else if (itemParent === "market" || itemParent === "mine") openScope(itemParent === "mine" ? "mine" : "public");
  }
  function leaveChatForParent() {
    if (conversation?.fromItem && conversation.item) {
      const {item, id} = conversation;
      leaveWorkspace();
      setSelected(item); setDetailOffer(id);
      if (mode) { setItemLink(item.item_id); void readItemDetail(item.item_id, item.origin); }
    } else if(conversation?.fromNotice){leaveWorkspace();setNoticesOpen(true);}
    else if (conversation?.wantedHistory || conversation?.fromHome) leaveWorkspace();
    else goToTradeList();
  }
  const privateWishes = page === "wishes" && <>
    {fetching && !data.wishes.length && <p role="status">正在读取心愿…</p>}
    <section className="panel personal-wish-list wish-list" aria-label="心愿列表">
      {data.wishes.map((w) => (
        <div className="wish-row" key={w.rule_id}>
          <div>
            <strong>{w.keywords}</strong>
            <span>
              {w.max_price ? "最高 MOP " + money(w.max_price) : "不限价格"}{" "}
              · {w.enabled ? "正在留意" : "已停用"}
            </span>
          </div>
          {mode && <button className="secondary" onClick={() => openWanted({rule_id:w.rule_id,keywords:w.keywords})}>发布求购</button>}
          <button
            className="text-button"
            disabled={busy}
            onClick={() =>
              void act(
                () => post("/wishes/" + w.rule_id, { enabled: !w.enabled }),
                w.enabled ? "已停止后续提醒" : "已开启到货提醒",
              )
            }
          >
            {w.enabled ? "停止订阅" : "重新启用"}
          </button>
          {mode && <ConfirmAction label="取消心愿" confirmLabel="确认取消心愿" busy={busy}
            question={`取消“${w.keywords}”并停止提醒？只想暂停，可以点「停止订阅」。`}
            onConfirm={() => void cancelWish(w.rule_id)}/>}
        </div>
      ))}
      {!fetching && !error && !data.wishes.length && (
        <div className="empty"><h3>{mode ? "还没有私人心愿" : "还没有心愿"}</h3><p>在集市搜索想找的物品，再点「有新货提醒我」。</p>
          <button className="text-button" onClick={() => openScope("public")}>去逛集市 →</button></div>
      )}
    </section>
  </>;
  const marketParent = <ParentLink label="首页" onClick={() => openScope("public")}/>;
  const catalogCount = user && page === "market"
    ? <span className="catalog-count" aria-label={"本页 " + items.length + " 件"}>{items.length} 件</span> : null;
  const catalogNav = <div className="bar"><div className="region" role="group" aria-label="集市内容">
    <button aria-pressed={filter === "public"} onClick={() => openScope("public")}>集市闲置</button>
    {mode && <button aria-pressed={false} onClick={() => user ? setPage("rentals") : setLoginOpen(true)}>借／租</button>}
    {mode && <button aria-pressed={false} onClick={() => openWanted()}>同学在找</button>}
  </div><button className="small-link" onClick={() => user ? openScope("mine") : requestLogin("mine")}>我的发布</button></div>;
  function leavePanels() {
    if(selected) closeDetail();
    setNoticesOpen(false); setAccountOpen(false); setLoginOpen(false);
    leaveWorkspace();
  }
  const testBanner=testMode&&<div className="test-banner"><strong>测试环境</strong>使用模拟邮箱，测试数据与正式账号分开保存。{user&&<span> · {user.username}</span>}</div>;
  const staffPortal=new URLSearchParams(window.location.search).get("portal")==="staff";
  if(staffPortal || user?.can_review) return <div className="campus-site">
    {testBanner}<header className="mast"><strong>MUST 校园集市</strong><span>审核后台</span>{user && <button className="white-button" onClick={()=>void logout()}>退出{user.can_review?"管理":"学生"}账号</button>}</header>
    <main className="screen">{user?.can_review?<SupportCases key={user.user_id} userId={user.user_id}/>:user?<section className="account-paper"><h1>管理员登录</h1><p>请先退出当前学生账号。</p></section>:
      <section className="account-paper"><header><h1>管理员登录</h1><img src={footerMark} alt=""/></header>
      {checked && mode===false?<p>当前服务未启用管理员登录。</p>:<AuthForm key={String(mode)+String(testMode)} staff testMode={testMode} mode={mode} reloadMode={reloadMode} onSuccess={u=>{enter(u);signalAccountChange();}} onBusy={setLoading}/>}
      <p className="meta">仅限已获授权的管理账号。</p><a className="small-link" href="./">返回首页</a></section>}</main><MarketFooter/></div>;
  const siteHeader = <>{testBanner}<header className="mast">
    <button className="wordmark" aria-label="校园集市首页" onClick={()=>{leavePanels(); openScope("public");}}><MarketMark/>MUST<span>.</span></button>
    {user && <><nav aria-label="主导航">
      <button aria-current={!loginOpen&&!accountOpen&&!noticesOpen&&navPage==="market"?"page":undefined} onClick={()=>{leavePanels();openScope("public");}}>校园集市</button>
      <button aria-current={!loginOpen&&!accountOpen&&!noticesOpen&&navPage==="trades"?"page":undefined} onClick={()=>{leavePanels(); if(user)setPage("trades");else setLoginOpen(true);}}>我的交易</button>
      <button aria-current={!loginOpen&&!accountOpen&&!noticesOpen&&navPage==="wishes"?"page":undefined} onClick={()=>{leavePanels(); if(user){setWishSeed(null);setPage("wishes");}else requestLogin("wishes");}}>我的心愿</button>
    </nav>
    <button className={"bell"+(totalNotices>0?" has-pending":"")} aria-label={"通知"+(totalNotices?"，"+totalNotices+"条提醒":"")}
      onClick={()=>{leavePanels(); if(user){setNoticeCase(null);setNoticesOpen(true);}else setLoginOpen(true);}}><Bell aria-hidden="true" size={18}/></button></>}
    <button className="account-nav" aria-label={user?"账户菜单":"登录"} onClick={()=>{leavePanels();if(user)setAccountOpen(true);else setLoginOpen(true);}}>{user?<><span className="hello">你好，</span>{user.username}</>:"登录 / 注册"}</button>
    {user && !["publish","rental-publish","batch","batch-new","renew"].includes(page) && <button className="white-button" aria-label="发布闲置" onClick={()=>{leavePanels();openPublish();}}>＋ 发布闲置</button>}
  </header></>;
  return (
    <PhotoDraftAvailable.Provider value={visionEnabled}>
    <div className="campus-site">
      <Toaster position="bottom-center" richColors closeButton />
      {!inWorkspace && siteHeader}
      <main className="screen">
        {user && mode === true && <WishPrompts key={user.user_id} revision={wishRevision} onExpired={expireWanted}/>}
        {mode && user && page === "market" && filter === "public" && reminders.length>0 && <aside className="move-notice">
          <span>有 {reminders.length} 批出清物品的取件时段已过。</span>
          <button className="text-button" onClick={showMyListings}>查看待更新批次</button>
        </aside>}
        {error && (
          <div className="error-banner" role="alert">
            {error}
            <button
              onClick={() => mode === null ? void reloadMode().then(() => setError("")).catch(() => setError("暂时连不上集市，请重试。")) : user ? void refresh() : setLoginOpen(true)}
            >
              {user || mode === null ? "重试" : "重新登录"}
            </button>
          </div>
        )}
        {((page === "wishes" && !mode) || page === "trades" || (page === "market" && filter === "mine")) && !inWorkspace && marketParent}
        {user && mode!==null && (page==="publish" || page==="rental-publish" || (batchParent==="发布闲置" && ["batch","renew","batch-new"].includes(page))) && <div style={{display:page==="publish"?"contents":"none"}}>
          <Publish
            key={user.user_id+"-"+(editingItem?.item_id??"new")}
            editing={editingItem ?? undefined}
            testMode={testMode}
            durable={mode === true}
            onOpenRental={mode && !editingItem ? ()=>{draftScroll.current=window.scrollY;setPage("rental-publish");} : undefined}
            onOpenMove={mode && !editingItem ? ()=>{draftScroll.current=window.scrollY;setBatchParent("发布闲置");setRenewBatch(null);setPage("batch");} : undefined}
            userId={user.user_id}
            onExpired={() => { clearSession(); setLoginOpen(true); }}
            parentLabel={publishParent}
            onCancel={backToListing}
            onPublished={(item) => {
              if(editingItem) {backToListing();return;}
              if(item) setData(old => ({ ...old, items: [item,...old.items.filter(i => i.item_id !== item.item_id)] }));
              showMyListings(); setOwnState("在售");
            }}
          />
        </div>}
        {page === "wanted" && user && mode ? <Wanted key={user.user_id+"-"+wantedEntry.sequence} userId={user.user_id} parentLink={marketParent}
          fromWishes={wantedEntry.fromWishes} fromHome={wantedEntry.fromHome} onHome={()=>openScope("public")} initialId={wantedEntry.postId} navigation={null} wish={wantedEntry.wish} onBackToWishes={() => {setWishSeed(null);setPage("wishes");}} onExpired={expireWanted} onOpenChat={openWantedChat} onViewItem={id => void readItemDetail(id,"wanted")}/> :
          page === "wishes" && user ? <>
            {mode ? <WishBook key={user.user_id} userId={user.user_id} onPending={()=>openWanted()} seed={wishSeed} backToSource={()=>{setWishSeed(null);openScope("public");}} back={()=>{setWishSeed(null);openScope("public");}} onPublic={id=>openWanted(null,id)} onExpired={expireWanted}/> : <>
                <CampusHeading masthead className="exchange-heading"><h1>我的心愿</h1></CampusHeading>{privateWishes}
              </>}
          </> :
          (page==="batch" || page==="renew") && user && mode ? <BatchDetails key={page} userId={user.user_id} editing={page==="renew"} selectedId={renewBatch}
            parent={page==="renew"?"搬离出清":batchParent} onBack={()=>page==="renew"?setPage("batch"):batchParent==="我的发布"?openScope("mine"):returnToDraft()}
            onSelect={setRenewBatch} onEdit={id=>{setRenewBatch(id);setPage("renew");}} onCreate={()=>setPage("batch-new")} onItem={id=>void readItemDetail(id,"batch")}
            onSuccess={r=>{setRenewBatch(r.batch_id);setPage("batch");toast.success("取件时段已更新");}}/> :
          page==="batch-new" && user && mode ? <BatchForm userId={user.user_id} onCancel={()=>setPage("batch")} onSuccess={r=>{setRenewBatch(r.batch_id);setPage("batch");}}/> :
          page==="rental-publish" && user && mode ? <RentalPublish onBack={returnToDraft} onPublished={()=>setPage("rentals")}/> :
          page==="rentals" && user && mode ? <RentalMarket userId={user.user_id} onBack={()=>openScope("public")} onOrder={id=>{setRentalOrder(id);setPage("trades");}}/> :
          page==="publish" ? null : page === "trades" && user ? (
          <>
            <div className="bar trades-heading"><CampusHeading><h1>我的交易</h1></CampusHeading>
              <button className="small-link" onClick={()=>void refresh()} aria-label="刷新交易"><RefreshCw size={16}/></button>
            </div>
            {data.trades.some(t=>t.state===2) && <section className="pane"><h2>待交接</h2>{tradeRows(data.trades.filter(t=>t.state===2))}</section>}
            {mode && <RentalOrders key={user.user_id} userId={user.user_id} selected={rentalOrder} onPresence={setHasRentals}/>}
            {[true,false].map(received=>{
              const offers=received?incomingOffers:outgoingOffers;
              if(!offers.length)return null;
              return <section className="pane content-gap" key={String(received)}><h2>{received?"收到的咨询与报价":"发出的咨询与报价"}</h2>
                {offerRows(offers,received)}</section>;
            })}
            {!fetching && !data.trades.length && !incomingOffers.length && !outgoingOffers.length && !hasRentals &&
              <section className="pane"><h2>还没有交易</h2><p className="meta">和同学的咨询、报价和订单会出现在这里。</p>
              <button className="small-link" onClick={()=>openScope("public")}>去逛集市</button></section>}
            {data.trades.some(t=>t.state!==2) && <section className="pane content-gap"><h2>历史交易</h2>{tradeRows(data.trades.filter(t=>t.state!==2))}</section>}
          </>
        ) : (
          <>
            {filter==="mine" ? <CampusHeading><h1>我的发布</h1></CampusHeading> :
              <MarketLanding key={user?.user_id??"guest"} account={user?.user_id} campus={!!mode}
                onTrades={()=>user ? setPage("trades") : setLoginOpen(true)} onChat={(id,item)=>setConversation({id,item,fromHome:true})}
                onWishes={()=>{setWishSeed(null);if(user)setPage("wishes");else requestLogin("wishes");}} onList={()=>openWanted()} onPost={id=>openWanted(null,id)}/>}
            <div className="catalog-layout">
              {user && !emptyInventory && <aside className="controls" aria-label="商品筛选">
                {filter==="mine" ? <div className="region" role="group" aria-label="发布状态">
                  {["全部","在售","已预留","已下架","已售出"].map(label=><button key={label} aria-pressed={ownState===label} onClick={()=>setOwnState(label)}>{label}</button>)}</div>
                : mode && <div className="region" role="group" aria-label="物品所在地">
                  {(["all", "macau_campus", "macau_offcampus", "zhuhai"] as const).map(value =>
                    <button key={value} aria-pressed={city===value} onClick={()=>{firstPage();setCity(value);}}>
                      {value==="all"?"全部":cityLabel(value)}</button>)}</div>}
                <div className="search-tools">
                  <input data-search aria-label="搜索物品" maxLength={60} placeholder={filter==="mine"?"搜索我的发布…":"搜索闲置物品"}
                    value={query} onChange={e=>{firstPage();setQuery(e.target.value);}}/>
                {query.trim() && <span className="search-summary">
                  <span aria-live="polite">{catalogCount}</span>
                  {filter === "public" && (items.length>0 || !mode) && <SearchWishButton key={user?.user_id ?? "guest"} keywords={query.trim()}
                    budget={priceLimit} signedIn={!!user} mode={mode} onLogin={() => setLoginOpen(true)} onExpired={expireWanted}/>}
                </span>}
                {filtered && <button className="small-link clear-filters" onClick={clearFilters}>清空筛选</button>}
                {(mode || filter === "public") && <details className="extra-filters">
                  <summary><Filter size={20} />更多筛选
                    {(city === "macau" || (filter==="mine" && city!=="all") || (filter === "public" && (maxPrice || pickupDate || (mode && category)))) && <span className="filter-applied">已应用</span>}
                  </summary>
                  <div className="filter-fields">
                    {mode && filter==="mine" && <label className="field">物品所在地
                      <select value={city} onChange={e=>{firstPage();setCity(e.target.value as City);}}>
                        <option value="all">全部区域</option>
                        {(["macau","macau_campus","macau_offcampus","zhuhai"] as const).map(area=><option key={area} value={area}>{cityLabel(area)}</option>)}
                      </select>
                    </label>}
                    {mode && filter==="public" && <div className="field"><span>校内和校外</span>
                      <button className="region-chip" aria-pressed={city === "macau"}
                        onClick={() => { firstPage(); setCity(city==="macau"?"all":"macau"); }}>澳门</button>
                    </div>}
                    {mode && filter==="public" && <label className="field">品类
                      <select aria-label="品类" value={category} onChange={e=>{firstPage();setCategory(e.target.value as ItemCategory | "");}}>
                        <option value="">全部品类</option>
                        {Object.entries(categoryLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                      </select>
                    </label>}
                    {mode && filter==="public" && <label className="field">可取日期
                      <input type="date" value={pickupDate} onChange={e=>{firstPage();setPickupDate(e.target.value);}}/>
                    </label>}
                    {filter === "public" && <>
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
                            onChange={(e) => { firstPage(); setMaxPrice(e.target.value); }}
                          />
                        </div>
                        {priceLimit !== null && priceLimit > 0 && <label>
                          <input type="checkbox" checked={includeUnpriced} onChange={e => { firstPage(); setIncludeUnpriced(e.target.checked); }} /> 也看未标价商品
                        </label>}
                        {priceLimit === null && (
                          <p className="error">请输入有效的最高价格</p>
                        )}
                      </div>
                    </>}
                  </div>
                </details>}
                </div>
              </aside>}
              <section className="catalogue" aria-label="商品列表">
                {user && filter==="public" && catalogNav}
                {mode && filter==="mine" && Array.from(new Set([...reminders,...items.flatMap(i=>i.state===1 && i.move_out?.expired?[i.move_out.batch_id]:[])])).map(id=>
                  <div className="move-notice" key={id}><span>批次 #{id} · 取件时段已过</span>
                    <button className="secondary" onClick={()=>openRenew(id)}>更新批次 #{id}</button></div>)}
                {hasNewItems && (
                  <button
                    className="new-items"
                    onClick={() => void refresh()}
                  >
                    有新上架的商品，点击查看
                  </button>
                )}
                {!user ? (
                  <div className="welcome">
                    <div>
                      <h3>登录后就能逛集市</h3>
                      <p>和同学买卖闲置{mode && "、借用物品"}，或留下心愿等到货。</p>
                    </div>
                    <button
                      className="primary"
                      onClick={() => setLoginOpen(true)}
                    >
                      登录逛逛
                    </button>
                  </div>
                ) : (
                  <div ref={cardsRef} className="goods product-grid">
                    {filter==="mine" ? ["在售","已预留","已下架","已售出"].filter(label=>ownState==="全部"||label===ownState).map(label=>{
                      const rows=items.filter(i=>({1:"在售",2:"已预留",3:"已售出",4:"已下架"}[i.state]===label));
                      return rows.length>0 && <section className="inventory-section" key={label}>
                        {ownState==="全部" && <h2>{label} · {rows.length}</h2>}
                        <div className="goods">{rows.map(i=><MarketTile key={i.item_id} item={i} own edit={mode && i.state===1 && !i.move_out?.expired ? ()=>void startEdit(i):undefined} open={()=>void openDetail(i)}/>)}</div></section>;
                    }) : items.map(i=><MarketTile key={i.item_id} item={i} open={()=>void openDetail(i)}/>)}
                  </div>
                )}
                {user && (history.length > 0 || nextBefore > 0) && <div className="catalog-pages" aria-label="商品翻页">
                  <button className="secondary" disabled={!history.length || fetching} onClick={() => {
                    setBefore(history[history.length-1]); setHistory(history.slice(0,-1));
                  }}>上一页</button>
                  <span>第 {history.length+1} 页</span>
                  <button className="secondary" disabled={!nextBefore || fetching} onClick={() => {
                    setHistory([...history,before]); setBefore(nextBefore);
                  }}>下一页</button>
                </div>}
                {user && fetching && !items.length && <p role="status">正在读取商品…</p>}
                {user && !fetching && filter==="mine" && ownState!=="全部" && items.length>0 && !items.some(i=>({1:"在售",2:"已预留",3:"已售出",4:"已下架"}[i.state]===ownState)) &&
                  <p className="meta">本页暂无{ownState}商品。<button className="small-link" onClick={()=>setOwnState("全部")}>查看全部</button></p>}
                {user && !error && !fetching && !hasNewItems && !items.length && (
                  mode && filter==="public" && query.trim() ? <div className="search-empty"><h3>暂时没有找到「{query.trim()}」</h3>
                    <p>加入心愿只提醒你。公开求购会让同学看到你的需求。</p>
                    <div className="actions"><button className="white-button" onClick={()=>startWish(false,query.trim())}>加入心愿</button>
                    <button className="white-button" onClick={()=>startWish(true,query.trim())}>发布公开求购</button></div></div> : filtered ?
                    <Empty title="暂时没有符合条件的物品" detail="换个关键词，或清空筛选查看全部。"/> :
                    filter==="mine" ? <div className="pane content-gap">
                      <h2>还没有发布过闲置</h2>
                      <button className="white-button" onClick={openPublish}>发布第一件闲置</button>
                    </div> : <Empty title="暂无集市闲置" detail="搜一下想找的物品，可以留下到货提醒。"/>
                )}
              </section>
            </div>
          </>
        )}
      </main>
      <MarketFooter />
      <Modal title="我的账号" open={!!user && accountOpen} onOpenChange={setAccountOpen} header={siteHeader}
        parentLink={<ParentLink label="首页" onClick={()=>{leavePanels();openScope("public");}}/>} account>
        {mode && user ? <NicknameSettings name={user.username} onChange={username=>{
          if(currentUser.current?.user_id!==user.user_id)return;
          const updated={...user,username};currentUser.current=updated;setUser(updated);
        }}/> : <span className="mint-tag">{user?.username}</span>}

        {mode&&user&&<PasswordSettings key={user.user_id}/>}
        <button className="white-button" disabled={busy} onClick={()=>{setAccountOpen(false);void logout();}}>退出登录</button>
      </Modal>
      <Modal header={siteHeader} account
        open={loginOpen}
        onOpenChange={open => { if (!loading) { if (!open) afterLogin.current = null; setLoginOpen(open); } }}
        title="校园集市账号"
        parentLink={<ParentLink label="首页" disabled={loading} onClick={() => { afterLogin.current = null; setLoginOpen(false); openScope("public"); }}/>}
      >
        <AuthForm key={String(mode)+String(testMode)} testMode={testMode} mode={mode} reloadMode={reloadMode} onSuccess={u => { enter(u); signalAccountChange(); }} onBusy={setLoading}/>{mode && <a className="small-link" href="?portal=staff">管理员登录</a>}
      </Modal>
      <Modal header={siteHeader}
        open={!!activeItem}
        onOpenChange={(v) => !v && closeDetail()}
        title={activeItem?.title || "商品详情"}
        parentLink={activeItem && <ParentLink label={{market:"首页",mine:"我的发布",notices:"通知",wanted:"求购详情",batch:"搬离出清"}[itemParent]} onClick={leaveItemForParent}/>}
        description={activeItem ? cityLabel(activeItem.city) : undefined}
      >
        {activeItem && (
          <div className="pair">
            <section className="pane detail-images">
              {activeItem.images.length ? (
                activeItem.images.map((ref, index) => (
                  <div key={ref}><DetailPhoto mediaRef={ref} title={activeItem.title}
                    label={`查看${activeItem.title}的第${index+1}张大图`} onOpen={()=>{
                      setSelected(null);setViewer({item:activeItem,index,returnToDetail:true});
                    }}/>
                  {mode && <MediaVerification mediaRef={ref} owner={user?.user_id===activeItem.seller_id}/>}</div>
                ))
              ) : (
                <ProductImage item={activeItem} className="full-photo"/>
              )}
            </section>
            <section className="pane"><h2>物品信息</h2>
              <span className="mint-tag">{itemStatusLabel(activeItem)}</span>
              <div className="readout">
                {priceLabel(activeItem)}
              </div>
              {activeItem.images.length > 0 && activeItem.seller_id !== user?.user_id &&
                <p className="meta">AI 检测能力有限，见面时请核对实物和成色。</p>}
              <dl className="details">{mode && <><dt>所在地</dt><dd>{cityLabel(activeItem.city)}</dd></>}
                <dt>使用情况</dt><dd>{condition?.description||"卖家暂未填写描述。"}</dd>{condition && <><dt>瑕疵声明</dt><dd>{disclosureLabels[condition.disclosure]}</dd></>}</dl>
              {activeItem.category && <p>品类 · {categoryLabels[activeItem.category]}</p>}
              {activeItem.move_out && <PublicSchedule move={activeItem.move_out} state={activeItem.state}/>}
            {activeItem.seller_id === user?.user_id ? (
              <>
                <p className="muted">
                  {activeItem.state === 4 ? "这件物品已下架，同学无法发起新交易。" :
                    activeItem.state === 3 ? "这件物品已售出，可在“我的交易”查看交易记录。" :
                    activeItem.state === 2 ? "这件物品已预留，可在“我的交易”查看交接进度。" :
                    "这是你的发布。收到的报价会出现在“我的交易”。"}
                </p>
                {mode && activeItem.state===1 && activeItem.move_out?.expired && <button className="secondary"
                  onClick={()=>openRenew(activeItem.move_out!.batch_id)}>更新批次 #{activeItem.move_out.batch_id}</button>}
                {mode && activeItem.state === 1 && !activeItem.move_out?.expired && <button className="white-button" disabled={busy} onClick={()=>void startEdit(activeItem)}>编辑商品</button>}
                {mode && activeItem.state === 1 && <ConfirmAction key={activeItem.item_id}
                  label="下架商品" confirmLabel="确认下架" busy={busy}
                  question={`下架“${activeItem.title}”后，同学将无法在集市找到它或发起新交易。确认下架吗？`}
                  onConfirm={() => void unlist(activeItem)}/>}
              </>
            ) : activeItem.state === 1 ? (
              <div className="actions">
                <MoveInquiryButton expired={Boolean(activeItem.move_out?.expired)} existing={!!openOffer} busy={busy} onOpen={()=>void openInquiry(activeItem)}/>
                {!activeItem.move_out?.expired && <button className="white-button" disabled={busy} onClick={()=>void openInquiry(activeItem,true)}>提出报价</button>}
              </div>
            ) : (
              <p className="muted">这件物品暂时不能报价，可以看看其他闲置。</p>
            )}
            {mode && user && activeItem.seller_id !== user.user_id && [1,2].includes(activeItem.state) && <details className="report-options"><summary>举报</summary><IncidentPanel initialFiling key={user.user_id+"-"+activeItem.item_id} userId={user.user_id} scope={{item_id:activeItem.item_id}}/></details>}
            </section>
          </div>
        )}
      </Modal>
      <Modal header={siteHeader}
        open={noticesOpen}
        onOpenChange={setNoticesOpen}
        title="通知"
        parentLink={<ParentLink label="首页" onClick={() => { setNoticesOpen(false); openScope("public"); }}/>}
      >
        {noticeCase && user && <><button className="back-btn" onClick={()=>setNoticeCase(null)}>‹ 返回通知</button><IncidentDetail key={noticeCase} id={noticeCase} userId={user.user_id}/></>}
        {!noticeCase && <div className="group-stack">{[false,true].map(done=>{
          const rows=data.notices.filter(n=>!!n.closed===done);
          const cases=caseNotes.filter(n=>!!n.read_at===done),exchanges=exchangeNotes.filter(n=>!!n.closed===done);
          const count=rows.length+cases.length+exchanges.length;
          return <section key={String(done)} className="pane grouped-list"><header><h2>{done?"已处理":"待处理"}</h2><span className="group-total">{count}</span></header>
            {cases.map(n=><article key={"c"+n.event_id} className="row"><h3>{!done && <span className="red-dot"/>} {caseEventLabels[n.kind]||n.kind}</h3><p className="meta">案件 #{n.case_id}</p><div className="actions"><button className="small-link" onClick={()=>setNoticeCase(n.case_id)}>查看详情</button>{!done && <button className="small-link" disabled={busy} onClick={()=>void act(async()=>{await post("/case-notices/"+n.event_id+"/read");reloadNotices(i=>i+1);},"已标记为已处理")}>标记已处理</button>}</div></article>)}
            {exchanges.map(n=><article key={"e"+n.id} className="row"><h3>{!done && <span className="red-dot"/>} {n.kind===3?n.title+"已为买家预留":(n.kind===1?"卖家":"买家")+"已确认报价"}</h3><p className="meta">{n.title} · MOP {amountText(n.price)}</p><div className="actions"><button className="small-link" onClick={()=>void openNoticeThread(n)}>查看详情</button>{!done && <button className="small-link" disabled={busy} onClick={()=>void act(async()=>{await post("/exchange-notices/"+n.id+"/close");reloadNotices(i=>i+1);},"已标记为已处理")}>标记已处理</button>}</div></article>)}
            {rows.map(n=>{const item=getItem(n.item_id);return <article key={n.notification_id} className="row">
              <h3>{!done && <span className="red-dot"/>} {item?.title || "你想找的东西有人卖了"}</h3>
              {item && <p className="meta">{priceLabel(item)} · {itemStatusLabel(item)}</p>}
              <div className="actions"><button className="small-link" onClick={()=>{setNoticesOpen(false);void readItemDetail(n.item_id,"notices");}}>查看详情</button>
                {!done && <button className="small-link" disabled={busy} onClick={()=>void act(()=>post("/notices/"+n.notification_id+"/close"),"已标记为已处理")}>标记已处理</button>}
              </div></article>;})}
            {!count && <p className="meta">{done?"已处理的通知会保留在这里。":"当前没有待处理通知。"}</p>}
          </section>;})}</div>}
      </Modal>
      {user && order && <TradeWorkspace header={siteHeader} title={orderView==="resale"?"转卖发布":orderView==="after"?"交易反馈":orderView==="report"?"提交举报":orderView==="chat"?getItem(order.item_id)?.title||"交易对话":"订单与取件"}
        role={getItem(order.item_id)?.title||"订单 #"+order.trade_id} parentLabel={orderView==="order"?"我的交易":"订单与取件"} onUp={()=>orderView==="order"?goToTradeList():setOrderView("order")} onClose={leaveWorkspace}>
        <OrderDetails view={orderView} onView={setOrderView} key={order.trade_id} trade={order} userId={user.user_id} onChange={refresh} onTradeClosed={showTradeClosed}
          onExpired={expireWanted} onResaleItem={item => { leaveWorkspace(); openScope("mine"); void openDetail(item, "mine"); }}/>
      </TradeWorkspace>}
      {user && conversation !== null && (
        <TradeWorkspace header={siteHeader} onClose={leaveWorkspace} onUp={leaveChatForParent}
          parentLabel={conversation.fromNotice?"通知":conversation.fromHome ? "首页" : conversation.fromItem ? "商品详情" : conversation.wantedHistory ? "求购详情" : "我的交易"}
          role={conversation.item && ("本单你是" + (conversation.item.seller_id === user.user_id ? "卖家" : "买家"))}
          title={conversation.item?.title || "交接对话"}>
          <DealConversation key={user.user_id + "-" + conversation.id} offerId={conversation.id}
            initialQuote={conversation.quote} roleInTitle={!!conversation.item} campus={mode === true} item={conversation.item} wantedHistory={conversation.wantedHistory}
            userId={user.user_id} onChange={refresh} onTradeClosed={showTradeClosed} />
        </TradeWorkspace>
      )}
      {mode && user && <MoveRecovery key={user.user_id} userId={user.user_id} onExpired={expireWanted}
        onRecover={(receipt,path)=>{
          if (path.startsWith("/move-batches")) showMyListings();
          toast.success(receipt.trade_id ? "已核对订单 #"+receipt.trade_id : "已核对出清操作");
          void currentViewRefresh.current();
        }}/>}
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
    </div>
    </PhotoDraftAvailable.Provider>
  );
}
