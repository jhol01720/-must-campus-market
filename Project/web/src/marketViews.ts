import { api } from "./api";
import type { Item, Market } from "./api";

export const publicationAreas = ["zhuhai", "macau_campus", "macau_offcampus"] as const;
export type ItemCity = "macau" | (typeof publicationAreas)[number];
export type City = "all" | ItemCity;
const labels = new Map<string, string>([
  ["macau", "澳门"], ["zhuhai", "珠海"], ["macau_campus", "澳门校内"], ["macau_offcampus", "澳门校外"],
]);
export const cityLabel = (city?: string | null) => labels.get(city ?? "") ?? "地点待补";
export const categoryLabels = { book: "教材文具", digital: "数码配件", electric: "宿舍电器", daily: "生活用品", clothing: "服饰鞋包", sports: "运动出行", hobby: "兴趣娱乐", other: "其他" } as const;
export type ItemCategory = keyof typeof categoryLabels;
const categoryHints: [ItemCategory, RegExp][] = [
  ["book", /教材|課本|课本|教科书|文具|铅笔|笔记本纸/],
  ["digital", /耳机|耳機|键盘|鼠标|平板|数码|充电器|数据线|手机壳/],
  ["electric", /台灯|臺燈|阅读灯|吹风机|电扇|风扇|电饭煲|电水壶/],
  ["daily", /马克杯|水杯|衣架|收纳箱|床单|抱枕/],
  ["clothing", /背包|书包|手提包|外套|卫衣|衬衫|运动鞋/],
  ["sports", /球拍|羽毛球|篮球|足球|自行车|滑板|瑜伽垫/],
  ["hobby", /吉他|乐高|桌游|拼图|手办/],
];
export function suggestedCategory(title: string) {
  const matches=categoryHints.filter(([,pattern])=>pattern.test(title));
  return matches.length===1 ? matches[0][0] : undefined;
}
export function readCatalogPreferences() {
  const defaults = { city: "all" as City, category: "" as ItemCategory | "", query: "", maxPrice: "", includeUnpriced: false };
  try {
    const saved = JSON.parse(sessionStorage.getItem("mcm.catalog-filters") ?? "null");
    if (!saved) return defaults;
    return {
      city: (labels.has(saved.city) ? saved.city : "all") as City,
      category: (Object.hasOwn(categoryLabels, saved.category) ? saved.category : "") as ItemCategory | "",
      query: typeof saved.query === "string" ? saved.query : "",
      maxPrice: typeof saved.maxPrice === "string" ? saved.maxPrice : "",
      includeUnpriced: saved.includeUnpriced === true,
    };
  } catch { return defaults; }
}
export type CatalogFilters = {
  city: City;
  scope: "public" | "available" | "mine";
  before: number;
  query: string;
  maxPrice: number;
  includeUnpriced?: boolean;
  pickupDate?: string;
  category?: ItemCategory | "";
};
type CatalogPage = {
  items: Item[];
  next_before: number;
  notice_count?: number;
  courseOffers?: Market["outgoing"];
};
export type ExchangeView = Pick<
  Market,
  "items" | "incoming" | "outgoing" | "trades"
> & { notice_count?: number };
export type InboxView = Pick<Market, "items" | "notices" | "wishes">;
export function studentLoginMode(health: { student_login?: unknown }): boolean {
  if (typeof health.student_login !== "boolean")
    throw new Error("暂时无法确认登录方式，请重试。");
  return health.student_login;
}
export function linkedItem(search:string):number|null {
  const values=new URLSearchParams(search).getAll("item");
  if(values.length!==1 || !/^[1-9]\d*$/.test(values[0])) return null;
  const id=Number(values[0]);
  return id<=0xffffffff ? id : null;
}
export function setItemLink(id:number|null) {
  const url=new URL(window.location.href);
  if(id===null) url.searchParams.delete("item");
  else url.searchParams.set("item",String(id));
  if(url.href!==window.location.href) window.history.replaceState(window.history.state,"",url);
}
export function catalogPath(f: CatalogFilters) {
  const params = new URLSearchParams({
    city: f.city,
    scope: f.scope,
    before: String(f.before),
    limit: "8",
    q: f.query.trim(),
    max_price: String(f.maxPrice),
  });
  if (f.category) params.set("category", f.category);
  if (f.pickupDate) params.set("pickup_date", f.pickupDate);
  if (f.includeUnpriced) params.set("include_unpriced", "true");
  return "/catalog?" + params;
}
async function readView<T>(
  path: string,
  studentLogin: boolean,
  fallback: (market: Market) => T,
): Promise<T> {
  return studentLogin === false
    ? fallback(await api<Market>("/market?pricing=all"))
    : api<T>(path);
}
export function readCatalog(
  f: CatalogFilters,
  userId: number,
  studentLogin: boolean,
) {
  return readView<CatalogPage>(catalogPath(f), studentLogin, (market) => {
    const words = f.query.toLowerCase().trim().split(/\s+/);
    const matches = market.items
      .filter(
        (i) =>
          (f.scope === "mine" ? i.seller_id === userId :
            i.state === 1 || (f.scope === "public" && i.state === 2)) &&
          (f.city === "all" || f.city === i.city ||
            (f.city === "macau" && (i.city === "macau_campus" || i.city === "macau_offcampus"))) &&
          (!f.before || i.item_id < f.before) &&
          (!f.maxPrice || (i.price_cents === null ? f.includeUnpriced : i.price_cents <= f.maxPrice)) &&
          words.every((word) =>
            (i.title + " " + i.description).toLowerCase().includes(word),
          ),
      )
      .sort((a, b) => b.item_id - a.item_id);
    return {
      items: matches.slice(0, 8),
      next_before: matches.length > 8 ? matches[7].item_id : 0,
      courseOffers: market.outgoing,
      notice_count: market.notices?.length,
    };
  });
}
export const readExchanges = (mode: boolean) =>
  readView<ExchangeView>("/exchanges", mode, (m) => m);
export const readInbox = (mode: boolean) =>
  readView<InboxView>("/inbox", mode, (m) => m);
export function conversationAccess(offer: number, trade: number) {
  return {
    canSend: trade !== 4 && ![3, 4].includes(offer),
    canNegotiate: !trade && [1, 5].includes(offer),
  };
}
