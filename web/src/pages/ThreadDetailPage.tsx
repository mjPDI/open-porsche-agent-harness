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
import ChatHistory from "../components/ChatHistory";
import MessageInput from "../components/MessageInput";
import WorkflowPanel from "../components/WorkflowPanel";
import ContextPanel from "../components/ContextPanel";
import ThreadServersPanel from "../components/ThreadServersPanel";
import SkillActivator from "../components/SkillActivator";
import "./ThreadDetailPage.css";

export default function ThreadDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { data: thread, isLoading, error } = useThread(id);
  const { data: messages } = useHistory(id);
  const { data: workflow } = useWorkflow(id);
  const sendMessage = useSendMessage(id ?? "");
  const submitGate = useSubmitGate(id ?? "");
  const { data: threadServers } = useThreadServers(id);
  const setServers = useSetThreadServers(id ?? "");
  const activateSkill = useActivateSkill(id ?? "");
  const deactivateSkill = useDeactivateSkill(id ?? "");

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
        <ChatHistory messages={messages ?? []} />
        <MessageInput
          onSend={(content) => sendMessage.mutate({ content })}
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
        <ContextPanel threadId={id!} />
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
