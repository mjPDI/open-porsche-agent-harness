import { useEffect, useRef, useState } from "react";
import type { DisplayMessage, ToolActivity } from "../api/types";
import Markdown from "./Markdown";
import "./ChatHistory.css";

interface ChatHistoryProps {
  messages: DisplayMessage[];
  status: string;
  activeTools: ToolActivity[];
}

function roleLabel(role: string): string {
  switch (role) {
    case "user":
      return "You";
    case "assistant":
      return "Agent";
    default:
      return role;
  }
}

export default function ChatHistory({
  messages,
  status,
  activeTools,
}: ChatHistoryProps) {
  const bottomRef = useRef<HTMLDivElement>(null);
  const [toolsExpanded, setToolsExpanded] = useState(false);

  const lastMessageContent = messages[messages.length - 1]?.content;

  useEffect(() => {
    bottomRef.current?.scrollIntoView?.({ behavior: "smooth" });
  }, [messages.length, lastMessageContent]);

  if (messages.length === 0 && status === "idle") {
    return (
      <div className="chat-empty">
        <p className="chat-empty-text">No messages yet.</p>
      </div>
    );
  }

  return (
    <div className="chat-history">
      {messages.map((msg) => (
        <div key={msg.id} className={`chat-message chat-message--${msg.role}`}>
          <div className="chat-message-header">
            <span className="chat-role">{roleLabel(msg.role)}</span>
          </div>
          <div className="chat-message-body">
            {msg.role === "assistant" ? (
              <Markdown className="chat-message-content">
                {msg.content}
              </Markdown>
            ) : (
              <p className="chat-message-content">{msg.content}</p>
            )}
            {msg.isStreaming && <span className="streaming-cursor" />}
          </div>
        </div>
      ))}

      {/* Thinking indicator */}
      {status === "thinking" && (
        <div className="chat-status-indicator chat-status-thinking">
          <span className="thinking-dot" />
          <span className="thinking-dot" />
          <span className="thinking-dot" />
          <span className="thinking-label">Agent is thinking…</span>
        </div>
      )}

      {/* Tool calling indicator */}
      {status === "tool_calling" && activeTools.length > 0 && (
        <div className="chat-status-indicator chat-status-tools">
          <button
            className="tool-activity-toggle"
            onClick={() => setToolsExpanded((v) => !v)}
            aria-expanded={toolsExpanded}
          >
            <span className="tool-activity-icon">🔧</span>
            <span className="tool-activity-label">
              Calling: {activeTools.map((t) => t.name).join(", ")}
            </span>
            <span className="tool-activity-spinner" />
          </button>
        </div>
      )}

      <div ref={bottomRef} />
    </div>
  );
}
