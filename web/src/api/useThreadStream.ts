import { useState, useEffect, useRef, useCallback } from "react";

// ── Types ──────────────────────────────────────────────────────────────────

export interface DisplayMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  isStreaming: boolean;
  context?: { id: string; kind: string; label: string }[];
}

export interface ToolActivity {
  id: string;
  name: string;
}

type StreamStatus = "idle" | "thinking" | "tool_calling";

interface UseThreadStreamResult {
  messages: DisplayMessage[];
  status: StreamStatus;
  activeTools: ToolActivity[];
  isConnected: boolean;
  seedMessages: (msgs: DisplayMessage[]) => void;
}

let messageCounter = 0;
function nextId(): string {
  return `msg_${Date.now()}_${++messageCounter}`;
}

// ── Hook ───────────────────────────────────────────────────────────────────

export function useThreadStream(
  threadId: string | undefined,
): UseThreadStreamResult {
  const [messages, setMessages] = useState<DisplayMessage[]>([]);
  const [status, setStatus] = useState<StreamStatus>("idle");
  const [activeTools, setActiveTools] = useState<ToolActivity[]>([]);
  const [isConnected, setIsConnected] = useState(false);

  // Track the in-progress assistant message id so we can append deltas
  const streamingMsgId = useRef<string | null>(null);

  /** Seed messages from initial history fetch (called externally). */
  const seedMessages = useCallback((initial: DisplayMessage[]) => {
    setMessages(initial);
    streamingMsgId.current = null;
  }, []);

  useEffect(() => {
    if (!threadId) {
      return;
    }

    const url = `/harness-api-v1/threads/${threadId}/stream`;
    const es = new EventSource(url);

    es.onopen = () => {
      setIsConnected(true);
    };

    es.onerror = () => {
      setIsConnected(false);
    };

    // ── status ──
    es.addEventListener("status", (e: MessageEvent) => {
      try {
        const data = JSON.parse(e.data) as { state: StreamStatus };
        setStatus(data.state);
      } catch {
        // ignore malformed
      }
    });

    // ── assistant_delta ──
    es.addEventListener("assistant_delta", (e: MessageEvent) => {
      try {
        const data = JSON.parse(e.data) as { content: string };
        // Set the ref synchronously (outside the setState updater) so
        // assistant_done can always see the current streaming message id,
        // even when React defers the queued setState updaters.
        if (!streamingMsgId.current) {
          streamingMsgId.current = nextId();
        }
        const targetId = streamingMsgId.current;
        setMessages((prev) => {
          const existing = prev.find((msg) => msg.id === targetId);
          if (existing) {
            // Append to existing streaming message
            return prev.map((msg) =>
              msg.id === targetId
                ? { ...msg, content: msg.content + data.content }
                : msg,
            );
          } else {
            // Create a new streaming message
            return [
              ...prev,
              {
                id: targetId,
                role: "assistant" as const,
                content: data.content,
                isStreaming: true,
              },
            ];
          }
        });
      } catch {
        // ignore
      }
    });

    // ── assistant_done ──
    es.addEventListener("assistant_done", () => {
      // Finalize the in-progress streaming message — the deltas already
      // delivered the full content, so this is purely a completion signal.
      const currentId = streamingMsgId.current;
      streamingMsgId.current = null;
      if (currentId) {
        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === currentId ? { ...msg, isStreaming: false } : msg,
          ),
        );
      }
    });

    // ── tool_start ──
    es.addEventListener("tool_start", (e: MessageEvent) => {
      try {
        const data = JSON.parse(e.data) as { id: string; name: string };
        setActiveTools((prev) => [...prev, { id: data.id, name: data.name }]);
      } catch {
        // ignore
      }
    });

    // ── tool_end ──
    es.addEventListener("tool_end", (e: MessageEvent) => {
      try {
        const data = JSON.parse(e.data) as {
          id: string;
          name: string;
          success: boolean;
        };
        setActiveTools((prev) => prev.filter((t) => t.id !== data.id));
      } catch {
        // ignore
      }
    });

    // ── user_message ──
    es.addEventListener("user_message", (e: MessageEvent) => {
      try {
        const data = JSON.parse(e.data) as {
          content: string;
          context?: { id: string; kind: string; label: string }[];
        };
        setMessages((prev) => [
          ...prev,
          {
            id: nextId(),
            role: "user" as const,
            content: data.content,
            isStreaming: false,
            context: data.context,
          },
        ]);
      } catch {
        // ignore
      }
    });

    // ── gate ──
    es.addEventListener("gate", () => {
      // Gate events are handled by the workflow panel via polling; no-op here.
    });

    // ── approval_required ──
    es.addEventListener("approval_required", () => {
      // Approval UI is handled by the workflow panel; no-op here.
    });

    // ── done ──
    es.addEventListener("done", () => {
      setStatus("idle");
      setActiveTools([]);
      streamingMsgId.current = null;
    });

    // ── error ──
    es.addEventListener("error", (e: MessageEvent) => {
      // Server-sent error event (not the same as the EventSource onerror)
      if (e.data) {
        try {
          const data = JSON.parse(e.data) as { message: string };
          console.error("[SSE] Server error:", data.message);
        } catch {
          // ignore
        }
      }
    });

    return () => {
      es.close();
      setIsConnected(false);
    };
  }, [threadId]);

  return { messages, status, activeTools, isConnected, seedMessages };
}
