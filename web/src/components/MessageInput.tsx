import { useState, type FormEvent, type ChangeEvent } from "react";
import type { ContextItemSummary, SkillSummary } from "../api/types";
import ContextAttachModal from "./ContextAttachModal";
import SlashCommandMenu from "./SlashCommandMenu";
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
  skills?: SkillSummary[];
}

/**
 * Find the active slash-command token at the cursor position.
 * A slash token starts with "/" either at position 0 or preceded by whitespace,
 * and extends until the next space (or end of string).
 * Returns the token (without the slash) and its start index, or null.
 */
function findSlashToken(
  text: string,
  cursorPos: number,
): { filter: string; tokenStart: number } | null {
  // Walk backward from cursor to find the nearest "/"
  let i = cursorPos - 1;
  while (i >= 0 && text[i] !== " " && text[i] !== "\n") {
    i--;
  }
  // i is now at -1, or at a space/newline. The potential token starts at i+1.
  const tokenStart = i + 1;
  if (text[tokenStart] !== "/") return null;

  // The slash must be at position 0 or preceded by whitespace
  if (
    tokenStart > 0 &&
    text[tokenStart - 1] !== " " &&
    text[tokenStart - 1] !== "\n"
  ) {
    return null;
  }

  // Extract the token from after the slash up to the cursor
  const afterSlash = text.slice(tokenStart + 1, cursorPos);

  // If there's a space in the token, the menu should not show
  if (afterSlash.includes(" ")) return null;

  return { filter: afterSlash, tokenStart };
}

export default function MessageInput({
  onSend,
  disabled = false,
  isPending = false,
  skills = [],
}: MessageInputProps) {
  const [value, setValue] = useState("");
  const [cursorPos, setCursorPos] = useState(0);
  const [attachedContext, setAttachedContext] = useState<ContextItemSummary[]>(
    [],
  );
  const [showContextModal, setShowContextModal] = useState(false);
  const [slashMenuDismissed, setSlashMenuDismissed] = useState(false);
  const isDisabled = disabled || isPending;

  const slashToken =
    skills.length > 0 ? findSlashToken(value, cursorPos) : null;
  const showSlashMenu = slashToken !== null && !slashMenuDismissed;
  const slashFilter = slashToken?.filter ?? "";

  const handleSlashSelect = (skillName: string) => {
    if (!slashToken) return;
    // Replace the slash token with /skillName + trailing space
    const before = value.slice(0, slashToken.tokenStart);
    const after = value.slice(cursorPos);
    const inserted = `/${skillName} `;
    const newValue = before + inserted + after;
    setValue(newValue);
    setCursorPos(before.length + inserted.length);
    setSlashMenuDismissed(true);
  };

  const handleSlashDismiss = () => {
    setSlashMenuDismissed(true);
  };

  const handleChange = (e: ChangeEvent<HTMLTextAreaElement>) => {
    const newValue = e.target.value;
    const newCursor = e.target.selectionStart ?? newValue.length;
    setValue(newValue);
    setCursorPos(newCursor);
    // Re-enable slash menu when a new slash token appears
    const token = findSlashToken(newValue, newCursor);
    if (token) {
      setSlashMenuDismissed(false);
    }
  };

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
    setSlashMenuDismissed(false);
  };

  return (
    <form className="message-input" onSubmit={handleSubmit}>
      <div className="message-input-field">
        <div className="message-input-textarea-wrapper">
          <SlashCommandMenu
            skills={skills}
            filter={slashFilter}
            onSelect={handleSlashSelect}
            onDismiss={handleSlashDismiss}
            visible={showSlashMenu}
          />
          <textarea
            value={value}
            onChange={handleChange}
            onSelect={(e) => {
              const target = e.target as HTMLTextAreaElement;
              setCursorPos(target.selectionStart ?? value.length);
            }}
            placeholder="Type a message… (/ for commands)"
            rows={2}
            disabled={isDisabled}
            onKeyDown={(e) => {
              // Let SlashCommandMenu handle these keys when visible
              if (
                showSlashMenu &&
                ["ArrowDown", "ArrowUp", "Enter", "Escape"].includes(e.key)
              ) {
                return;
              }
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                handleSubmit(e);
              }
            }}
          />
        </div>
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
