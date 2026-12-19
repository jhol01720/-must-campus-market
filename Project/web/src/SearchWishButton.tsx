import { useEffect, useRef, useState } from "react";
import { Check, Heart } from "lucide-react";
import { toast } from "sonner";
import { ApiError, post } from "./api";
import type { Wish } from "./api";
import { readInbox } from "./marketViews";

function matchingWish(rows: Wish[], keywords: string, budget: number | null) {
  const matches = rows.filter(wish => wish.keywords === keywords && wish.max_price === budget);
  return matches.find(wish => wish.enabled) ?? matches[0];
}

export function SearchWishButton({ keywords, budget, mode, signedIn, onLogin, onExpired }: {
  keywords: string;
  budget: number | null;
  mode: boolean | null;
  signedIn: boolean;
  onLogin: () => void;
  onExpired: () => void;
}) {
  const [wishes, setWishes] = useState<Wish[]>([]);
  const [saving, setSaving] = useState(false);
  const mounted = useRef(false);
  const writing = useRef(false);
  const sequence = useRef(0);

  useEffect(() => {
    mounted.current = true;
    async function sync() {
      if (!signedIn || mode === null || writing.current) return;
      const request = ++sequence.current;
      try {
        const { wishes } = await readInbox(mode);
        if (request === sequence.current) setWishes(wishes);
      } catch (error) {
        if (request === sequence.current && error instanceof ApiError && error.status === 401) onExpired();
      }
    }
    void sync();
    const timer = window.setInterval(sync, 12000);
    return () => { mounted.current = false; ++sequence.current; window.clearInterval(timer); };
  }, [signedIn, mode, onExpired]);

  const match = matchingWish(wishes, keywords, budget);
  async function save() {
    if (!signedIn) { onLogin(); return; }
    if (writing.current || mode === null || budget === null) return;
    writing.current = true;
    ++sequence.current;
    setSaving(true);
    try {
      // Check the current account before writing, including after an uncertain response.
      const { wishes: current } = await readInbox(mode);
      if (!mounted.current) return;
      const existing = matchingWish(current, keywords, budget);
      if (existing?.enabled) { setWishes(current); return; }
      const wish = existing
        ? await post<Wish>("/wishes/" + existing.rule_id, { enabled: true })
        : await post<Wish>("/wishes", { keywords, max_price: budget });
      if (mounted.current) setWishes([...current.filter(w => w.rule_id !== wish.rule_id), wish]);
    } catch (error) {
      if (!mounted.current) return;
      if (error instanceof ApiError && error.status === 401) { onExpired(); return; }
      const latest = await readInbox(mode).catch(() => null);
      if (!mounted.current) return;
      if (latest) setWishes(latest.wishes);
      if (!latest || !matchingWish(latest.wishes, keywords, budget)?.enabled)
        toast.error(error instanceof Error ? error.message : "心愿保存失败，请重试");
    } finally {
      writing.current = false;
      if (mounted.current) setSaving(false);
    }
  }

  return <button className="search-wish" type="button" aria-live="polite"
    disabled={saving || !!match?.enabled || budget === null || mode === null} onClick={() => void save()}>
    {match?.enabled ? <Check size={16} /> : <Heart size={16} />}
    {match?.enabled ? "已加入心愿" : saving ? "正在保存…" : match ? "重新启用提醒" : "有新货提醒我"}
  </button>;
}
