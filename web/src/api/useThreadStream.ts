import { useState, useEffect, useRef, useCallback } from "react";
import type { GateOption, WorkflowPanelState, SkillRun } from "./types";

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
  workflowPanel: WorkflowPanelState;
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
  const [workflowPanel, setWorkflowPanel] = useState<WorkflowPanelState>({
    active: null,
    recentRuns: [],
  });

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

    // ── Workflow events ──

    es.addEventListener("skill_activated", (e: MessageEvent) => {
      try {
        const data = JSON.parse(e.data) as {
          skill: string;
          initial_stage: string;
          stages: string[];
        };
        setWorkflowPanel((prev) => ({
          ...prev,
          active: {
            active: true,
            skill: data.skill,
            stages: data.stages.map((name) => ({
              name,
              status: name === data.initial_stage ? "running" : "pending",
            })),
            gate: undefined,
          },
        }));
      } catch {
        // ignore
      }
    });

    es.addEventListener("stage_completed", (e: MessageEvent) => {
      try {
        const data = JSON.parse(e.data) as {
          stage: string;
          index: number;
          summary: string;
        };
        setWorkflowPanel((prev) => {
          if (!prev.active) return prev;
          return {
            ...prev,
            active: {
              ...prev.active,
              stages: prev.active.stages.map((s) =>
                s.name === data.stage
                  ? { ...s, status: "completed", summary: data.summary }
                  : s,
              ),
            },
          };
        });
      } catch {
        // ignore
      }
    });

    es.addEventListener("gate_reached", (e: MessageEvent) => {
      try {
        const data = JSON.parse(e.data) as {
          stage: string;
          index: number;
          gate: { prompt: string; options: GateOption[] };
        };
        setWorkflowPanel((prev) => {
          if (!prev.active) return prev;
          return {
            ...prev,
            active: {
              ...prev.active,
              stages: prev.active.stages.map((s) =>
                s.name === data.stage ? { ...s, status: "at_gate" } : s,
              ),
              gate: {
                stage: data.stage,
                prompt: data.gate.prompt,
                options: data.gate.options,
              },
            },
          };
        });
      } catch {
        // ignore
      }
    });

    es.addEventListener("stage_advanced", (e: MessageEvent) => {
      try {
        const data = JSON.parse(e.data) as {
          from_stage: string;
          to_stage: string;
          index: number;
        };
        setWorkflowPanel((prev) => {
          if (!prev.active) return prev;
          // Check if to_stage already exists in our list
          const hasToStage = prev.active.stages.some(
            (s) => s.name === data.to_stage,
          );
          const updatedStages = prev.active.stages.map((s) => {
            if (s.name === data.from_stage)
              return { ...s, status: "completed" };
            if (s.name === data.to_stage) return { ...s, status: "running" };
            return s;
          });
          // If the new stage wasn't in the list, add it
          if (!hasToStage) {
            updatedStages.push({ name: data.to_stage, status: "running" });
          }
          return {
            ...prev,
            active: {
              ...prev.active,
              stages: updatedStages,
              gate: undefined,
            },
          };
        });
      } catch {
        // ignore
      }
    });

    es.addEventListener("stage_updated", (e: MessageEvent) => {
      try {
        const data = JSON.parse(e.data) as {
          stage: string;
          index: number;
          status: string;
        };
        setWorkflowPanel((prev) => {
          if (!prev.active) return prev;
          return {
            ...prev,
            active: {
              ...prev.active,
              stages: prev.active.stages.map((s) =>
                s.name === data.stage ? { ...s, status: data.status } : s,
              ),
            },
          };
        });
      } catch {
        // ignore
      }
    });

    es.addEventListener("skill_completed", (e: MessageEvent) => {
      try {
        JSON.parse(e.data); // validate
        setWorkflowPanel((prev) => {
          const completedRun: SkillRun | null = prev.active
            ? {
                id: `run_${Date.now()}`,
                skill: prev.active.skill ?? "unknown",
                status: "completed",
                stages: prev.active.stages,
                started_at: new Date().toISOString(),
                completed_at: new Date().toISOString(),
                cancelled_at: null,
              }
            : null;
          const recentRuns = completedRun
            ? [completedRun, ...prev.recentRuns].slice(0, 4)
            : prev.recentRuns;
          return { active: null, recentRuns };
        });
      } catch {
        // ignore
      }
    });

    es.addEventListener("skill_cancelled", (e: MessageEvent) => {
      try {
        JSON.parse(e.data); // validate
        setWorkflowPanel((prev) => {
          const cancelledRun: SkillRun | null = prev.active
            ? {
                id: `run_${Date.now()}`,
                skill: prev.active.skill ?? "unknown",
                status: "cancelled",
                stages: prev.active.stages,
                started_at: new Date().toISOString(),
                completed_at: null,
                cancelled_at: new Date().toISOString(),
              }
            : null;
          const recentRuns = cancelledRun
            ? [cancelledRun, ...prev.recentRuns].slice(0, 4)
            : prev.recentRuns;
          return { active: null, recentRuns };
        });
      } catch {
        // ignore
      }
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

  return {
    messages,
    status,
    activeTools,
    isConnected,
    workflowPanel,
    seedMessages,
  };
}
