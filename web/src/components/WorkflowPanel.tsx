import type { WorkflowResponse } from "../api/types";
import StatusBadge from "./StatusBadge";
import GatePanel from "./GatePanel";
import "./WorkflowPanel.css";

interface WorkflowPanelProps {
  workflow: WorkflowResponse;
  onGateSubmit: (option: string, message?: string) => void;
  gateSubmitting?: boolean;
}

export default function WorkflowPanel({
  workflow,
  onGateSubmit,
  gateSubmitting = false,
}: WorkflowPanelProps) {
  if (!workflow.active && workflow.stages.length === 0) {
    return null;
  }

  return (
    <div className="workflow-panel">
      <div className="workflow-header">
        <span className="workflow-title">Workflow</span>
        {workflow.skill && (
          <span className="workflow-skill">Skill: {workflow.skill}</span>
        )}
      </div>
      <hr className="workflow-divider" />
      <div className="workflow-stages">
        {workflow.stages.map((stage, i) => {
          const isCurrent = i === workflow.stage_index;
          return (
            <div
              key={stage.name}
              className={`workflow-stage${isCurrent ? " workflow-stage--current" : ""}`}
            >
              <div className="workflow-stage-indicator">
                <div
                  className={`workflow-stage-dot workflow-stage-dot--${stage.status}`}
                />
                {i < workflow.stages.length - 1 && (
                  <div className="workflow-stage-line" />
                )}
              </div>
              <div className="workflow-stage-content">
                <div className="workflow-stage-header">
                  <span
                    className={`stage-name${isCurrent ? " stage-name--current" : ""}`}
                  >
                    {stage.name}
                  </span>
                  <StatusBadge status={stage.status} />
                </div>
                {stage.summary && (
                  <p className="stage-summary">{stage.summary}</p>
                )}
                {stage.status === "at_gate" && stage.gate && (
                  <div className="workflow-stage-gate">
                    <GatePanel
                      gate={stage.gate}
                      onSubmit={onGateSubmit}
                      disabled={gateSubmitting}
                    />
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
