import { useState } from "react";
import { useSkills } from "../api/hooks";
import type { WorkflowResponse } from "../api/types";
import "./SkillActivator.css";

interface SkillActivatorProps {
  workflow: WorkflowResponse | undefined;
  onActivate: (skill: string) => void;
  onDeactivate: () => void;
  isActivating?: boolean;
  isDeactivating?: boolean;
}

export default function SkillActivator({
  workflow,
  onActivate,
  onDeactivate,
  isActivating = false,
  isDeactivating = false,
}: SkillActivatorProps) {
  const { data: skills } = useSkills();
  const [selected, setSelected] = useState("");

  const hasActive = workflow?.active === true;

  if (hasActive) {
    return (
      <div className="skill-activator">
        <h3 className="skill-activator-title">Active Skill</h3>
        <div className="skill-activator-active">
          <div className="skill-activator-active-info">
            <span className="skill-activator-active-name">
              {workflow.skill}
            </span>
            <span className="skill-activator-active-stage">
              Node: {workflow.current_node ?? "—"}
            </span>
          </div>
          <button
            className="btn btn-danger btn-sm"
            onClick={onDeactivate}
            disabled={isDeactivating}
          >
            {isDeactivating ? "Cancelling…" : "Cancel Skill"}
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="skill-activator">
      <h3 className="skill-activator-title">Activate Skill</h3>
      <p className="skill-activator-hint">
        Choose a skill to run on this thread.
      </p>
      <div className="skill-activator-form">
        <select
          className="skill-activator-select"
          value={selected}
          onChange={(e) => setSelected(e.target.value)}
          disabled={isActivating || !skills || skills.length === 0}
        >
          <option value="">Select a skill…</option>
          {skills?.map((s) => (
            <option key={s.name} value={s.name}>
              {s.name}
            </option>
          ))}
        </select>
        <button
          className="btn btn-primary btn-sm"
          onClick={() => {
            if (selected) {
              onActivate(selected);
              setSelected("");
            }
          }}
          disabled={!selected || isActivating}
        >
          {isActivating ? "Activating…" : "Activate"}
        </button>
      </div>
    </div>
  );
}
