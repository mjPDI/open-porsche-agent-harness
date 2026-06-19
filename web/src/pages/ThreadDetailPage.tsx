import { useEffect, useRef, useMemo } from "react";
import { useParams } from "react-router-dom";
import {
  PHeading,
  PText,
  PSpinner,
  PTag,
  PDivider,
} from "@porsche-design-system/components-react";
import {
  useThread,
  useHistory,
  useWorkflow,
  useSendMessage,
  useSubmitGate,
  useThreadServers,
  useSetThreadServers,
  useSkills,
  useDeactivateSkill,
  useCompleteSkill,
} from "../api/hooks";
import { useThreadStream } from "../api/useThreadStream";
import type { DisplayMessage, SkillRun } from "../api/types";
import type { ThreadMessage } from "../api/types";
import ChatHistory from "../components/ChatHistory";
import MessageInput from "../components/MessageInput";
import WorkflowTimeline from "../components/WorkflowTimeline";

import ThreadServersPanel from "../components/ThreadServersPanel";
import "./ThreadDetailPage.css";

/** Convert a backend ThreadMessage to a DisplayMessage for rendering. */
function toDisplayMessage(
  msg: ThreadMessage,
  index: number,
): DisplayMessage | null {
  const role = msg.role;
  if (role !== "user" && role !== "assistant") return null;
  return {
    id: `hist_${index}_${msg.timestamp ?? index}`,
    role: role as "user" | "assistant",
    content: msg.content,
    isStreaming: false,
    context: msg.context,
  };
}

export default function ThreadDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { data: thread, isLoading, error } = useThread(id);
  const { data: historyData } = useHistory(id);
  const { data: workflow } = useWorkflow(id);
  const sendMessage = useSendMessage(id ?? "");
  const submitGate = useSubmitGate(id ?? "");
  const { data: threadServers } = useThreadServers(id);
  const setServers = useSetThreadServers(id ?? "");
  const { data: skills } = useSkills();
  const deactivateSkill = useDeactivateSkill(id ?? "");
  const completeSkill = useCompleteSkill(id ?? "");

  // SSE stream hook
  const { messages, status, activeTools, workflowPanel, seedMessages } =
    useThreadStream(id);

  // Seed stream messages from initial history fetch (one-time)
  const seeded = useRef(false);
  useEffect(() => {
    if (historyData && !seeded.current) {
      const displayMessages = historyData
        .map(toDisplayMessage)
        .filter((m): m is DisplayMessage => m !== null);
      seedMessages(displayMessages);
      seeded.current = true;
    }
  }, [historyData, seedMessages]);

  // Reset seed flag when thread changes
  useEffect(() => {
    seeded.current = false;
  }, [id]);

  // Merge recent runs: SSE-derived runs (current session) take priority,
  // with polled runs from the DB filling in on initial page load.
  // This ensures workflow history persists across page reloads.
  // NOTE: This hook must be above the early returns to satisfy React's
  // rules of hooks (consistent call order on every render).
  const recentRuns = useMemo((): SkillRun[] => {
    const sseRuns = workflowPanel.recentRuns;
    const polledRuns = workflow?.recent_runs ?? [];

    if (sseRuns.length === 0 && polledRuns.length === 0) return [];

    const seen = new Set<string>();
    const merged: SkillRun[] = [];

    // SSE runs first (newest data from current session)
    for (const run of sseRuns) {
      if (!seen.has(run.id)) {
        seen.add(run.id);
        merged.push(run);
      }
    }

    // Polled runs fill in history from the DB
    for (const run of polledRuns) {
      if (!seen.has(run.id)) {
        seen.add(run.id);
        merged.push(run);
      }
    }

    // Cap at 4 most recent
    return merged.slice(0, 4);
  }, [workflowPanel.recentRuns, workflow?.recent_runs]);

  if (isLoading) {
    return (
      <div className="page-center">
        <PSpinner size="medium" aria-label="Loading thread" />
      </div>
    );
  }

  if (error || !thread) {
    return (
      <div className="page-center">
        <PText color="notification-error">
          Failed to load thread: {error?.message ?? "Not found"}
        </PText>
      </div>
    );
  }

  const hasWorkflow =
    workflowPanel.active ||
    recentRuns.length > 0 ||
    (workflow && (workflow.active || (workflow.traversal?.length ?? 0) > 0));

  return (
    <div
      className={`thread-detail${hasWorkflow ? " thread-detail--with-workflow" : ""}`}
    >
      <div className="thread-detail-chat">
        <div className="thread-detail-header">
          <div className="thread-detail-title">
            <PHeading tag="h1" size="medium">
              Thread
            </PHeading>
            <PText size="x-small" color="contrast-medium">
              {thread.id}
            </PText>
          </div>
          <div className="thread-detail-meta">
            <PTag>{thread.channel_type}</PTag>
            {typeof thread.metadata?.skill === "string" && (
              <PTag color="notification-info-soft">
                {thread.metadata.skill}
              </PTag>
            )}
            <PText size="x-small" color="contrast-medium">
              {thread.message_count} message
              {thread.message_count !== 1 ? "s" : ""}
            </PText>
          </div>
        </div>
        <PDivider />
        <ChatHistory
          messages={messages}
          status={status}
          activeTools={activeTools}
        />
        <MessageInput
          onSend={(content, contextIds) =>
            sendMessage.mutate({
              content,
              context_ids: contextIds,
            })
          }
          disabled={sendMessage.isPending}
          skills={skills}
        />
      </div>

      <div className="thread-detail-sidebar">
        <WorkflowTimeline
          workflowState={workflowPanel.active}
          recentRuns={recentRuns}
          polledWorkflow={workflow}
          onEdgeSelect={(edgeLabel, message) =>
            submitGate.mutate({ option: edgeLabel, message })
          }
          onCancel={() => deactivateSkill.mutate()}
          onComplete={(body) => completeSkill.mutate(body)}
          edgeSubmitting={submitGate.isPending}
          isCancelling={deactivateSkill.isPending}
          isCompleting={completeSkill.isPending}
        />
        {threadServers && (
          <ThreadServersPanel
            threadServers={threadServers}
            onUpdate={(servers) => setServers.mutate(servers)}
            isPending={setServers.isPending}
          />
        )}
      </div>
    </div>
  );
}
