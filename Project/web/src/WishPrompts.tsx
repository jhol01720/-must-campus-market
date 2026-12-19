import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, post } from "./api";

type WishPrompt = {
  trade_id: number;
  rule_id: number;
  item_id: number;
  title: string;
  keywords: string;
};
const promptKey = (p: WishPrompt) => p.trade_id + "/" + p.rule_id;

export function WishPrompts({
  revision,
  onExpired,
}: {
  revision: number;
  onExpired: () => void;
}) {
  const [prompts, setPrompts] = useState<WishPrompt[]>([]);
  const [loadError, setLoadError] = useState("");
  const [decisionError, setDecisionError] = useState<{
    key: string;
    message: string;
  } | null>(null);
  const [busy, setBusy] = useState(false);
  const saving = useRef(false);
  const mounted = useRef(false);
  const reading = useRef(false);
  const sequence = useRef(0);
  const load = useCallback(async () => {
    const request = ++sequence.current;
    reading.current = true;
    try {
      const view = await api<{ prompts: WishPrompt[] }>("/wish-prompts");
      if (!mounted.current || sequence.current !== request) return;
      setPrompts(view.prompts);
      setLoadError("");
    } catch (e) {
      if (!mounted.current || sequence.current !== request) return;
      if (e instanceof ApiError && e.status === 401) onExpired();
      else
        setLoadError(e instanceof Error ? e.message : "心愿提示暂时无法读取");
    } finally {
      if (sequence.current === request) reading.current = false;
    }
  }, [onExpired]);
  useEffect(() => {
    mounted.current = true;
    void load();
    const timer = setInterval(() => {
      if (!saving.current && !reading.current) void load();
    }, 12000);
    return () => {
      mounted.current = false;
      ++sequence.current;
      clearInterval(timer);
    };
  }, [load, revision]);

  async function decide(prompt: WishPrompt, decision: "keep" | "cancel") {
    if (saving.current) return;
    saving.current = true;
    setBusy(true);
    setDecisionError(null);
    const key = promptKey(prompt);
    try {
      await post("/wish-prompts/" + key, { decision });
      if (!mounted.current) return;
      ++sequence.current;
      setPrompts((rows) => rows.filter((p) => promptKey(p) !== key));
    } catch (e) {
      if (mounted.current)
        setDecisionError({
          key,
          message: e instanceof Error ? e.message : "未能确认选择，请重试",
        });
    } finally {
      if (mounted.current) {
        // A lost response can follow a committed decision. Reconcile before another click.
        await load();
        if (mounted.current) setBusy(false);
      }
      saving.current = false;
    }
  }

  if (!prompts.length && !loadError) return null;
  return (
    <section className="wish-prompts" aria-label="成交后的心愿">
      <h2>成交后的心愿</h2>
      {loadError && (
        <p role="status">
          读取心愿提示失败。{loadError}{" "}
          <button className="text-button" onClick={() => void load()}>
            重试
          </button>
        </p>
      )}
      {prompts.map((prompt) => {
        const key = promptKey(prompt);
        return (
          <article key={key}>
            <h3>
              买到「{prompt.title}」后，还要保留“{prompt.keywords}”这个心愿吗？
            </h3>
            <p>订单 #{prompt.trade_id} · 取消后将停止此心愿的到货提醒。</p>
            <div className="actions">
              <button
                className="secondary"
                disabled={busy}
                onClick={() => void decide(prompt, "keep")}
              >
                保留心愿
              </button>
              <button
                className="text-button"
                disabled={busy}
                onClick={() => void decide(prompt, "cancel")}
              >
                取消心愿
              </button>
            </div>
            {decisionError?.key === key && (
              <p className="error" role="alert">
                {decisionError.message}
              </p>
            )}
          </article>
        );
      })}
    </section>
  );
}
