import { useCallback, useEffect, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { ApiError } from "./api";
import { definitivePublishFailure } from "./publication";
import { forgetMove, loadPendingMove, recoverMove, retryMove } from "./moveOut";
import type { MoveReceipt } from "./moveOut";

export function MoveRecovery({
  userId,
  onRecover,
  onExpired,
}: {
  userId: number;
  onRecover: (receipt: MoveReceipt, path: string) => void;
  onExpired: () => void;
}) {
  const [pending, setPending] =
    useState<ReturnType<typeof loadPendingMove>>(null);
  const [open, setOpen] = useState(false);
  const [missing, setMissing] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const working = useRef(false);
  const mounted = useRef(false);
  const checkLocal = useCallback(() => {
    try {
      const op = loadPendingMove(localStorage, userId);
      setPending(op);
      setOpen(!!op);
      setMissing(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : "读取出清记录失败");
    }
  }, [userId]);
  useEffect(() => {
    mounted.current = true;
    checkLocal();
    window.addEventListener("mcm.move-recovery", checkLocal);
    return () => {
      mounted.current = false;
      window.removeEventListener("mcm.move-recovery", checkLocal);
    };
  }, [checkLocal]);
  async function resolve(retry: boolean) {
    if (!pending || working.current) return;
    working.current = true;
    setBusy(true);
    setError("");
    try {
      const receipt = retry
        ? await retryMove(pending)
        : await recoverMove(pending);
      if (receipt) {
        forgetMove(localStorage, userId, pending.id);
        if (mounted.current) {
          checkLocal();
          onRecover(receipt, pending.path);
        }
      } else if (mounted.current) setMissing(true);
    } catch (e) {
      if (retry && definitivePublishFailure(e))
        forgetMove(localStorage, userId, pending.id);
      if (mounted.current) {
        if (e instanceof ApiError && e.status === 401) onExpired();
        if (retry && definitivePublishFailure(e)) checkLocal();
        setError(e instanceof Error ? e.message : "操作仍待核对");
      }
    } finally {
      working.current = false;
      if (mounted.current) setBusy(false);
    }
  }
  if (!pending)
    return error ? (
      <p role="alert" className="error">
        {error}
      </p>
    ) : null;
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!busy) setOpen(next);
      }}
    >
      <Dialog.Trigger className="secondary">核对出清操作</Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="dialog">
          <Dialog.Title>核对出清操作</Dialog.Title>
          <Dialog.Description>
            上次操作的结果还不确定。请先查一下进度，避免重复提交。
          </Dialog.Description>
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
          {missing && (
            <p role="status">暂未查到结果。内容已保留，可以重新提交。</p>
          )}
          <div className="actions">
            <button
              className="secondary"
              disabled={busy}
              onClick={() => void resolve(false)}
            >
              查看操作结果
            </button>
            {missing && (
              <button
                className="primary"
                disabled={busy}
                onClick={() => void resolve(true)}
              >
                重新提交
              </button>
            )}
            <Dialog.Close disabled={busy} className="text-button">
              稍后核对
            </Dialog.Close>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
