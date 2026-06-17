import { useState, type FormEvent } from "react";
import type { ContextItemSummary } from "../api/types";
import ContextAttachModal from "./ContextAttachModal";
import "./MessageInput.css";

const KIND_ICONS: Record<string, string> = {
  transcript: "\u{1F4C4}",
  jira_ticket: "\u{1F3AB}",
  confluence_page: "\u{1F4D6}",
  text: "\u{1F4DD}",
  skill_output: "\u{2699}\uFE0F",
};

interface MessageInputProps {
  onSend: (content: string, contextIds?: string[]) => void;
  disabled?: boolean;
  isPending?: boolean;
}

export default function MessageInput({
  onSend,
  disabled = false,
  isPending = false,
}: MessageInputProps) {
  const [value, setValue] = useState("");
  const [attachedContext, setAttachedContext] = useState<ContextItemSummary[]>(
    [],
  );
  const [showContextModal, setShowContextModal] = useState(false);
  const isDisabled = disabled || isPending;

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    const trimmed = value.trim();
    if (!trimmed || isDisabled) return;
    const contextIds =
      attachedContext.length > 0
        ? attachedContext.map((item) => item.id)
        : undefined;
    onSend(trimmed, contextIds);
    setValue("");
    setAttachedContext([]);
  };

  return (
    <form className="message-input" onSubmit={handleSubmit}>
      <div className="message-input-field">
        <textarea
          value={value}
          onChange={(e) => setValue(e.target.value)}
          placeholder="Type a message…"
          rows={2}
          disabled={isDisabled}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              handleSubmit(e);
            }
          }}
        />
        {attachedContext.length > 0 && (
          <div className="message-input-context">
            {attachedContext.map((item) => (
              <span key={item.id} className="message-input-pill">
                <span className="message-input-pill-icon">
                  {KIND_ICONS[item.kind] ?? "📎"}
                </span>
                <span className="message-input-pill-label">{item.label}</span>
                <button
                  type="button"
                  className="message-input-pill-remove"
                  onClick={() =>
                    setAttachedContext((prev) =>
                      prev.filter((i) => i.id !== item.id),
                    )
                  }
                  aria-label={`Remove ${item.label}`}
                >
                  ×
                </button>
              </span>
            ))}
          </div>
        )}
      </div>
      <div className="message-input-actions">
        <button
          type="button"
          className="message-input-attach"
          onClick={() => setShowContextModal(true)}
          disabled={isDisabled}
          title="Attach context"
          aria-label="Attach context"
        >
          📎
        </button>
        <button type="submit" disabled={isDisabled || !value.trim()}>
          Send
        </button>
      </div>
      <ContextAttachModal
        open={showContextModal}
        onClose={() => setShowContextModal(false)}
        onAttach={(items) => setAttachedContext(items)}
        initialSelections={new Set(attachedContext.map((i) => i.id))}
      />
    </form>
  );
}
