import { useState, type FormEvent } from "react";
import "./MessageInput.css";

interface MessageInputProps {
  onSend: (content: string) => void;
  disabled?: boolean;
  isPending?: boolean;
}

export default function MessageInput({
  onSend,
  disabled = false,
  isPending = false,
}: MessageInputProps) {
  const [value, setValue] = useState("");
  const isDisabled = disabled || isPending;

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    const trimmed = value.trim();
    if (!trimmed || isDisabled) return;
    onSend(trimmed);
    setValue("");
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
      </div>
      <button type="submit" disabled={isDisabled || !value.trim()}>
        Send
      </button>
    </form>
  );
}
