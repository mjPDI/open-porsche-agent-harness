"""
Workflow stage machine — core module.

Loads skill definitions from ``agent_skills/``, manages workflow state
in ``thread.metadata``, advances stages through gates, and builds LLM
prompts for the current stage.

Components
----------
- **SkillLoader** — reads and caches SKILL.md + stages.yaml.
- **StageState** — pure read/write helpers for ``thread.metadata``.
- **StageAdvancer** — ``advance_stage()`` moves the machine forward.
- **PromptBuilder** — ``build_skill_prompt()`` assembles system + directive.
- **activate_skill** — initialises workflow state on a thread.
- **derive_happy_path** — linearises the stage graph for progress bars.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import structlog
import yaml

from .config import PROJECT_ROOT

log = structlog.get_logger()

SKILLS_DIR = PROJECT_ROOT / "agent_skills"

# Metadata key prefix — avoids collisions with other metadata like mcp_servers.
_META_SKILL = "workflow_skill"
_META_STAGE = "workflow_stage"
_META_STARTED_AT = "workflow_started_at"
_META_HISTORY = "workflow_stage_history"
_META_RUN_ID = "workflow_run_id"

# Maximum length for stage summaries stored in history.
_SUMMARY_MAX_LEN = 500


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class SkillDefinition:
    """A loaded skill: SKILL.md content + optional stages.yaml."""

    name: str
    description: str
    instructions: str  # full SKILL.md content (including frontmatter)
    stages_config: dict[str, Any] | None  # parsed stages.yaml, None for single-shot
    has_stages: bool


@dataclass
class StageHistoryEntry:
    """One stage's execution record, stored in ``thread.metadata``."""

    name: str
    status: str  # "completed" | "running" | "at_gate" | "pending"
    started_at: str | None = None
    completed_at: str | None = None
    summary: str | None = None  # truncated to _SUMMARY_MAX_LEN

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "summary": self.summary,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> StageHistoryEntry:
        return cls(
            name=d["name"],
            status=d["status"],
            started_at=d.get("started_at"),
            completed_at=d.get("completed_at"),
            summary=d.get("summary"),
        )


@dataclass
class WorkflowState:
    """Snapshot of the current workflow state, hydrated from ``thread.metadata``."""

    skill: str
    stage: str
    workflow_started_at: str  # ISO 8601
    stage_history: list[StageHistoryEntry] = field(default_factory=list)
    run_id: str | None = None

    def to_metadata(self) -> dict[str, Any]:
        """Return the workflow-specific metadata keys (for merging into thread.metadata)."""
        return {
            _META_SKILL: self.skill,
            _META_STAGE: self.stage,
            _META_STARTED_AT: self.workflow_started_at,
            _META_HISTORY: [e.to_dict() for e in self.stage_history],
            _META_RUN_ID: self.run_id,
        }


# ---------------------------------------------------------------------------
# 1. SkillLoader
# ---------------------------------------------------------------------------


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Parse YAML frontmatter from a markdown file.

    Returns ``(frontmatter_dict, body)`` where *body* is everything after
    the closing ``---`` marker.  Mirrors the logic in ``skill_routes.py``.
    """
    if not text.startswith("---"):
        return {}, text
    end = text.find("---", 3)
    if end == -1:
        return {}, text
    frontmatter = text[3:end].strip()
    body = text[end + 3 :].strip()
    return yaml.safe_load(frontmatter) or {}, body


class SkillLoader:
    """Loads and caches skill definitions from ``agent_skills/``."""

    def __init__(self, skills_dir: Path | None = None) -> None:
        self._skills_dir = skills_dir or SKILLS_DIR
        self._cache: dict[str, SkillDefinition] | None = None

    # -- internal -----------------------------------------------------------

    def _load_all(self) -> dict[str, SkillDefinition]:
        """Scan the skills directory and build the cache."""
        skills: dict[str, SkillDefinition] = {}

        if not self._skills_dir.exists():
            log.warning("skills_dir_missing", path=str(self._skills_dir))
            return skills

        for entry in sorted(self._skills_dir.iterdir(), key=lambda p: p.name):
            if not entry.is_dir():
                continue
            skill_md_path = entry / "SKILL.md"
            if not skill_md_path.exists():
                continue

            try:
                raw_text = skill_md_path.read_text(encoding="utf-8")
                fm, _body = _parse_frontmatter(raw_text)

                stages_config: dict[str, Any] | None = None
                stages_path = entry / "stages.yaml"
                if stages_path.exists():
                    stages_config = yaml.safe_load(
                        stages_path.read_text(encoding="utf-8")
                    )

                name = fm.get("name", entry.name)
                skills[name] = SkillDefinition(
                    name=name,
                    description=fm.get("description", ""),
                    instructions=raw_text,
                    stages_config=stages_config,
                    has_stages=stages_config is not None,
                )
                log.debug(
                    "skill_loaded", skill=name, has_stages=stages_config is not None
                )
            except Exception:
                log.exception("skill_load_error", path=str(entry))

        return skills

    def _ensure_cache(self) -> dict[str, SkillDefinition]:
        if self._cache is None:
            self._cache = self._load_all()
        return self._cache

    # -- public API ---------------------------------------------------------

    def get_skill(self, name: str) -> SkillDefinition | None:
        """Return a single skill definition by name, or ``None``."""
        return self._ensure_cache().get(name)

    def get_all_skills(self) -> list[SkillDefinition]:
        """Return all discovered skill definitions."""
        return list(self._ensure_cache().values())

    def invalidate_cache(self) -> None:
        """Force a re-scan on the next access."""
        self._cache = None


# ---------------------------------------------------------------------------
# 2. StageState — pure helpers for thread.metadata
# ---------------------------------------------------------------------------


def get_workflow_state(thread: Any) -> WorkflowState | None:
    """Read the current workflow state from *thread.metadata*.

    Returns ``None`` if no skill is active on the thread.
    """
    meta = thread.metadata
    skill = meta.get(_META_SKILL)
    if not skill:
        return None

    raw_history = meta.get(_META_HISTORY, [])
    return WorkflowState(
        skill=skill,
        stage=meta.get(_META_STAGE, ""),
        workflow_started_at=meta.get(_META_STARTED_AT, ""),
        stage_history=[StageHistoryEntry.from_dict(h) for h in raw_history],
        run_id=meta.get(_META_RUN_ID),
    )


def set_workflow_state(thread: Any, state: WorkflowState) -> None:
    """Write workflow state into *thread.metadata* (in-memory only).

    Call ``_persist_metadata`` afterward to flush to SQLite.
    """
    thread.metadata.update(state.to_metadata())


def clear_workflow_state(thread: Any) -> None:
    """Remove all ``workflow_*`` keys from *thread.metadata* (in-memory).

    Stage history is preserved under ``workflow_stage_history`` so the UI
    can still display the completed run.
    """
    thread.metadata.pop(_META_SKILL, None)
    thread.metadata.pop(_META_STAGE, None)
    thread.metadata.pop(_META_STARTED_AT, None)
    thread.metadata.pop(_META_RUN_ID, None)
    # Keep stage_history intentionally — see design doc §DELETE /threads/{id}/skill


def is_skill_active(thread: Any) -> bool:
    """Return ``True`` if a skill workflow is currently active on the thread."""
    return bool(thread.metadata.get(_META_SKILL))


# ---------------------------------------------------------------------------
# Internal persistence helper
# ---------------------------------------------------------------------------


async def _persist_metadata(thread: Any) -> None:
    """Flush ``thread.metadata`` to the SQLite store (if available)."""
    if thread._store is not None:
        await thread._store.update_thread_metadata(thread.id, thread.metadata)


# ---------------------------------------------------------------------------
# 3. StageAdvancer
# ---------------------------------------------------------------------------


def _truncate(text: str | None, max_len: int = _SUMMARY_MAX_LEN) -> str | None:
    """Truncate *text* to *max_len* characters, appending '…' if trimmed."""
    if text is None:
        return None
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "…"


def _last_assistant_content(thread: Any) -> str | None:
    """Extract the content of the most recent assistant message in history."""
    for msg in reversed(thread.history):
        if msg.get("role") == "assistant" and msg.get("content"):
            return msg["content"]
    return None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def advance_stage(
    thread: Any,
    option_value: str,
    message: str | None,
    skill_loader: Any,
) -> str:
    """Advance to the next stage based on a gate response.

    Returns the new stage name, or ``"done"`` if the workflow is complete.
    Updates ``thread.metadata`` and persists to the store.

    Raises
    ------
    ValueError
        If no active workflow, the skill cannot be loaded, or the gate
        option is not recognised.
    """
    state = get_workflow_state(thread)
    if state is None:
        raise ValueError("No active workflow on this thread")

    skill = skill_loader.get_skill(state.skill)
    if skill is None:
        raise ValueError(f"Skill '{state.skill}' not found")

    if skill.stages_config is None:
        raise ValueError(f"Skill '{state.skill}' has no stages_config")

    stages = skill.stages_config.get("stages", {})
    current_stage_def = stages.get(state.stage)
    if current_stage_def is None:
        raise ValueError(f"Stage '{state.stage}' not found in skill '{state.skill}'")

    gate = current_stage_def.get("gate", [])
    if not gate:
        raise ValueError(f"Stage '{state.stage}' has no gate options")

    # Find the matching gate option — match on label, next, or fuzzy match
    # against the label (handles agent-generated values like "cancel" matching
    # "❌ Cancel" from stages.yaml).
    matched_option: dict[str, Any] | None = None
    option_lower = option_value.lower().strip()
    for opt in gate:
        label = opt.get("label", "")
        nxt = opt.get("next", "")
        if (
            label == option_value
            or nxt == option_value
            or option_lower == nxt.lower()
            or option_lower in label.lower()
        ):
            matched_option = opt
            break

    if matched_option is None:
        valid = [o.get("label", "") for o in gate]
        raise ValueError(
            f"Gate option '{option_value}' not recognised. Valid options: {valid}"
        )

    next_stage = matched_option["next"]
    now = _now_iso()

    # --- Complete current stage in history --------------------------------

    summary = _truncate(_last_assistant_content(thread))
    for entry in state.stage_history:
        if entry.name == state.stage and entry.status in ("running", "at_gate"):
            entry.completed_at = now
            entry.status = "completed"
            entry.summary = summary
            break

    # --- Handle "done" — workflow complete or cancelled ----------------------

    if next_stage == "done":
        # Determine if this is a cancellation based on the option label
        label_lower = matched_option.get("label", "").lower()
        is_cancel = any(
            kw in label_lower for kw in ("cancel", "❌", "abort", "stop", "skip")
        )

        set_workflow_state(thread, state)  # persist the completed entry
        clear_workflow_state(thread)
        await _persist_metadata(thread)

        if is_cancel:
            await thread.emit(
                "skill_cancelled",
                {"skill": state.skill, "run_id": state.run_id},
            )
            log.info(
                "workflow_cancelled_via_gate",
                thread=thread.id,
                skill=state.skill,
                final_stage=state.stage,
                option=matched_option.get("label", ""),
            )
            return "cancelled"
        else:
            await thread.emit(
                "skill_completed",
                {
                    "skill": state.skill,
                    "run_id": state.run_id,
                    "stages_completed": len(
                        [e for e in state.stage_history if e.status == "completed"]
                    ),
                },
            )
            log.info(
                "workflow_completed",
                thread=thread.id,
                skill=state.skill,
                final_stage=state.stage,
            )
            return "done"

    # --- Advance to the next stage ----------------------------------------

    prev_stage = state.stage
    state.stage = next_stage
    state.stage_history.append(
        StageHistoryEntry(
            name=next_stage,
            status="running",
            started_at=now,
        )
    )
    set_workflow_state(thread, state)
    await _persist_metadata(thread)

    # Emit SSE
    await thread.emit(
        "stage_advanced",
        {
            "from_stage": prev_stage,
            "to_stage": next_stage,
            "index": len(state.stage_history) - 1,
        },
    )

    log.info(
        "stage_advanced",
        thread=thread.id,
        skill=state.skill,
        from_stage=current_stage_def,
        to_stage=next_stage,
    )
    return next_stage


# ---------------------------------------------------------------------------
# 4. PromptBuilder
# ---------------------------------------------------------------------------


def build_skill_prompt(
    thread: Any,
    skill_loader: Any,
) -> tuple[str, str | None] | None:
    """Build the system prompt and stage directive for the current stage.

    Returns
    -------
    ``(system_prompt, stage_directive)``
        *system_prompt* is the SKILL.md content.  *stage_directive* is a
        user-message string wrapping the stage's directive and workflow
        context, or ``None`` for single-shot skills.
    ``None``
        If no skill is active on the thread.
    """
    state = get_workflow_state(thread)
    if state is None:
        return None

    skill = skill_loader.get_skill(state.skill)
    if skill is None:
        log.warning("active_skill_not_found", skill=state.skill, thread=thread.id)
        return None

    # --- Single-shot skill (no stages.yaml) --------------------------------

    if not skill.has_stages or skill.stages_config is None:
        return skill.instructions, None

    # --- Multi-stage skill -------------------------------------------------

    stages = skill.stages_config.get("stages", {})
    stage_def = stages.get(state.stage)
    if stage_def is None:
        log.warning(
            "stage_not_found",
            stage=state.stage,
            skill=state.skill,
            thread=thread.id,
        )
        return skill.instructions, None

    # Delegation: if the stage references a different skill, use that
    # skill's instructions as the system prompt instead.
    system_prompt = skill.instructions
    delegated_skill_name = stage_def.get("skill")
    if delegated_skill_name:
        delegated = skill_loader.get_skill(delegated_skill_name)
        if delegated:
            system_prompt = delegated.instructions
        else:
            log.warning(
                "delegated_skill_not_found",
                delegated=delegated_skill_name,
                parent_skill=state.skill,
                thread=thread.id,
            )

    # Build the raw directive from stages.yaml.
    directive: str = stage_def.get("directive", "")

    # Substitute {user_message} with the latest user message.
    latest_user_msg = _latest_user_message(thread)
    directive = directive.replace("{user_message}", latest_user_msg)

    # Get the last output summary from stage_history for context.
    last_output = _last_output_summary(state)

    # Build list of all stage names for the agent's awareness
    all_stages = list(stages.keys())

    stage_directive = (
        "--- WORKFLOW STATE ---\n"
        f"Skill: {state.skill}\n"
        f"Current stage: {state.stage}\n"
        f"All stages: {all_stages}\n"
        f"Previous output: {last_output}\n"
        "\n"
        "IMPORTANT: Use the `update_workflow` tool to signal your progress:\n"
        "- When you finish this stage's work, call update_workflow with status='at_gate' "
        "and a gate object to present choices to the user.\n"
        "- The gate prompt and options should match what the directive tells you to present.\n"
        "- When presenting a gate, STOP generating text after the tool call — "
        "wait for the user's response.\n"
        "\n"
        "=== STAGE DIRECTIVE (FOLLOW THIS EXACTLY) ===\n"
        f"{directive}"
        "=== END DIRECTIVE ===\n"
        "--- END WORKFLOW STATE ---"
    )

    return system_prompt, stage_directive


def _latest_user_message(thread: Any) -> str:
    """Extract the content of the most recent user message in history."""
    for msg in reversed(thread.history):
        if msg.get("role") == "user" and msg.get("content"):
            return msg["content"]
    return ""


def _last_output_summary(state: WorkflowState) -> str:
    """Get the summary from the most recently completed stage in history."""
    for entry in reversed(state.stage_history):
        if entry.status == "completed" and entry.summary:
            return entry.summary
    return "(none — this is the first stage)"


# ---------------------------------------------------------------------------
# 5. derive_happy_path
# ---------------------------------------------------------------------------


def derive_happy_path(stages_config: dict[str, Any]) -> list[str]:
    """Derive the linear happy path from a ``stages.yaml`` config.

    Follows ``initial_stage`` → first gate option's ``next`` at each step.
    Stops at ``"done"`` or when a cycle is detected.

    Used by ``GET /threads/{id}/workflow`` to build the stages array for
    the UI progress bar.
    """
    stages = stages_config.get("stages", {})
    initial = stages_config.get("initial_stage")
    if not initial or initial not in stages:
        return []

    path: list[str] = []
    visited: set[str] = set()
    current: str | None = initial

    while current and current != "done" and current not in visited:
        if current not in stages:
            break
        visited.add(current)
        path.append(current)

        gate = stages[current].get("gate", [])
        if not gate:
            # Terminal stage — no gate means the stage completes the workflow.
            break

        # Follow the first gate option's "next".
        current = gate[0].get("next")

    return path


# ---------------------------------------------------------------------------
# 6. activate_skill
# ---------------------------------------------------------------------------


async def activate_skill(
    thread: Any,
    skill_name: str,
    skill_loader: Any,
) -> WorkflowState:
    """Activate a skill on a thread.

    Sets up workflow metadata with the initial stage from ``stages.yaml``
    (or ``"running"`` for single-shot skills without stages).

    Raises
    ------
    RuntimeError
        If the thread already has an active skill.
    ValueError
        If the skill is not found.
    """
    if is_skill_active(thread):
        active = thread.metadata.get(_META_SKILL, "unknown")
        raise RuntimeError(
            f"Thread '{thread.id}' already has an active skill: '{active}'. "
            "Deactivate it first."
        )

    skill = skill_loader.get_skill(skill_name)
    if skill is None:
        raise ValueError(f"Skill '{skill_name}' not found")

    now = _now_iso()
    run_id = uuid.uuid4().hex

    # Determine initial stage.
    if skill.has_stages and skill.stages_config:
        initial_stage = skill.stages_config.get("initial_stage", "running")
    else:
        initial_stage = "running"

    initial_entry = StageHistoryEntry(
        name=initial_stage,
        status="running",
        started_at=now,
    )

    state = WorkflowState(
        skill=skill_name,
        stage=initial_stage,
        workflow_started_at=now,
        stage_history=[initial_entry],
        run_id=run_id,
    )

    set_workflow_state(thread, state)
    await _persist_metadata(thread)

    # Persist skill run to the store
    if thread._store is not None:
        stages_json = json.dumps([e.to_dict() for e in state.stage_history])
        await thread._store.create_skill_run(
            run_id, thread.id, skill_name, now, stages_json
        )

    # Emit SSE event
    happy_path = (
        derive_happy_path(skill.stages_config)
        if skill.stages_config
        else [initial_stage]
    )
    await thread.emit(
        "skill_activated",
        {
            "skill": skill_name,
            "initial_stage": initial_stage,
            "stages": happy_path,
        },
    )

    log.info(
        "skill_activated",
        thread=thread.id,
        skill=skill_name,
        initial_stage=initial_stage,
    )
    return state
