"""Graph-based skill workflow engine.

Loads skill definitions from agent_skills/, manages workflow state in
thread.metadata, traverses the skill graph through edges, and builds
LLM prompts for the current node.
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

# Metadata key prefix
_META_SKILL = "workflow_skill"
_META_NODE = "workflow_node"
_META_STARTED_AT = "workflow_started_at"
_META_TRAVERSAL = "workflow_traversal"
_META_RUN_ID = "workflow_run_id"

_SUMMARY_MAX_LEN = 500


# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------


@dataclass
class GraphNode:
    """A node in the skill graph.

    type: 'system' — agent executes the directive.
          'user'   — harness waits for human input (review/decision).
    """

    name: str
    directive: str
    type: str = "system"  # "system" or "user"


@dataclass
class GraphEdge:
    """A labeled transition between nodes."""

    from_node: str
    to_node: str  # "done" is the terminal sentinel
    label: str


@dataclass
class SkillGraph:
    """The full skill graph, parsed from graph.yml."""

    initial: str
    nodes: dict[str, GraphNode]
    edges: list[GraphEdge]
    happy_path: list[str]  # computed at load time

    def outgoing_edges(self, node_name: str) -> list[GraphEdge]:
        """Return all edges leaving the given node."""
        return [e for e in self.edges if e.from_node == node_name]

    def is_final_node(self, node_name: str) -> bool:
        """True if this is a terminal node (no outgoing edges, or all edges go to 'done' sentinel).

        A node is terminal if:
        - It has no outgoing edges (it IS the final node, e.g. 'done'), OR
        - All outgoing edges go to the 'done' sentinel (legacy compat)
        """
        outgoing = self.outgoing_edges(node_name)
        if len(outgoing) == 0:
            return True
        return all(e.to_node == "done" for e in outgoing)

    def node_type(self, node_name: str) -> str:
        """Return the type of a node ('system' or 'user'). Defaults to 'system'."""
        node = self.nodes.get(node_name)
        return node.type if node else "system"


@dataclass
class TraversalEntry:
    """One visit to a graph node in the execution trace."""

    node: str
    status: str  # "in_progress" | "in_review" | "completed"
    started_at: str | None = None
    completed_at: str | None = None
    summary: str | None = None
    visit: int = 1  # which visit to this node (1st, 2nd, etc.)

    def to_dict(self) -> dict[str, Any]:
        return {
            "node": self.node,
            "status": self.status,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "summary": self.summary,
            "visit": self.visit,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> TraversalEntry:
        return cls(
            node=d["node"],
            status=d["status"],
            started_at=d.get("started_at"),
            completed_at=d.get("completed_at"),
            summary=d.get("summary"),
            visit=d.get("visit", 1),
        )


@dataclass
class SkillDefinition:
    """A loaded skill: SKILL.md content + optional graph."""

    name: str
    description: str
    instructions: str  # full SKILL.md content
    graph: SkillGraph | None  # parsed graph.yml, None for skills without a graph
    has_graph: bool

    # Legacy compat — will be removed once all code migrates
    @property
    def stages_config(self) -> dict[str, Any] | None:
        return None

    @property
    def has_stages(self) -> bool:
        return self.has_graph


@dataclass
class WorkflowState:
    """Snapshot of the current workflow state, hydrated from thread.metadata."""

    skill: str
    node: str  # current node name
    workflow_started_at: str
    traversal: list[TraversalEntry] = field(default_factory=list)
    run_id: str | None = None

    def to_metadata(self) -> dict[str, Any]:
        return {
            _META_SKILL: self.skill,
            _META_NODE: self.node,
            _META_STARTED_AT: self.workflow_started_at,
            _META_TRAVERSAL: [e.to_dict() for e in self.traversal],
            _META_RUN_ID: self.run_id,
        }

    @property
    def current_entry(self) -> TraversalEntry | None:
        """The most recent traversal entry (current node visit)."""
        return self.traversal[-1] if self.traversal else None

    # Legacy compat
    @property
    def stage(self) -> str:
        return self.node

    @property
    def stage_history(self) -> list[TraversalEntry]:
        return self.traversal


# ---------------------------------------------------------------------------
# Helper: _parse_frontmatter
# ---------------------------------------------------------------------------


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Extract YAML frontmatter from a SKILL.md file.

    Returns (frontmatter_dict, body_text). If no frontmatter found,
    returns ({}, full_text).
    """
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    try:
        fm = yaml.safe_load(parts[1]) or {}
    except yaml.YAMLError:
        fm = {}
    return fm, parts[2].strip()


# ---------------------------------------------------------------------------
# SkillLoader
# ---------------------------------------------------------------------------


class SkillLoader:
    """Loads and caches skill definitions from agent_skills/."""

    def __init__(self, skills_dir: Path | None = None) -> None:
        self._skills_dir = skills_dir or SKILLS_DIR
        self._cache: dict[str, SkillDefinition] | None = None

    def _load_graph(self, graph_path: Path) -> SkillGraph | None:
        """Parse a graph.yml into a SkillGraph."""
        if not graph_path.exists():
            return None
        try:
            raw = yaml.safe_load(graph_path.read_text(encoding="utf-8"))
        except Exception:
            log.exception("graph_parse_error", path=str(graph_path))
            return None

        initial = raw.get("initial")
        if not initial:
            return None

        # Parse nodes
        nodes: dict[str, GraphNode] = {}
        for name, node_data in raw.get("nodes", {}).items():
            nodes[name] = GraphNode(
                name=name,
                directive=node_data.get("directive", ""),
                type=node_data.get("type", "system"),
            )

        # Parse edges
        edges: list[GraphEdge] = []
        for edge_data in raw.get("edges", []):
            edges.append(
                GraphEdge(
                    from_node=edge_data["from"],
                    to_node=edge_data["to"],
                    label=edge_data.get("label", "Continue"),
                )
            )

        # Compute happy path: follow first edge from each node
        happy_path = _compute_happy_path(initial, nodes, edges)

        return SkillGraph(
            initial=initial,
            nodes=nodes,
            edges=edges,
            happy_path=happy_path,
        )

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

                # Load graph.yml (new format)
                graph = self._load_graph(entry / "graph.yml")

                name = fm.get("name", entry.name)
                skills[name] = SkillDefinition(
                    name=name,
                    description=fm.get("description", ""),
                    instructions=raw_text,
                    graph=graph,
                    has_graph=graph is not None,
                )
                log.debug("skill_loaded", skill=name, has_graph=graph is not None)
            except Exception:
                log.exception("skill_load_error", path=str(entry))

        return skills

    def _ensure_cache(self) -> dict[str, SkillDefinition]:
        if self._cache is None:
            self._cache = self._load_all()
        return self._cache

    def get_skill(self, name: str) -> SkillDefinition | None:
        return self._ensure_cache().get(name)

    def get_all_skills(self) -> list[SkillDefinition]:
        return list(self._ensure_cache().values())

    def invalidate_cache(self) -> None:
        self._cache = None


# ---------------------------------------------------------------------------
# Free functions
# ---------------------------------------------------------------------------


def _compute_happy_path(
    initial: str,
    nodes: dict[str, GraphNode],
    edges: list[GraphEdge],
) -> list[str]:
    """Compute the happy path by following the first edge from each node.

    Stops at "done" or when a cycle is detected.
    """
    path: list[str] = []
    visited: set[str] = set()
    current: str | None = initial

    while current and current != "done" and current not in visited:
        if current not in nodes:
            break
        visited.add(current)
        path.append(current)

        # Find first edge from this node
        outgoing = [e for e in edges if e.from_node == current]
        if not outgoing:
            break
        current = outgoing[0].to_node

    return path


# ---------------------------------------------------------------------------
# State helpers
# ---------------------------------------------------------------------------


def get_workflow_state(thread: Any) -> WorkflowState | None:
    """Read the current workflow state from thread.metadata."""
    meta = thread.metadata
    skill = meta.get(_META_SKILL)
    if not skill:
        return None

    raw_traversal = meta.get(_META_TRAVERSAL, [])
    return WorkflowState(
        skill=skill,
        node=meta.get(_META_NODE, ""),
        workflow_started_at=meta.get(_META_STARTED_AT, ""),
        traversal=[TraversalEntry.from_dict(t) for t in raw_traversal],
        run_id=meta.get(_META_RUN_ID),
    )


def set_workflow_state(thread: Any, state: WorkflowState) -> None:
    """Write workflow state into thread.metadata (in-memory only)."""
    thread.metadata.update(state.to_metadata())


def clear_workflow_state(thread: Any) -> None:
    """Remove all workflow keys from thread.metadata."""
    thread.metadata.pop(_META_SKILL, None)
    thread.metadata.pop(_META_NODE, None)
    thread.metadata.pop(_META_STARTED_AT, None)
    thread.metadata.pop(_META_RUN_ID, None)
    # Keep traversal intentionally for completed run display


def is_skill_active(thread: Any) -> bool:
    """Return True if a skill workflow is currently active on the thread."""
    return bool(thread.metadata.get(_META_SKILL))


async def _persist_metadata(thread: Any) -> None:
    """Flush thread.metadata to the SQLite store."""
    if thread._store is not None:
        await thread._store.update_thread_metadata(thread.id, thread.metadata)


# ---------------------------------------------------------------------------
# Utility helpers
# ---------------------------------------------------------------------------


def _truncate(text: str | None, max_len: int = _SUMMARY_MAX_LEN) -> str | None:
    if text is None:
        return None
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "\u2026"


def _last_assistant_content(thread: Any) -> str | None:
    """Extract the content of the most recent assistant message in history."""
    for msg in reversed(thread.history):
        if msg.get("role") == "assistant" and msg.get("content"):
            return msg["content"]
    return None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _latest_user_message(thread: Any) -> str:
    """Extract the content of the most recent user message in history."""
    for msg in reversed(thread.history):
        if msg.get("role") == "user" and msg.get("content"):
            return msg["content"]
    return ""


# ---------------------------------------------------------------------------
# activate_skill
# ---------------------------------------------------------------------------


async def activate_skill(
    thread: Any,
    skill_name: str,
    skill_loader: Any,
) -> WorkflowState:
    """Activate a skill on a thread.

    Sets up workflow metadata with the initial node from graph.yml.
    For skills without a graph, creates a single "running" node.

    Raises
    ------
    RuntimeError — if thread already has an active skill.
    ValueError — if skill not found.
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

    # Determine initial node
    if skill.has_graph and skill.graph:
        initial_node = skill.graph.initial
        happy_path = skill.graph.happy_path
    else:
        initial_node = "running"
        happy_path = [initial_node]

    initial_entry = TraversalEntry(
        node=initial_node,
        status="in_progress",
        started_at=now,
        visit=1,
    )

    state = WorkflowState(
        skill=skill_name,
        node=initial_node,
        workflow_started_at=now,
        traversal=[initial_entry],
        run_id=run_id,
    )

    set_workflow_state(thread, state)
    await _persist_metadata(thread)

    # Persist skill run to the store
    if thread._store is not None:
        traversal_json = json.dumps([e.to_dict() for e in state.traversal])
        await thread._store.create_skill_run(
            run_id, thread.id, skill_name, now, traversal_json
        )

    # Emit SSE event
    initial_node_type = (
        skill.graph.node_type(initial_node)
        if (skill.has_graph and skill.graph)
        else "system"
    )
    await thread.emit(
        "skill_activated",
        {
            "skill": skill_name,
            "initial_node": initial_node,
            "node_type": initial_node_type,
            "happy_path": happy_path,
            "traversal": [e.to_dict() for e in state.traversal],
        },
    )

    log.info(
        "skill_activated",
        thread=thread.id,
        skill=skill_name,
        initial_node=initial_node,
    )
    return state


# ---------------------------------------------------------------------------
# mark_node_complete
# ---------------------------------------------------------------------------


async def mark_node_complete(
    thread: Any,
    skill_loader: Any,
    summary: str | None = None,
) -> dict[str, Any]:
    """Mark the current node as complete.

    Called automatically by the harness (_drain_queue) when the agent
    runloop finishes a system-node directive. Transitions the current
    node from in_progress to in_review, persists state, and emits SSE
    events (node_completed + gate_reached) so the frontend shows the
    review/gate UI.

    Returns a dict describing what happened.
    """
    state = get_workflow_state(thread)
    if state is None:
        return {"error": "No active workflow on this thread"}

    entry = state.current_entry
    if entry is None:
        return {"error": "No current traversal entry"}

    if entry.status != "in_progress":
        return {
            "error": f"Current node '{entry.node}' is not in_progress (status: {entry.status})"
        }

    skill = skill_loader.get_skill(state.skill)
    if skill is None:
        return {"error": f"Skill '{state.skill}' not found"}

    now = _now_iso()
    entry.status = "in_review"
    entry.completed_at = now
    if summary:
        entry.summary = _truncate(summary)
    else:
        entry.summary = _truncate(_last_assistant_content(thread))

    set_workflow_state(thread, state)
    await _persist_metadata(thread)

    # Determine outgoing edges for the gate
    edges_data: list[dict[str, str]] = []
    is_terminal = False
    if skill.graph:
        outgoing = skill.graph.outgoing_edges(state.node)
        edges_data = [
            {
                "label": e.label,
                "to": e.to_node,
                "node_type": skill.graph.node_type(e.to_node),
            }
            for e in outgoing
        ]
        # A node is terminal if is_final_node returns True AND the 'done'
        # target is NOT a real node in the graph (it's the sentinel).
        # When 'done' IS a real node (ticket-updater style), the user still
        # needs to advance to it, so we show edges instead.
        is_terminal = skill.graph.is_final_node(state.node)
        if is_terminal:
            # Check if 'done' is a real node — if so, we still need edges
            # to let the user advance to it.
            done_is_real = "done" in skill.graph.nodes
            if done_is_real:
                # Not truly terminal yet — user must advance to the 'done'
                # node first, which will then show the terminal review.
                is_terminal = False
            else:
                # 'done' is just a sentinel — skip the edge buttons and
                # show the terminal review (satisfactory/not) directly.
                edges_data = []

    # Emit SSE — node is now in_review
    await thread.emit(
        "node_completed",
        {
            "node": state.node,
            "summary": entry.summary or "",
            "traversal": [e.to_dict() for e in state.traversal],
        },
    )

    if is_terminal:
        # Final system node with 'done' sentinel — go straight to the
        # terminal review UI (satisfactory / not satisfactory).
        await thread.emit(
            "terminal_review",
            {
                "skill": state.skill,
                "node": state.node,
                "traversal": [e.to_dict() for e in state.traversal],
            },
        )
    else:
        # Non-terminal node — show gate with edge options for the user
        # to choose how to proceed.
        await thread.emit(
            "gate_reached",
            {
                "node": state.node,
                "edges": edges_data,
                "is_terminal": False,
            },
        )

    log.info(
        "node_completed",
        thread=thread.id,
        skill=state.skill,
        node=state.node,
        is_terminal=is_terminal,
    )
    return {
        "action": "node_completed",
        "node": state.node,
        "is_terminal": is_terminal,
        "edges": edges_data,
    }


# ---------------------------------------------------------------------------
# traverse_edge
# ---------------------------------------------------------------------------


async def traverse_edge(
    thread: Any,
    edge_label: str,
    skill_loader: Any,
) -> str:
    """Traverse an edge from the current node based on user's selection.

    Returns the new node name, "done" if workflow complete, or "cancelled".

    Raises ValueError if no active workflow or edge not found.
    """
    state = get_workflow_state(thread)
    if state is None:
        raise ValueError("No active workflow on this thread")

    skill = skill_loader.get_skill(state.skill)
    if skill is None:
        raise ValueError(f"Skill '{state.skill}' not found")

    if not skill.graph:
        raise ValueError(f"Skill '{state.skill}' has no graph")

    # Find matching edge from current node
    outgoing = skill.graph.outgoing_edges(state.node)
    matched_edge: GraphEdge | None = None
    edge_lower = edge_label.lower().strip()
    for edge in outgoing:
        if edge.label == edge_label or edge.label.lower() == edge_lower:
            matched_edge = edge
            break

    if matched_edge is None:
        valid = [e.label for e in outgoing]
        raise ValueError(
            f"Edge '{edge_label}' not found from node '{state.node}'. "
            f"Valid edges: {valid}"
        )

    now = _now_iso()
    target = matched_edge.to_node

    # Mark current entry as completed
    entry = state.current_entry
    if entry and entry.status in ("in_review", "in_progress"):
        entry.status = "completed"

    # Handle "done" sentinel — only when 'done' is NOT a real node in the graph.
    # When 'done' IS a real node (e.g. a user-type terminal node), we advance
    # to it normally so it appears in the traversal timeline.
    done_is_real_node = target == "done" and target in skill.graph.nodes

    if target == "done" and not done_is_real_node:
        # Legacy path: "done" is a sentinel, not a graph node
        set_workflow_state(thread, state)
        await _persist_metadata(thread)

        await thread.emit(
            "terminal_review",
            {
                "skill": state.skill,
                "node": state.node,
                "traversal": [e.to_dict() for e in state.traversal],
            },
        )

        log.info(
            "workflow_reached_done",
            thread=thread.id,
            skill=state.skill,
            final_node=state.node,
        )
        return "done"

    # Advance to next node
    prev_node = state.node
    state.node = target

    # Calculate visit number for the new node
    prior_visits = sum(1 for t in state.traversal if t.node == target)
    state.traversal.append(
        TraversalEntry(
            node=target,
            status="in_progress",
            started_at=now,
            visit=prior_visits + 1,
        )
    )

    set_workflow_state(thread, state)
    await _persist_metadata(thread)

    # Determine the type of the target node
    target_node_type = skill.graph.node_type(target)

    # Emit SSE
    await thread.emit(
        "node_advanced",
        {
            "from_node": prev_node,
            "to_node": target,
            "node_type": target_node_type,
            "traversal": [e.to_dict() for e in state.traversal],
        },
    )

    # If the target is a terminal user node, emit terminal_review so the
    # frontend shows the completion UI
    if skill.graph.is_final_node(target) and target_node_type == "user":
        await thread.emit(
            "terminal_review",
            {
                "skill": state.skill,
                "node": target,
                "traversal": [e.to_dict() for e in state.traversal],
            },
        )

    log.info(
        "edge_traversed",
        thread=thread.id,
        skill=state.skill,
        from_node=prev_node,
        to_node=target,
        edge_label=matched_edge.label,
    )
    return target


# ---------------------------------------------------------------------------
# complete_skill
# ---------------------------------------------------------------------------


async def complete_skill(
    thread: Any,
    approved: bool,
    feedback: str | None = None,
) -> dict[str, Any]:
    """Complete the skill after terminal review.

    Called when user confirms (or rejects) the workflow result.
    The workflow must be at a terminal node (in_review or in_progress)
    for this to succeed.
    """
    state = get_workflow_state(thread)
    if state is None:
        return {"error": "No active workflow on this thread"}

    # Guard: the workflow must be at a terminal node to be completable.
    # This prevents completing a workflow that's still mid-execution.
    entry = state.current_entry
    if entry is None:
        return {"error": "No current traversal entry"}
    if entry.status == "completed":
        return {"error": "Current node is already completed"}

    now = _now_iso()
    run_id = state.run_id
    skill_name = state.skill
    status = "completed" if approved else "completed_with_issues"

    # Only finalize traversal entries that are not already completed.
    # The current (final) node will be in_review or in_progress at this
    # point — mark it completed so the history shows all-green.
    # Entries that were already completed by prior edge traversals are
    # left untouched (their timestamps and summaries are preserved).
    for entry in state.traversal:
        if entry.status != "completed":
            entry.status = "completed"
            if not entry.completed_at:
                entry.completed_at = now

    # Persist skill run
    if thread._store is not None and run_id:
        traversal_json = json.dumps([e.to_dict() for e in state.traversal])
        await thread._store.complete_skill_run(
            run_id, now, traversal_json, status=status, feedback=feedback
        )

    # Clear workflow state
    clear_workflow_state(thread)
    await _persist_metadata(thread)

    # Inject system context (no runloop trigger)
    if approved:
        ctx_msg = (
            f"[SYSTEM] User confirmed skill '{skill_name}' completed successfully."
        )
    else:
        ctx_msg = f"[SYSTEM] User marked skill '{skill_name}' as completed with issues."
        if feedback:
            ctx_msg += f" Feedback: {feedback}"
    await thread.add_message("user", ctx_msg)

    # Emit SSE
    await thread.emit(
        "skill_completed",
        {
            "skill": skill_name,
            "run_id": run_id,
            "approved": approved,
            "feedback": feedback,
            "traversal": [e.to_dict() for e in state.traversal],
        },
    )

    log.info(
        "skill_completed",
        thread=thread.id,
        skill=skill_name,
        approved=approved,
    )
    return {"skill": skill_name, "status": status, "approved": approved}


# ---------------------------------------------------------------------------
# build_skill_prompt
# ---------------------------------------------------------------------------


def build_skill_prompt(
    thread: Any,
    skill_loader: Any,
) -> tuple[str, str | None] | None:
    """Build the system prompt and node directive for the current node.

    Returns (system_prompt, node_directive) or None if no skill active.
    """
    state = get_workflow_state(thread)
    if state is None:
        return None

    skill = skill_loader.get_skill(state.skill)
    if skill is None:
        log.warning("active_skill_not_found", skill=state.skill, thread=thread.id)
        return None

    # Skill without a graph — just return instructions, no directive
    if not skill.has_graph or skill.graph is None:
        return skill.instructions, None

    # Get current node definition
    node_def = skill.graph.nodes.get(state.node)

    # User nodes don't need agent directives — the harness handles them
    if node_def is not None and node_def.type == "user":
        return None

    if node_def is None:
        log.warning(
            "node_not_found",
            node=state.node,
            skill=state.skill,
            thread=thread.id,
        )
        return skill.instructions, None

    # Build the directive
    directive = node_def.directive

    # Substitute {user_message} with the latest user message
    latest_user_msg = _latest_user_message(thread)
    directive = directive.replace("{user_message}", latest_user_msg)

    # Get context from previous traversal entries
    prev_context = _build_traversal_context(state)

    # Build the directive block that gets injected as pre_user_content.
    # The harness auto-advances the workflow when the runloop completes,
    # so there's no need to instruct the agent to call any tool.
    # The agent just does the work described in the directive and stops.
    node_directive = (
        "--- WORKFLOW STATE ---\n"
        f"Skill: {state.skill}\n"
        f"Current node: {state.node}\n"
        f"{prev_context}\n"
        "\n"
        "Complete the work described in the directive below. "
        "When you are done, simply stop — the system will automatically "
        "advance the workflow to the next step.\n"
        "Do NOT proceed to other steps or call any workflow tools.\n"
        "\n"
        "=== NODE DIRECTIVE (FOLLOW THIS EXACTLY) ===\n"
        f"{directive}"
        "=== END DIRECTIVE ===\n"
        "--- END WORKFLOW STATE ---"
    )

    return skill.instructions, node_directive


# ---------------------------------------------------------------------------
# _build_traversal_context
# ---------------------------------------------------------------------------


def _build_traversal_context(state: WorkflowState) -> str:
    """Build context string from previous traversal entries."""
    if len(state.traversal) <= 1:
        return "Previous context: (none \u2014 this is the first step)"

    lines = ["Previous steps:"]
    for entry in state.traversal[:-1]:  # all except current
        status_mark = "\u2713" if entry.status == "completed" else "\u2022"
        summary_text = f" \u2014 {entry.summary}" if entry.summary else ""
        lines.append(f"  {status_mark} {entry.node}{summary_text}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Legacy compat: derive_happy_path
# ---------------------------------------------------------------------------


def derive_happy_path(stages_config: dict[str, Any]) -> list[str]:
    """Legacy compat — derive happy path from old stages.yaml format.

    DEPRECATED: Use SkillGraph.happy_path instead.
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
            break
        current = gate[0].get("next")

    return path
