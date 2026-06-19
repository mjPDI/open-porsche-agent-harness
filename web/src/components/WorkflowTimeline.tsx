import { useState, type FC } from "react";
import type {
  WorkflowSSEState,
  WorkflowResponse,
  TraversalEntry,
  EdgeOption,
  SkillRun,
} from "../api/types";
import "./WorkflowTimeline.css";

interface WorkflowTimelineProps {
  workflowState: WorkflowSSEState | null;
  recentRuns?: SkillRun[];
  polledWorkflow?: WorkflowResponse;
  onEdgeSelect: (edgeLabel: string, message?: string) => void;
  onCancel: () => void;
  onComplete: (body?: { approved?: boolean; feedback?: string }) => void;
  edgeSubmitting?: boolean;
  isCancelling?: boolean;
  isCompleting?: boolean;
}

/**
 * Derive a unified view from either the SSE workflow state or the polled
 * fallback. SSE state takes priority when available.
 */
function deriveState(
  workflowState: WorkflowSSEState | null,
  polledWorkflow?: WorkflowResponse,
): {
  active: boolean;
  skill: string;
  current_node: string;
  current_node_type: "system" | "user";
  happy_path: string[];
  traversal: TraversalEntry[];
  edges: EdgeOption[];
  is_terminal: boolean;
} | null {
  if (workflowState && workflowState.active) {
    return workflowState;
  }

  if (polledWorkflow && polledWorkflow.active) {
    return {
      active: true,
      skill: polledWorkflow.skill || "",
      current_node: polledWorkflow.current_node || "",
      current_node_type: "system",
      happy_path: polledWorkflow.happy_path || [],
      traversal: polledWorkflow.traversal || [],
      edges: polledWorkflow.edges || [],
      is_terminal: polledWorkflow.is_terminal || false,
    };
  }

  return null;
}

// ── Status to visual mapping ─────────────────────────────────────────────

function statusDot(status: string): string {
  switch (status) {
    case "completed":
      return "✓";
    case "in_progress":
      return "";
    case "in_review":
      return "";
    default:
      return "";
  }
}

function statusLabel(status: string): string {
  switch (status) {
    case "in_progress":
      return "IN PROGRESS";
    case "in_review":
      return "IN REVIEW";
    case "pending":
      return "PENDING";
    default:
      return "";
  }
}

// ── Traversal Timeline (the execution trace) ─────────────────────────────

function TraversalTimeline({
  traversal,
  edges,
  is_terminal,
  current_node_type,
  onEdgeSelect,
  edgeSubmitting,
}: {
  traversal: TraversalEntry[];
  edges: EdgeOption[];
  is_terminal: boolean;
  current_node_type?: "system" | "user";
  onEdgeSelect?: (label: string) => void;
  edgeSubmitting?: boolean;
}) {
  return (
    <div className="workflow-timeline-stages">
      {traversal.map((entry, idx) => {
        const isLast = idx === traversal.length - 1;
        const isUserNode = isLast && current_node_type === "user";
        const showEdges =
          isLast &&
          (entry.status === "in_review" ||
            (isUserNode && entry.status === "in_progress")) &&
          edges.length > 0;
        const showTerminal =
          isLast &&
          is_terminal &&
          (entry.status === "in_review" ||
            (isUserNode && entry.status === "in_progress"));

        return (
          <div
            key={`${entry.node}-${entry.visit}-${idx}`}
            className="workflow-timeline-stage"
          >
            {/* Indicator column */}
            <div className="workflow-timeline-indicator">
              <div
                className={`workflow-timeline-dot workflow-timeline-dot--${entry.status}`}
              >
                {statusDot(entry.status)}
              </div>
              {!isLast && (
                <div
                  className={`workflow-timeline-line${entry.status === "completed" ? " workflow-timeline-line--completed" : ""}`}
                />
              )}
            </div>

            {/* Content column */}
            <div className="workflow-timeline-content">
              <div className="workflow-timeline-stage-header">
                <p
                  className={`workflow-timeline-stage-name${entry.status === "pending" ? " workflow-timeline-stage-name--pending" : ""}`}
                >
                  {entry.node}
                  {entry.visit > 1 && (
                    <span className="workflow-timeline-visit">
                      {" "}
                      (visit {entry.visit})
                    </span>
                  )}
                </p>
                {entry.status !== "completed" && (
                  <span
                    className={`workflow-timeline-badge workflow-timeline-badge--${entry.status}`}
                  >
                    {statusLabel(entry.status)}
                  </span>
                )}
              </div>

              {/* Completed summary */}
              {entry.status === "completed" && entry.summary && (
                <p className="workflow-timeline-summary" title={entry.summary}>
                  {entry.summary}
                </p>
              )}

              {/* In progress hint */}
              {entry.status === "in_progress" && (
                <p className="workflow-timeline-hint">
                  {isLast && current_node_type === "user"
                    ? "Awaiting your review…"
                    : "Agent is working…"}
                </p>
              )}

              {/* In review — show edge options */}
              {showEdges && !showTerminal && onEdgeSelect && (
                <div className="workflow-timeline-gate">
                  <p className="workflow-timeline-gate-prompt">
                    Choose how to proceed:
                  </p>
                  <div className="workflow-timeline-gate-options">
                    {edges.map((edge) => (
                      <button
                        key={edge.label}
                        className="workflow-timeline-gate-btn"
                        disabled={edgeSubmitting}
                        onClick={() => onEdgeSelect(edge.label)}
                      >
                        {edge.label}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

// ── Terminal Review (completion gate) ─────────────────────────────────────

function TerminalReview({
  onComplete,
  isCompleting,
}: {
  onComplete: (body?: { approved?: boolean; feedback?: string }) => void;
  isCompleting?: boolean;
}) {
  const [showFeedback, setShowFeedback] = useState(false);
  const [feedback, setFeedback] = useState("");

  if (showFeedback) {
    return (
      <div className="workflow-timeline-terminal">
        <p className="workflow-timeline-terminal-prompt">
          What could have been better?
        </p>
        <textarea
          className="workflow-timeline-terminal-feedback"
          value={feedback}
          onChange={(e) => setFeedback(e.target.value)}
          placeholder="Optional feedback…"
          rows={3}
        />
        <div className="workflow-timeline-terminal-actions">
          <button
            className="workflow-timeline-gate-btn"
            disabled={isCompleting}
            onClick={() =>
              onComplete({ approved: false, feedback: feedback || undefined })
            }
          >
            {isCompleting ? "Submitting…" : "Submit feedback"}
          </button>
          <button
            className="workflow-timeline-gate-btn workflow-timeline-gate-btn--secondary"
            onClick={() => setShowFeedback(false)}
          >
            Back
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="workflow-timeline-terminal">
      <p className="workflow-timeline-terminal-prompt">
        Did this workflow complete with the results you wanted?
      </p>
      <div className="workflow-timeline-terminal-actions">
        <button
          className="workflow-timeline-complete"
          disabled={isCompleting}
          onClick={() => onComplete({ approved: true })}
        >
          {isCompleting ? "Completing…" : "✓ Yes, looks good"}
        </button>
        <button
          className="workflow-timeline-gate-btn workflow-timeline-gate-btn--secondary"
          onClick={() => setShowFeedback(true)}
        >
          ✗ No, something was wrong
        </button>
      </div>
    </div>
  );
}

// ── Completed Run Accordion ───────────────────────────────────────────────

function CompletedRunAccordion({ run }: { run: SkillRun }) {
  const [expanded, setExpanded] = useState(false);
  const isCancelled = run.status === "cancelled";
  const hasIssues = run.status === "completed_with_issues";
  const isFinished = run.status === "completed" || hasIssues;

  // For finished runs, force all traversal entries to show as completed
  // (all-green). This handles stale data from before the backend fix
  // and acts as a defensive display-time normalization.
  const displayTraversal = isFinished
    ? run.traversal.map((entry) =>
        entry.status === "completed"
          ? entry
          : { ...entry, status: "completed" as const },
      )
    : run.traversal;

  return (
    <div
      className={`workflow-accordion${isCancelled ? " workflow-accordion--cancelled" : ""}`}
    >
      <button
        className="workflow-accordion-header"
        onClick={() => setExpanded(!expanded)}
        aria-expanded={expanded}
      >
        <span className="workflow-accordion-indicator">
          {expanded ? "▼" : "▶"}
        </span>
        <span
          className={`workflow-accordion-skill${isCancelled ? " workflow-accordion-skill--cancelled" : ""}`}
        >
          {run.skill}
        </span>
        <span
          className={`workflow-accordion-status workflow-accordion-status--${run.status}`}
        >
          {isCancelled ? "✗" : hasIssues ? "⚠" : "✓"}
        </span>
      </button>
      {expanded && (
        <div className="workflow-accordion-body">
          <TraversalTimeline
            traversal={displayTraversal}
            edges={[]}
            is_terminal={false}
          />

          {/* Completion result — shown at the bottom of the accordion */}
          {!isCancelled && (
            <div className="workflow-accordion-result">
              <p
                className={`workflow-accordion-result-label workflow-accordion-result-label--${hasIssues ? "issues" : "ok"}`}
              >
                {hasIssues
                  ? "⚠ Completed with issues"
                  : "✓ Completed successfully"}
              </p>
              {run.feedback && (
                <p className="workflow-accordion-result-feedback">
                  {run.feedback}
                </p>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ── Main Component ────────────────────────────────────────────────────────

export const WorkflowTimeline: FC<WorkflowTimelineProps> = ({
  workflowState,
  recentRuns = [],
  polledWorkflow,
  onEdgeSelect,
  onCancel,
  onComplete,
  edgeSubmitting = false,
  isCancelling = false,
  isCompleting = false,
}) => {
  const derived = deriveState(workflowState, polledWorkflow);
  const hasRecentRuns = recentRuns.length > 0;

  // Nothing to show
  if (!derived && !hasRecentRuns) return null;

  return (
    <div className="workflow-timeline">
      {/* Active workflow */}
      {derived && (
        <>
          {/* Header */}
          <div className="workflow-timeline-header">
            <h3 className="workflow-timeline-skill">
              {derived.skill || "Workflow"}
            </h3>
            {!derived.is_terminal && (
              <button
                className="workflow-timeline-cancel"
                onClick={onCancel}
                disabled={isCancelling}
              >
                {isCancelling ? "Cancelling…" : "Cancel"}
              </button>
            )}
          </div>

          {/* Traversal timeline */}
          <TraversalTimeline
            traversal={derived.traversal}
            edges={derived.edges}
            is_terminal={derived.is_terminal}
            current_node_type={derived.current_node_type}
            onEdgeSelect={(label) => onEdgeSelect(label)}
            edgeSubmitting={edgeSubmitting}
          />

          {/* Terminal review — shown when graph reaches "done" */}
          {derived.is_terminal && (
            <TerminalReview
              onComplete={onComplete}
              isCompleting={isCompleting}
            />
          )}
        </>
      )}

      {/* Recent completed/cancelled runs */}
      {hasRecentRuns && (
        <div className="workflow-timeline-history">
          {derived && <div className="workflow-timeline-history-divider" />}
          <p className="workflow-timeline-history-label">Recent runs</p>
          {recentRuns.map((run) => (
            <CompletedRunAccordion key={run.id} run={run} />
          ))}
        </div>
      )}
    </div>
  );
};

export default WorkflowTimeline;
