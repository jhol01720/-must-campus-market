import { useEffect, useState } from "react";
import { api } from "./api";
import type { Item } from "./api";
import { priceLabel, amountText } from "./pricing";
import { cityLabel } from "./marketViews";
import { ProductImage, itemStatusLabel } from "./ProductCard";
import { disclosureLabels, readDisclosure } from "./disclosure";
import type { WantedPost } from "./wantedData";
import titleArt from "./assets/market-title.webp";
import school from "./assets/campus-masthead.webp";

type HomeSummary = {
  handover: {id: number; item: Item; price_cents: number} | null;
  seeking: number;
  posts: WantedPost[];
};
export function WantedTicker({posts, onList, onPost}: {
  posts: WantedPost[]; onList: () => void; onPost: (id:number) => void;
}) {
  if (!posts.length) return null;
  return <div className="ticker">
    <button className="tick-title" onClick={onList}>同学在找</button>
    <div className="tick-cut"><div className="track">
      {[false,true].map(clone => <div key={String(clone)} className="tick-group" aria-hidden={clone || undefined}>
        {posts.map(post => <button key={post.id} className="ticker-entry" tabIndex={clone ? -1 : 0}
          onClick={() => onPost(post.id)}>{post.city ? cityLabel(post.city) : post.area === "both" ? "两地皆可" : post.area === "macau" ? "澳门" : post.area === "zhuhai" ? "珠海" : "地区不限"} · {post.title}</button>)}
      </div>)}
    </div></div>
  </div>;
}
export function MarketLanding({account, campus, onTrades, onChat, onWishes, onList, onPost}:{
  account?:number; campus:boolean; onTrades:()=>void; onChat:(id:number,item:Item)=>void; onWishes:()=>void;
  onList:()=>void; onPost:(id:number)=>void;
}) {
  const [summary,setSummary]=useState<HomeSummary|null>(null);
  useEffect(()=>{
    if(!account || !campus) return;
    let live=true;
    async function load(){
      try {
        const home=await api<HomeSummary>("/home-summary");
        if(live) setSummary(home);
      } catch { /* The shortcuts still open their full lists when the summary is unavailable. */ }
    }
    void load();
    const timer=window.setInterval(load,30000);
    return ()=>{live=false;window.clearInterval(timer);};
  },[account,campus]);
  const handover=summary?.handover;
  return <><div className="hero-grid">
    <section className="hero"><h1><img className="title-art" src={titleArt} alt="校园闲置，接着用。"/></h1>
      <small>澳门科技大学 · 校园二手集市</small><img className="school" src={school} alt=""/></section>
    {account && <><button className="subhero" onClick={()=>handover ? onChat(handover.id,handover.item) : onTrades()}>
      <div><strong>我的交接单</strong><span>{handover ? handover.item.title+(handover.price_cents ? " · MOP "+amountText(handover.price_cents) : " · 尚未报价") : "查看交易与交接安排"}</span></div><span className="sub-icon">↗</span>
    </button><button className="subhero" onClick={onWishes}><div><strong>我的心愿</strong>
      <span>{summary ? summary.seeking ? "正在帮你找 "+summary.seeking+" 件物品" : "有货时提醒我" : "查看我的心愿"}</span></div><span className="sub-icon">♡</span></button></>}
  </div><WantedTicker posts={summary?.posts || []} onList={onList} onPost={onPost}/></>;
}
type TileItem = Pick<Item, "title" | "description" | "images" | "city" | "state" | "move_out"> & {item_id?:number};

export function MarketTileContent({item,price,own,preview}:{
  item:TileItem;price:string;own?:boolean;preview?:boolean;
}) {
  const {description,disclosure}=readDisclosure(item.description);
  return <>
    <ProductImage item={item} className="tile-photo"/>
    <span className="tile-info"><span className="name-price"><strong>{item.title}</strong>
      <span className="amount" aria-label={preview?"商品卡价格预览":undefined}>{price.startsWith("MOP ") ? <><small>MOP</small>{" "+price.slice(4)}</> : price}</span></span>
      <span className="meta"><span className="product-location">{own ? "我的发布 · " : ""}{cityLabel(item.city)}</span>{" · "}{itemStatusLabel(item)}</span>
      {(description || disclosure!=="unspecified" || preview || own) && <span className="meta">
        {(disclosure!=="unspecified" || preview || own) && <span>{disclosureLabels[disclosure]}</span>}
        {description && <span className="condition-text">{disclosure!=="unspecified" || preview || own?" · ":""}{description}</span>}
      </span>}
    </span>
  </>;
}

export function MarketTile({item,open,own,edit}:{item:Item;open:()=>void;own?:boolean;edit?:()=>void}) {
  const price=priceLabel(item);
  return <article className="good" data-key={item.item_id}><button className="card-link"
    onClick={open} aria-label={item.title+"，"+price+"，"+itemStatusLabel(item)+"，查看详情"}>
    <MarketTileContent item={item} price={price} own={own}/>
  </button>{edit && <button className="edit-listing" onClick={edit}>编辑商品</button>}</article>;
}
