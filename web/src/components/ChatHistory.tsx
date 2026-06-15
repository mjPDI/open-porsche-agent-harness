import { useEffect, useRef } from "react";
import type { ThreadMessage } from "../api/types";
import Markdown from "./Markdown";
import "./ChatHistory.css";

interface ChatHistoryProps {
  messages: ThreadMessage[];
}

function roleLabel(role: string): string {
  switch (role) {
    case "user":
      return "You";
    case "assistant":
      return "Agent";
    case "system":
      return "System";
    default:
      return role;
  }
}

export default function ChatHistory({ messages }: ChatHistoryProps) {
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView?.({ behavior: "smooth" });
  }, [messages.length]);

  if (messages.length === 0) {
    return (
      <div className="chat-empty">
        <p className="chat-empty-text">No messages yet.</p>
      </div>
    );
  }

  return (
    <div className="chat-history">
      {messages.map((msg, i) => (
        <div key={i} className={`chat-message chat-message--${msg.role}`}>
          <div className="chat-message-header">
            <span className="chat-role">{roleLabel(msg.role)}</span>
            {msg.timestamp && (
              <time className="chat-timestamp" dateTime={msg.timestamp}>
                {new Date(msg.timestamp).toLocaleTimeString()}
              </time>
            )}
          </div>
          <div className="chat-message-body">
            {msg.role === "assistant" || msg.role === "system" ? (
              <Markdown className="chat-message-content">
                {msg.content}
              </Markdown>
            ) : (
              <p className="chat-message-content">{msg.content}</p>
            )}
          </div>
        </div>
      ))}
      <div ref={bottomRef} />
    </div>
  );
}
