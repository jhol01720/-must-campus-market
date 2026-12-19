import { useState } from "react";
import { Package, ZoomIn } from "lucide-react";
import { imageUrl } from "./api";
import type { Item } from "./api";
import { cityLabel } from "./marketViews";
import { disclosureLabels, readDisclosure } from "./disclosure";

import { expiredText, localTime, showWindow, scenes } from "./moveOut";

export const itemStateName: Record<number, string> = {
  1: "可交易",
  2: "已预留",
  3: "已售出",
  4: "已下架",
};

export function itemStatusLabel(item:Pick<Item,"state"|"move_out">) {
  if (item.move_out?.expired && item.state===1) return "待更新时段";
  return itemStateName[item.state];
}
type CardItem = Pick<
  Item,
  "title" | "description" | "images" | "city" | "state" | "move_out"
> & { item_id?: number };

export function ProductImage({
  item,
  className = "product-image",
}: {
  item: Pick<CardItem, "title" | "images" | "item_id">;
  className?: string;
}) {
  const [failed, setFailed] = useState<string | null>(null);
  const cover = item.images[0];
  return cover && cover !== failed ? (
    <img
      className={className}
      src={imageUrl(cover)}
      alt={item.title}
      onError={() => setFailed(cover)}
    />
  ) : (
    <div className={className+" product-placeholder tone-" + ((item.item_id ?? 0) % 3)}>
      <Package size={36} strokeWidth={1.25} />
      <span>{cover ? "照片暂时缺失" : "暂无照片"}</span>
    </div>
  );
}

type Props = {
  item: CardItem;
  price: string;
  own?: boolean;
  showCity: boolean;
  onDetails?: () => void;
  onPhoto?: () => void;
};

export function ProductCard({
  item,
  price,
  own,
  showCity,
  onDetails,
  onPhoto,
}: Props) {
  const { disclosure, description } = readDisclosure(item.description);
  const move = item.move_out;
  const state = itemStatusLabel(item);
  const currency = price.indexOf("MOP ");
  const location = showCity ? cityLabel(item.city) : "";
  const byline = [own ? "我的发布" : "", location].filter(Boolean).join(" · ");
  const condition = disclosureLabels[disclosure];
  const showDeclaration = !onDetails || own || disclosure !== "unspecified" || !description;
  const contents = (
    <>
      <div className="product-heading">
        <h3>{item.title}</h3>
        <strong
          className={currency < 0 ? "price-tag unpriced" : "price-tag"}
          aria-label={onDetails ? undefined : "商品卡价格预览"}
        >
          {currency < 0 ? price : <><small>{price.slice(0, currency + 4)}</small>{price.slice(currency + 4)}</>}
        </strong>
      </div>
      <p className="product-caption" title={[byline, condition, description].filter(Boolean).join(" · ")}>
        {byline && <><span className="product-location">{byline}</span>{" · "}</>}
        {showDeclaration && disclosure === "known" && <><span>{condition}</span>{description && " · "}</>}
        {description && <span className="condition-text">{description}</span>}
        {showDeclaration && disclosure !== "known" && <>{description && " · "}<span>{condition}</span></>}
      </p>
      {move && <span className="move-card-info">
        <strong>{move.expired && item.state === 1 ? expiredText : scenes[move.scene]}</strong>
        {move.windows.map((w,i) => <span key={i}>可取 · {showWindow(w)}</span>)}
        <span>截止 · {localTime(move.deadline)}（澳门时间）</span>
      </span>}

    </>
  );
  return (
    <article className="product-card">
      <div className="product-visual">
        {onDetails ? (
          <button
            type="button"
            className="product-photo"
            onClick={onPhoto ?? onDetails}
            aria-label={
              onPhoto
                ? "查看" + item.title + "的大图"
                : "查看" + item.title + "的详情"
            }
          >
            <ProductImage item={item} />
            {onPhoto && (
              <span className="photo-zoom">
                <ZoomIn size={16} />
              </span>
            )}
          </button>
        ) : (
          <ProductImage item={item} />
        )}
        {(!onDetails || state !== "可交易") && <span className={"product-status state-" + item.state}>{state}</span>}
      </div>
      {onDetails ? (
        <button
          type="button"
          className="product-body"
          onClick={onDetails}
          aria-label={item.title + "，" + price + "，" + state + "，查看详情"}
        >
          {contents}
        </button>
      ) : (
        <div className="product-body">{contents}</div>
      )}
    </article>
  );
}
