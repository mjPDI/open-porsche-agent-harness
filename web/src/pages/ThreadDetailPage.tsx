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
  useActivateSkill,
  useDeactivateSkill,
} from "../api/hooks";
import { useThreadStream } from "../api/useThreadStream";
import type { DisplayMessage } from "../api/types";
import type { ThreadMessage } from "../api/types";
import ChatHistory from "../components/ChatHistory";
import MessageInput from "../components/MessageInput";
import WorkflowPanel from "../components/WorkflowPanel";

import ThreadServersPanel from "../components/ThreadServersPanel";
import SkillActivator from "../components/SkillActivator";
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
  const activateSkill = useActivateSkill(id ?? "");
  const deactivateSkill = useDeactivateSkill(id ?? "");

  // SSE stream hook
  const { messages, status, activeTools, seedMessages } = useThreadStream(id);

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
    workflow && (workflow.active || workflow.stages.length > 0);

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
        />
      </div>

      <div className="thread-detail-sidebar">
        <SkillActivator
          workflow={workflow}
          onActivate={(skill) => activateSkill.mutate(skill)}
          onDeactivate={() => deactivateSkill.mutate()}
          isActivating={activateSkill.isPending}
          isDeactivating={deactivateSkill.isPending}
        />

        {hasWorkflow && (
          <WorkflowPanel
            workflow={workflow}
            onGateSubmit={(option, message) =>
              submitGate.mutate({ option, message })
            }
            gateSubmitting={submitGate.isPending}
          />
        )}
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
