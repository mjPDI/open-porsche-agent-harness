import { useEffect, useRef } from "react";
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
import type { DisplayMessage } from "../api/types";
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
    workflowPanel.recentRuns.length > 0 ||
    (workflow && (workflow.active || workflow.stages.length > 0));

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
          recentRuns={workflowPanel.recentRuns}
          polledWorkflow={workflow}
          onGateSubmit={(option, message) =>
            submitGate.mutate({ option, message })
          }
          onCancel={() => deactivateSkill.mutate()}
          onComplete={() => completeSkill.mutate()}
          gateSubmitting={submitGate.isPending}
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
