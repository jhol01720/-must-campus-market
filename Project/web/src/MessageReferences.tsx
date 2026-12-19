import { useState } from "react";

export type OriginalMessage = {
  id: number;
  sender_id: number;
  text: string;
  attachment?: unknown;
};

export function MessageReferences({
  messages,
  selected,
  onChange,
}: {
  messages: OriginalMessage[];
  selected: number[];
  onChange: (ids: number[]) => void;
}) {
  const [show, setShow] = useState(false);
  const available = messages.filter(
    (message) => !message.attachment && !!message.text,
  );
  if (!available.length) return null;
  return (
    <div>
      <button
        type="button"
        className="text-button"
        aria-expanded={show}
        onClick={() => setShow(!show)}
      >
        引用原对话文字
        {selected.length ? "（已选 " + selected.length + " 条）" : ""}
      </button>
      {show && (
        <fieldset>
          <legend>选入本案的原消息（最多 8 条）</legend>
          {available.map((msg) => (
            <label className="case-pick" key={msg.id}>
              <input
                type="checkbox"
                checked={selected.includes(msg.id)}
                disabled={!selected.includes(msg.id) && selected.length >= 8}
                onChange={(e) =>
                  onChange(
                    e.target.checked
                      ? [...selected, msg.id]
                      : selected.filter((id) => id !== msg.id),
                  )
                }
              />
              原消息 #{msg.id} · 发送人 #{msg.sender_id} · {msg.text}
            </label>
          ))}
        </fieldset>
      )}
    </div>
  );
}
