import { useState } from "react";
import { useSkills, useSkill } from "../api/hooks";
import Markdown from "../components/Markdown";
import "./SkillsPage.css";

function parseDescription(desc: string): {
  trigger: string;
  keywords: string[];
} {
  const kw = desc.match(/Keywords?:\s*(.+)\.?$/i);
  const keywords = kw
    ? kw[1].split(",").map((k) => k.trim().replace(/\.$/, ""))
    : [];
  const trigger = desc
    .replace(/Keywords?:\s*.+\.?$/i, "")
    .replace(/^Use when:\s*/i, "")
    .trim()
    .replace(/\.$/, "");
  return { trigger, keywords };
}

export default function SkillsPage() {
  const { data: skills, isLoading, error } = useSkills();
  const [expandedSkill, setExpandedSkill] = useState<string | undefined>();
  const { data: skillDetail, isLoading: detailLoading } =
    useSkill(expandedSkill);

  if (isLoading) {
    return (
      <div className="page-center" role="status" aria-busy="true">
        <div className="spinner" aria-label="Loading skills">
          Loading…
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="page-center">
        <p className="error-text">Failed to load skills: {error.message}</p>
      </div>
    );
  }

  return (
    <div className="skills-page">
      <h1 className="page-title">Skills</h1>

      {!skills || skills.length === 0 ? (
        <p className="muted-text">No skills available.</p>
      ) : (
        <div className="skills-list">
          {skills.map((skill) => {
            const isExpanded = expandedSkill === skill.name;
            const { trigger, keywords } = parseDescription(skill.description);
            return (
              <div key={skill.name} className="skill-card">
                <div
                  className="skill-card-header"
                  onClick={() =>
                    setExpandedSkill(isExpanded ? undefined : skill.name)
                  }
                >
                  <div className="skill-card-info">
                    <span className="skill-name">{skill.name}</span>
                    <span className="skill-description">{trigger}</span>
                    {keywords.length > 0 && (
                      <div className="skill-keywords">
                        {keywords.map((kw) => (
                          <span key={kw} className="skill-keyword">
                            {kw}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                  <div className="skill-card-badges">
                    {skill.has_stages && (
                      <span className="status-tag status-tag--info">
                        Staged
                      </span>
                    )}
                    <button
                      className="btn btn-icon"
                      aria-label={isExpanded ? "Collapse" : "Expand"}
                    >
                      {isExpanded ? "▲" : "▼"}
                    </button>
                  </div>
                </div>

                {isExpanded && (
                  <div className="skill-card-detail">
                    <hr className="skill-divider" />
                    {detailLoading ? (
                      <div
                        className="spinner"
                        role="status"
                        aria-busy="true"
                        aria-label="Loading detail"
                      >
                        Loading…
                      </div>
                    ) : skillDetail ? (
                      <div className="skill-detail-content">
                        <span className="detail-label">Instructions</span>
                        <Markdown className="skill-instructions">
                          {skillDetail.instructions}
                        </Markdown>
                        {skillDetail.stages && (
                          <>
                            <span className="detail-label">Stage Config</span>
                            <pre className="skill-stages-json">
                              {JSON.stringify(skillDetail.stages, null, 2)}
                            </pre>
                          </>
                        )}
                      </div>
                    ) : (
                      <p className="muted-text">No detail available.</p>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
