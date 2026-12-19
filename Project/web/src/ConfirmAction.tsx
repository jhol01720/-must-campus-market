import { useState } from "react";

export function ConfirmAction({
  label,
  confirmLabel,
  question,
  busy,
  onConfirm,
}: {
  label: string;
  confirmLabel: string;
  question: string;
  busy: boolean;
  onConfirm: () => void;
}) {
  const [confirming, setConfirming] = useState(false);
  if (!confirming)
    return (
      <button
        type="button"
        className="text-button"
        disabled={busy}
        onClick={() => setConfirming(true)}
      >
        {label}
      </button>
    );
  return (
    <div className="action-confirm" role="group" aria-label={question}>
      <p>{question}</p>
      <div className="actions">
        <button
          type="button"
          className="secondary"
          disabled={busy}
          onClick={() => {
            setConfirming(false);
            onConfirm();
          }}
        >
          {confirmLabel}
        </button>
        <button
          type="button"
          className="text-button"
          disabled={busy}
          onClick={() => setConfirming(false)}
        >
          返回
        </button>
      </div>
    </div>
  );
}
