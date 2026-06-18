import { useState, type FC } from "react";
import type {
  WorkflowSSEState,
  WorkflowResponse,
  SkillRun,
} from "../api/types";
import "./WorkflowTimeline.css";

interface WorkflowTimelineProps {
  workflowState: WorkflowSSEState | null;
  recentRuns?: SkillRun[];
  polledWorkflow?: WorkflowResponse;
  onGateSubmit: (option: string, message?: string) => void;
  onCancel: () => void;
  onComplete?: () => void;
  gateSubmitting?: boolean;
  isCancelling?: boolean;
  isCompleting?: boolean;
}

/**
 * Derive a unified view from either the SSE workflow state or the polled
 * fallback. SSE state takes priority when available.
 */
function deriveStages(
  workflowState: WorkflowSSEState | null,
  polledWorkflow?: WorkflowResponse,
): {
  active: boolean;
  skill: string | null;
  stages: { name: string; status: string; summary?: string }[];
  gate?: WorkflowSSEState["gate"];
} | null {
  if (workflowState && workflowState.active) {
    return workflowState;
  }

  if (polledWorkflow && polledWorkflow.active) {
    const gateStage = polledWorkflow.stages.find((s) => s.status === "at_gate");
    return {
      active: true,
      skill: polledWorkflow.skill,
      stages: polledWorkflow.stages.map((s) => ({
        name: s.name,
        status: s.status,
        summary: s.summary ?? undefined,
      })),
      gate: gateStage?.gate
        ? {
            stage: gateStage.name,
            prompt: gateStage.gate.prompt,
            options: gateStage.gate.options,
          }
        : undefined,
    };
  }

  return null;
}

/**
 * Check if all stages are completed (skill is ready for user confirmation).
 */
function isReadyForCompletion(
  stages: { name: string; status: string }[],
): boolean {
  return stages.length > 0 && stages.every((s) => s.status === "completed");
}

// ── Stage Timeline (shared between active and accordion) ──────────────────

function StageTimeline({
  stages,
  gate,
  onGateSubmit,
  gateSubmitting,
}: {
  stages: { name: string; status: string; summary?: string }[];
  gate?: WorkflowSSEState["gate"];
  onGateSubmit?: (option: string) => void;
  gateSubmitting?: boolean;
}) {
  return (
    <div className="workflow-timeline-stages">
      {stages.map((stage, idx) => {
        const isLast = idx === stages.length - 1;
        const isGateStage = gate && gate.stage === stage.name;

        return (
          <div key={`${stage.name}-${idx}`} className="workflow-timeline-stage">
            {/* Indicator column */}
            <div className="workflow-timeline-indicator">
              <div
                className={`workflow-timeline-dot workflow-timeline-dot--${stage.status}`}
              >
                {stage.status === "completed" && "✓"}
              </div>
              {!isLast && (
                <div
                  className={`workflow-timeline-line${stage.status === "completed" ? " workflow-timeline-line--completed" : ""}`}
                />
              )}
            </div>

            {/* Content column */}
            <div className="workflow-timeline-content">
              <div className="workflow-timeline-stage-header">
                <p
                  className={`workflow-timeline-stage-name${stage.status === "pending" ? " workflow-timeline-stage-name--pending" : ""}`}
                >
                  {stage.name}
                </p>
                {stage.status !== "completed" && (
                  <span
                    className={`workflow-timeline-badge workflow-timeline-badge--${stage.status}`}
                  >
                    {stage.status === "at_gate"
                      ? "AT GATE"
                      : stage.status.toUpperCase()}
                  </span>
                )}
              </div>

              {/* Completed summary */}
              {stage.status === "completed" && stage.summary && (
                <p className="workflow-timeline-summary" title={stage.summary}>
                  {stage.summary}
                </p>
              )}

              {/* Running hint */}
              {stage.status === "running" && (
                <p className="workflow-timeline-hint">Agent is working…</p>
              )}

              {/* Gate UI */}
              {stage.status === "at_gate" &&
                isGateStage &&
                gate &&
                onGateSubmit && (
                  <div className="workflow-timeline-gate">
                    <p className="workflow-timeline-gate-prompt">
                      {gate.prompt}
                    </p>
                    <div className="workflow-timeline-gate-options">
                      {gate.options.map((opt) => (
                        <button
                          key={opt.value}
                          className="workflow-timeline-gate-btn"
                          disabled={gateSubmitting}
                          onClick={() => onGateSubmit(opt.value)}
                        >
                          {opt.label}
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

// ── Completed Run Accordion ───────────────────────────────────────────────

function CompletedRunAccordion({ run }: { run: SkillRun }) {
  const [expanded, setExpanded] = useState(false);
  const isCancelled = run.status === "cancelled";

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
          {run.status === "completed" ? "✓" : "✗"}
        </span>
      </button>
      {expanded && (
        <div className="workflow-accordion-body">
          <StageTimeline stages={run.stages} />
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
  onGateSubmit,
  onCancel,
  onComplete,
  gateSubmitting = false,
  isCancelling = false,
  isCompleting = false,
}) => {
  const derived = deriveStages(workflowState, polledWorkflow);
  const hasRecentRuns = recentRuns.length > 0;

  // Nothing to show
  if (!derived && !hasRecentRuns) return null;

  const allCompleted = derived ? isReadyForCompletion(derived.stages) : false;

  return (
    <div className="workflow-timeline">
      {/* Active workflow */}
      {derived && (
        <>
          {/* Header */}
          <div className="workflow-timeline-header">
            <h3 className="workflow-timeline-skill">
              {derived.skill ?? "Workflow"}
            </h3>
            {!allCompleted && (
              <button
                className="workflow-timeline-cancel"
                onClick={onCancel}
                disabled={isCancelling}
              >
                {isCancelling ? "Cancelling…" : "Cancel"}
              </button>
            )}
          </div>

          {/* Stage timeline */}
          <StageTimeline
            stages={derived.stages}
            gate={derived.gate}
            onGateSubmit={(option) => onGateSubmit(option)}
            gateSubmitting={gateSubmitting}
          />

          {/* Completion button — shown when all stages are done */}
          {allCompleted && onComplete && (
            <button
              className="workflow-timeline-complete"
              onClick={onComplete}
              disabled={isCompleting}
            >
              {isCompleting ? "Completing…" : "✓ Confirm Skill Completion"}
            </button>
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
