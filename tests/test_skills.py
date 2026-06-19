"""
Comprehensive unit tests for src.skills module (graph-based model).

Tests:
1. SkillLoader — caching, invalidation, skill discovery
2. TraversalEntry — to_dict/from_dict serialization
3. WorkflowState — to_metadata serialization
4. get_workflow_state / set_workflow_state / clear_workflow_state — metadata read/write
5. is_skill_active — detection logic
6. derive_happy_path — legacy compat linearizing stage graphs
7. _compute_happy_path — graph-based happy path computation
8. build_skill_prompt — prompt assembly from graph nodes + context

Does NOT test:
- mark_node_complete (async integration)
- traverse_edge (async integration)
- complete_skill (async integration)
- activate_skill (async integration)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from src.skills import (
    GraphEdge,
    GraphNode,
    SkillDefinition,
    SkillGraph,
    SkillLoader,
    TraversalEntry,
    WorkflowState,
    _compute_happy_path,
    build_skill_prompt,
    clear_workflow_state,
    derive_happy_path,
    get_workflow_state,
    is_skill_active,
    set_workflow_state,
)

# ============================================================================
# Fixtures — Mock Thread, Skill Definitions, Workflow States
# ============================================================================


@dataclass
class MockThread:
    """Minimal mock of Thread for testing skills."""

    id: str
    metadata: dict[str, Any]
    history: list[dict[str, Any]]
    _store: Any = None


@pytest.fixture
def mock_thread():
    """Create a bare thread with no metadata or history."""
    return MockThread(id="t-1", metadata={}, history=[])


@pytest.fixture
def mock_thread_with_history():
    """Create a thread with user and assistant messages."""
    return MockThread(
        id="t-2",
        metadata={},
        history=[
            {"role": "user", "content": "Please summarize the standup"},
            {
                "role": "assistant",
                "content": "I'll summarize the standup transcript.",
            },
            {"role": "user", "content": "Thanks, here's the transcript:\n..."},
            {
                "role": "assistant",
                "content": "Here's the summary:\n\n## Per-Person Updates\n...",
            },
        ],
    )


@pytest.fixture
def skill_with_graph() -> SkillDefinition:
    """A skill with a graph-based workflow (multi-node)."""
    nodes = {
        "node_one": GraphNode(name="node_one", directive="Do node one. {user_message}"),
        "node_two": GraphNode(name="node_two", directive="Do node two."),
    }
    edges = [
        GraphEdge(from_node="node_one", to_node="node_two", label="Next"),
        GraphEdge(from_node="node_one", to_node="done", label="Skip"),
        GraphEdge(from_node="node_two", to_node="done", label="Finish"),
    ]
    graph = SkillGraph(
        initial="node_one",
        nodes=nodes,
        edges=edges,
        happy_path=["node_one", "node_two"],
    )
    return SkillDefinition(
        name="test-workflow",
        description="Test workflow skill with graph",
        instructions="---\nname: test-workflow\n---\n\n# Test Workflow\n\nMulti-node skill.",
        graph=graph,
        has_graph=True,
    )


@pytest.fixture
def skill_without_graph() -> SkillDefinition:
    """A single-shot skill (no graph.yml)."""
    return SkillDefinition(
        name="single-shot",
        description="Single-shot skill",
        instructions="---\nname: single-shot\n---\n\n# Single Shot Skill\n\nNo graph.",
        graph=None,
        has_graph=False,
    )


# ============================================================================
# 1. SkillLoader Tests
# ============================================================================


class TestSkillLoaderInit:
    def test_default_skills_dir(self):
        loader = SkillLoader()
        assert loader._skills_dir.name == "agent_skills"

    def test_custom_skills_dir(self, tmp_path):
        loader = SkillLoader(tmp_path)
        assert loader._skills_dir == tmp_path

    def test_cache_starts_none(self):
        loader = SkillLoader()
        assert loader._cache is None


class TestSkillLoaderCaching:
    def test_cache_lazy_loaded_on_first_access(self, tmp_path):
        """Cache is populated on first get_all_skills call."""
        loader = SkillLoader(tmp_path)
        assert loader._cache is None

        loader.get_all_skills()

        assert loader._cache is not None

    def test_cache_reused_on_second_access(self, tmp_path):
        """Second call reuses underlying cache dict, not re-scanning."""
        skill_dir = tmp_path / "cached-skill"
        skill_dir.mkdir()
        (skill_dir / "SKILL.md").write_text("---\nname: cached-skill\n---\n# Content")

        loader = SkillLoader(tmp_path)
        loader.get_all_skills()
        cache_after_first = loader._cache

        loader.get_all_skills()
        cache_after_second = loader._cache

        # Cache dict object is the same (no re-scan happened)
        assert cache_after_first is cache_after_second

    def test_invalidate_cache(self, tmp_path):
        """Invalidating the cache forces a reload."""
        loader = SkillLoader(tmp_path)
        loader.get_all_skills()  # populate cache
        assert loader._cache is not None

        loader.invalidate_cache()
        assert loader._cache is None


class TestSkillLoaderDiscovery:
    def test_empty_skills_dir(self, tmp_path):
        """Empty directory should yield empty skill list."""
        loader = SkillLoader(tmp_path)
        skills = loader.get_all_skills()
        assert skills == []

    def test_missing_skills_dir(self, tmp_path):
        """Non-existent skills dir should yield empty list and warn."""
        nonexistent = tmp_path / "does_not_exist"
        loader = SkillLoader(nonexistent)
        skills = loader.get_all_skills()
        assert skills == []

    def test_load_skill_from_disk(self, tmp_path):
        """Load a real SKILL.md file from disk."""
        skill_dir = tmp_path / "my-skill"
        skill_dir.mkdir()

        skill_md = skill_dir / "SKILL.md"
        skill_md.write_text(
            "---\nname: my-skill\ndescription: Test skill\n---\n# Content"
        )

        loader = SkillLoader(tmp_path)
        skills = loader.get_all_skills()

        assert len(skills) == 1
        assert skills[0].name == "my-skill"
        assert skills[0].description == "Test skill"
        assert "# Content" in skills[0].instructions

    def test_load_skill_with_graph(self, tmp_path):
        """Load a skill that includes graph.yml."""
        skill_dir = tmp_path / "workflow-skill"
        skill_dir.mkdir()

        skill_md = skill_dir / "SKILL.md"
        skill_md.write_text("---\nname: workflow-skill\n---\n# Workflow")

        graph_yaml = skill_dir / "graph.yml"
        graph_yaml.write_text(
            "initial: step1\n"
            "nodes:\n"
            "  step1:\n"
            "    directive: Do it\n"
            "  step2:\n"
            "    directive: Finish\n"
            "edges:\n"
            "  - from: step1\n"
            "    to: step2\n"
            "    label: Next\n"
            "  - from: step2\n"
            "    to: done\n"
            "    label: Done\n"
        )

        loader = SkillLoader(tmp_path)
        skills = loader.get_all_skills()

        assert len(skills) == 1
        assert skills[0].has_graph is True
        assert skills[0].graph is not None
        assert skills[0].graph.initial == "step1"
        assert "step1" in skills[0].graph.nodes
        assert "step2" in skills[0].graph.nodes
        assert len(skills[0].graph.edges) == 2
        assert skills[0].graph.happy_path == ["step1", "step2"]

    def test_load_skill_without_graph(self, tmp_path):
        """Skill without graph.yml has graph=None."""
        skill_dir = tmp_path / "simple-skill"
        skill_dir.mkdir()

        skill_md = skill_dir / "SKILL.md"
        skill_md.write_text("---\nname: simple-skill\n---\n# Simple")

        loader = SkillLoader(tmp_path)
        skills = loader.get_all_skills()

        assert len(skills) == 1
        assert skills[0].has_graph is False
        assert skills[0].graph is None

    def test_get_skill_by_name(self, tmp_path):
        """Get a specific skill by name."""
        skill_dir = tmp_path / "target-skill"
        skill_dir.mkdir()

        skill_md = skill_dir / "SKILL.md"
        skill_md.write_text("---\nname: target-skill\n---\n# Target")

        loader = SkillLoader(tmp_path)
        skill = loader.get_skill("target-skill")

        assert skill is not None
        assert skill.name == "target-skill"

    def test_get_nonexistent_skill(self, tmp_path):
        """Getting a non-existent skill returns None."""
        loader = SkillLoader(tmp_path)
        assert loader.get_skill("nonexistent") is None

    def test_skip_non_directory_entries(self, tmp_path):
        """Non-directory entries in skills dir should be skipped."""
        file_path = tmp_path / "README.md"
        file_path.write_text("# Skills")

        loader = SkillLoader(tmp_path)
        skills = loader.get_all_skills()

        assert skills == []

    def test_skip_directory_without_skill_md(self, tmp_path):
        """Directory without SKILL.md should be skipped."""
        dir_path = tmp_path / "not-a-skill"
        dir_path.mkdir()

        loader = SkillLoader(tmp_path)
        skills = loader.get_all_skills()

        assert skills == []

    def test_handle_invalid_graph_yaml(self, tmp_path):
        """Invalid graph.yml is skipped gracefully; skill still loads without graph."""
        skill_dir = tmp_path / "bad-graph"
        skill_dir.mkdir()

        skill_md = skill_dir / "SKILL.md"
        skill_md.write_text("---\nname: bad-graph\n---\n# Skill")

        graph_yaml = skill_dir / "graph.yml"
        graph_yaml.write_text("{ invalid yaml ][")

        loader = SkillLoader(tmp_path)
        skills = loader.get_all_skills()

        # Skill should load but without a graph
        assert len(skills) == 1
        assert skills[0].name == "bad-graph"
        assert skills[0].graph is None
        assert skills[0].has_graph is False

    def test_use_frontmatter_name_if_provided(self, tmp_path):
        """Use the name from frontmatter if present."""
        skill_dir = tmp_path / "dir-name"
        skill_dir.mkdir()

        skill_md = skill_dir / "SKILL.md"
        skill_md.write_text("---\nname: frontmatter-name\n---\n# Skill")

        loader = SkillLoader(tmp_path)
        skill = loader.get_skill("frontmatter-name")

        assert skill is not None
        assert skill.name == "frontmatter-name"

    def test_default_to_directory_name_if_no_frontmatter_name(self, tmp_path):
        """Fall back to directory name if frontmatter lacks 'name'."""
        skill_dir = tmp_path / "dir-skill"
        skill_dir.mkdir()

        skill_md = skill_dir / "SKILL.md"
        skill_md.write_text("---\ndescription: A skill\n---\n# Skill")

        loader = SkillLoader(tmp_path)
        skill = loader.get_skill("dir-skill")

        assert skill is not None
        assert skill.name == "dir-skill"


# ============================================================================
# 2. TraversalEntry Tests
# ============================================================================


class TestTraversalEntry:
    def test_to_dict_complete(self):
        entry = TraversalEntry(
            node="node1",
            status="completed",
            started_at="2026-06-11T10:00:00+00:00",
            completed_at="2026-06-11T10:05:00+00:00",
            summary="Node completed successfully.",
            visit=1,
        )

        result = entry.to_dict()

        assert result == {
            "node": "node1",
            "status": "completed",
            "started_at": "2026-06-11T10:00:00+00:00",
            "completed_at": "2026-06-11T10:05:00+00:00",
            "summary": "Node completed successfully.",
            "visit": 1,
        }

    def test_to_dict_with_none_values(self):
        entry = TraversalEntry(
            node="node2",
            status="in_progress",
        )

        result = entry.to_dict()

        assert result == {
            "node": "node2",
            "status": "in_progress",
            "started_at": None,
            "completed_at": None,
            "summary": None,
            "visit": 1,
        }

    def test_from_dict_complete(self):
        data = {
            "node": "node1",
            "status": "completed",
            "started_at": "2026-06-11T10:00:00+00:00",
            "completed_at": "2026-06-11T10:05:00+00:00",
            "summary": "Done.",
            "visit": 2,
        }

        entry = TraversalEntry.from_dict(data)

        assert entry.node == "node1"
        assert entry.status == "completed"
        assert entry.started_at == "2026-06-11T10:00:00+00:00"
        assert entry.completed_at == "2026-06-11T10:05:00+00:00"
        assert entry.summary == "Done."
        assert entry.visit == 2

    def test_from_dict_with_missing_optional_keys(self):
        data = {
            "node": "node2",
            "status": "in_progress",
        }

        entry = TraversalEntry.from_dict(data)

        assert entry.node == "node2"
        assert entry.status == "in_progress"
        assert entry.started_at is None
        assert entry.completed_at is None
        assert entry.summary is None
        assert entry.visit == 1  # default

    def test_roundtrip(self):
        entry = TraversalEntry(
            node="review",
            status="in_review",
            started_at="2026-06-11T10:00:00+00:00",
            completed_at="2026-06-11T10:10:00+00:00",
            summary="Reviewed the PR.",
            visit=3,
        )

        restored = TraversalEntry.from_dict(entry.to_dict())

        assert restored.node == entry.node
        assert restored.status == entry.status
        assert restored.started_at == entry.started_at
        assert restored.completed_at == entry.completed_at
        assert restored.summary == entry.summary
        assert restored.visit == entry.visit

    def test_valid_statuses(self):
        """TraversalEntry supports the expected status values."""
        for status in ("in_progress", "in_review", "completed"):
            entry = TraversalEntry(node="n", status=status)
            assert entry.status == status


# ============================================================================
# 3. WorkflowState Tests
# ============================================================================


class TestWorkflowState:
    def test_to_metadata_basic(self):
        state = WorkflowState(
            skill="my-skill",
            node="node1",
            workflow_started_at="2026-06-11T10:00:00+00:00",
            run_id="run-abc",
        )

        meta = state.to_metadata()

        assert meta == {
            "workflow_skill": "my-skill",
            "workflow_node": "node1",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_traversal": [],
            "workflow_run_id": "run-abc",
        }

    def test_to_metadata_with_traversal(self):
        entries = [
            TraversalEntry(
                node="node1",
                status="completed",
                started_at="2026-06-11T10:00:00+00:00",
                completed_at="2026-06-11T10:03:00+00:00",
                summary="First node done.",
                visit=1,
            ),
            TraversalEntry(
                node="node2",
                status="in_progress",
                started_at="2026-06-11T10:03:00+00:00",
                visit=1,
            ),
        ]

        state = WorkflowState(
            skill="my-skill",
            node="node2",
            workflow_started_at="2026-06-11T10:00:00+00:00",
            traversal=entries,
            run_id="run-xyz",
        )

        meta = state.to_metadata()

        assert meta["workflow_skill"] == "my-skill"
        assert meta["workflow_node"] == "node2"
        assert meta["workflow_started_at"] == "2026-06-11T10:00:00+00:00"
        assert meta["workflow_run_id"] == "run-xyz"
        assert len(meta["workflow_traversal"]) == 2
        assert meta["workflow_traversal"][0]["node"] == "node1"
        assert meta["workflow_traversal"][0]["status"] == "completed"
        assert meta["workflow_traversal"][1]["node"] == "node2"
        assert meta["workflow_traversal"][1]["status"] == "in_progress"

    def test_current_entry_returns_last(self):
        """current_entry returns the last traversal entry."""
        entries = [
            TraversalEntry(node="a", status="completed"),
            TraversalEntry(node="b", status="in_progress"),
        ]
        state = WorkflowState(
            skill="s", node="b", workflow_started_at="t", traversal=entries
        )
        assert state.current_entry is not None
        assert state.current_entry.node == "b"

    def test_current_entry_empty_traversal(self):
        """current_entry returns None when traversal is empty."""
        state = WorkflowState(skill="s", node="x", workflow_started_at="t")
        assert state.current_entry is None

    def test_legacy_compat_stage_property(self):
        """Legacy .stage property returns .node."""
        state = WorkflowState(skill="s", node="my_node", workflow_started_at="t")
        assert state.stage == "my_node"

    def test_legacy_compat_stage_history_property(self):
        """Legacy .stage_history property returns .traversal."""
        entries = [TraversalEntry(node="n", status="completed")]
        state = WorkflowState(
            skill="s", node="n", workflow_started_at="t", traversal=entries
        )
        assert state.stage_history is state.traversal


# ============================================================================
# 4. get/set/clear WorkflowState Tests
# ============================================================================


class TestGetWorkflowState:
    def test_no_active_skill(self, mock_thread):
        """Returns None when no workflow_skill in metadata."""
        assert get_workflow_state(mock_thread) is None

    def test_read_active_skill_state(self, mock_thread):
        """Reads basic workflow state from metadata."""
        mock_thread.metadata = {
            "workflow_skill": "my-skill",
            "workflow_node": "node1",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_traversal": [],
            "workflow_run_id": "run-123",
        }

        state = get_workflow_state(mock_thread)

        assert state is not None
        assert state.skill == "my-skill"
        assert state.node == "node1"
        assert state.workflow_started_at == "2026-06-11T10:00:00+00:00"
        assert state.traversal == []
        assert state.run_id == "run-123"

    def test_read_state_with_traversal(self, mock_thread):
        """Reads traversal entries from metadata."""
        mock_thread.metadata = {
            "workflow_skill": "my-skill",
            "workflow_node": "node2",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_traversal": [
                {
                    "node": "node1",
                    "status": "completed",
                    "started_at": "2026-06-11T10:00:00+00:00",
                    "completed_at": "2026-06-11T10:03:00+00:00",
                    "summary": "Node 1 done.",
                    "visit": 1,
                },
                {
                    "node": "node2",
                    "status": "in_progress",
                    "started_at": "2026-06-11T10:03:00+00:00",
                    "visit": 1,
                },
            ],
            "workflow_run_id": "run-abc",
        }

        state = get_workflow_state(mock_thread)

        assert state is not None
        assert state.node == "node2"
        assert len(state.traversal) == 2
        assert state.traversal[0].node == "node1"
        assert state.traversal[0].status == "completed"
        assert state.traversal[0].summary == "Node 1 done."
        assert state.traversal[0].visit == 1
        assert state.traversal[1].node == "node2"
        assert state.traversal[1].status == "in_progress"

    def test_handles_missing_optional_fields(self, mock_thread):
        """Handles metadata with only workflow_skill set."""
        mock_thread.metadata = {
            "workflow_skill": "my-skill",
        }

        state = get_workflow_state(mock_thread)

        assert state is not None
        assert state.skill == "my-skill"
        assert state.node == ""
        assert state.workflow_started_at == ""
        assert state.traversal == []
        assert state.run_id is None


class TestSetWorkflowState:
    def test_set_state_in_metadata(self, mock_thread):
        """Write workflow state to thread metadata."""
        state = WorkflowState(
            skill="my-skill",
            node="node1",
            workflow_started_at="2026-06-11T10:00:00+00:00",
            run_id="run-001",
        )

        set_workflow_state(mock_thread, state)

        assert mock_thread.metadata["workflow_skill"] == "my-skill"
        assert mock_thread.metadata["workflow_node"] == "node1"
        assert (
            mock_thread.metadata["workflow_started_at"] == "2026-06-11T10:00:00+00:00"
        )
        assert mock_thread.metadata["workflow_run_id"] == "run-001"

    def test_set_state_overwrites_previous(self, mock_thread):
        """Setting state overwrites previous values."""
        mock_thread.metadata = {
            "workflow_skill": "old-skill",
            "workflow_node": "old_node",
        }

        new_state = WorkflowState(
            skill="new-skill",
            node="new_node",
            workflow_started_at="2026-06-11T11:00:00+00:00",
        )

        set_workflow_state(mock_thread, new_state)

        assert mock_thread.metadata["workflow_skill"] == "new-skill"
        assert mock_thread.metadata["workflow_node"] == "new_node"

    def test_set_state_preserves_other_metadata(self, mock_thread):
        """Setting workflow state preserves other metadata keys."""
        mock_thread.metadata["other_key"] = "other_value"

        state = WorkflowState(
            skill="test-skill",
            node="node1",
            workflow_started_at="2026-06-11T10:00:00+00:00",
        )

        set_workflow_state(mock_thread, state)

        assert mock_thread.metadata["other_key"] == "other_value"
        assert mock_thread.metadata["workflow_skill"] == "test-skill"


class TestClearWorkflowState:
    def test_clear_removes_active_workflow_keys(self, mock_thread):
        """clear_workflow_state removes skill, node, started_at, and run_id."""
        mock_thread.metadata = {
            "workflow_skill": "test-skill",
            "workflow_node": "node1",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_run_id": "run-001",
            "workflow_traversal": [],
        }

        clear_workflow_state(mock_thread)

        assert "workflow_skill" not in mock_thread.metadata
        assert "workflow_node" not in mock_thread.metadata
        assert "workflow_started_at" not in mock_thread.metadata
        assert "workflow_run_id" not in mock_thread.metadata

    def test_clear_preserves_traversal(self, mock_thread):
        """clear_workflow_state preserves traversal (by design)."""
        mock_thread.metadata = {
            "workflow_skill": "test-skill",
            "workflow_node": "node1",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_traversal": [{"node": "node1", "status": "completed"}],
        }

        clear_workflow_state(mock_thread)

        # Traversal is intentionally kept (per design doc)
        assert "workflow_traversal" in mock_thread.metadata

    def test_clear_preserves_other_metadata(self, mock_thread):
        """clear_workflow_state doesn't affect other metadata."""
        mock_thread.metadata = {
            "workflow_skill": "test-skill",
            "other_key": "other_value",
        }

        clear_workflow_state(mock_thread)

        assert mock_thread.metadata["other_key"] == "other_value"
        assert "workflow_skill" not in mock_thread.metadata


# ============================================================================
# 5. is_skill_active Tests
# ============================================================================


class TestIsSkillActive:
    def test_no_active_skill(self, mock_thread):
        """Returns False when no workflow_skill key."""
        assert is_skill_active(mock_thread) is False

    def test_skill_active(self, mock_thread):
        """Returns True when workflow_skill is set."""
        mock_thread.metadata["workflow_skill"] = "my-skill"
        assert is_skill_active(mock_thread) is True

    def test_empty_string_is_not_active(self, mock_thread):
        """Empty string for workflow_skill is falsy."""
        mock_thread.metadata["workflow_skill"] = ""
        assert is_skill_active(mock_thread) is False

    def test_only_checks_workflow_skill_key(self, mock_thread):
        """Doesn't care about other workflow keys."""
        mock_thread.metadata = {
            "workflow_node": "node1",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            # but no workflow_skill
        }
        assert is_skill_active(mock_thread) is False


# ============================================================================
# 6. derive_happy_path (Legacy) + _compute_happy_path (New) Tests
# ============================================================================


class TestDeriveHappyPath:
    """Tests for the legacy derive_happy_path compat function."""

    def test_simple_linear_path(self):
        config = {
            "initial_stage": "step1",
            "stages": {
                "step1": {
                    "gate": [
                        {"label": "Next", "next": "step2"},
                    ],
                },
                "step2": {
                    "gate": [
                        {"label": "Done", "next": "done"},
                    ],
                },
            },
        }

        path = derive_happy_path(config)

        assert path == ["step1", "step2"]

    def test_path_ends_at_done(self):
        """Path stops when next is 'done'."""
        config = {
            "initial_stage": "start",
            "stages": {
                "start": {
                    "gate": [
                        {"label": "Go", "next": "done"},
                    ],
                },
            },
        }

        path = derive_happy_path(config)

        assert path == ["start"]

    def test_terminal_stage_no_gate(self):
        """Stage with no gate is terminal."""
        config = {
            "initial_stage": "first",
            "stages": {
                "first": {
                    "gate": [
                        {"label": "Next", "next": "second"},
                    ],
                },
                "second": {
                    # No gate field — terminal
                },
            },
        }

        path = derive_happy_path(config)

        assert path == ["first", "second"]

    def test_detects_cycles(self):
        """Stops if a cycle is detected."""
        config = {
            "initial_stage": "a",
            "stages": {
                "a": {
                    "gate": [
                        {"label": "Go to B", "next": "b"},
                    ],
                },
                "b": {
                    "gate": [
                        {"label": "Back to A", "next": "a"},
                    ],
                },
            },
        }

        path = derive_happy_path(config)

        # Should include a and b, but stop because a is already visited
        assert path == ["a", "b"]

    def test_missing_initial_stage(self):
        """Returns empty list if initial_stage is missing."""
        config = {
            "stages": {
                "step1": {},
            },
        }

        path = derive_happy_path(config)

        assert path == []

    def test_initial_stage_not_in_stages(self):
        """Returns empty list if initial_stage not in stages dict."""
        config = {
            "initial_stage": "missing",
            "stages": {
                "step1": {},
            },
        }

        path = derive_happy_path(config)

        assert path == []

    def test_missing_stage_reference(self):
        """Stops if next stage doesn't exist in stages dict."""
        config = {
            "initial_stage": "step1",
            "stages": {
                "step1": {
                    "gate": [
                        {"label": "Go", "next": "nonexistent"},
                    ],
                },
            },
        }

        path = derive_happy_path(config)

        # Stops at step1 because next stage doesn't exist
        assert path == ["step1"]

    def test_multiple_gate_options_follows_first(self):
        """Follows the first gate option."""
        config = {
            "initial_stage": "choice",
            "stages": {
                "choice": {
                    "gate": [
                        {"label": "Happy path", "next": "happy"},
                        {"label": "Alt path", "next": "alt"},
                    ],
                },
                "happy": {
                    "gate": [
                        {"label": "End", "next": "done"},
                    ],
                },
                "alt": {
                    "gate": [
                        {"label": "End", "next": "done"},
                    ],
                },
            },
        }

        path = derive_happy_path(config)

        assert path == ["choice", "happy"]

    def test_empty_stages_dict(self):
        """Empty stages dict returns empty path."""
        config = {
            "initial_stage": "start",
            "stages": {},
        }

        path = derive_happy_path(config)

        assert path == []

    def test_no_stages_key(self):
        """Missing 'stages' key returns empty path."""
        config = {
            "initial_stage": "start",
        }

        path = derive_happy_path(config)

        assert path == []


class TestComputeHappyPath:
    """Tests for the new graph-based _compute_happy_path function."""

    def test_simple_linear_graph(self):
        """Follows first edge from each node."""
        nodes = {
            "a": GraphNode(name="a", directive="A"),
            "b": GraphNode(name="b", directive="B"),
            "c": GraphNode(name="c", directive="C"),
        }
        edges = [
            GraphEdge(from_node="a", to_node="b", label="Next"),
            GraphEdge(from_node="b", to_node="c", label="Next"),
            GraphEdge(from_node="c", to_node="done", label="Finish"),
        ]

        path = _compute_happy_path("a", nodes, edges)

        assert path == ["a", "b", "c"]

    def test_stops_at_done(self):
        """Path ends when reaching 'done' sentinel."""
        nodes = {
            "start": GraphNode(name="start", directive="Go"),
        }
        edges = [
            GraphEdge(from_node="start", to_node="done", label="End"),
        ]

        path = _compute_happy_path("start", nodes, edges)

        assert path == ["start"]

    def test_detects_cycles(self):
        """Stops if a cycle is detected."""
        nodes = {
            "x": GraphNode(name="x", directive="X"),
            "y": GraphNode(name="y", directive="Y"),
        }
        edges = [
            GraphEdge(from_node="x", to_node="y", label="Go"),
            GraphEdge(from_node="y", to_node="x", label="Loop"),
        ]

        path = _compute_happy_path("x", nodes, edges)

        assert path == ["x", "y"]

    def test_follows_first_edge_only(self):
        """When multiple edges leave a node, follows the first."""
        nodes = {
            "branch": GraphNode(name="branch", directive="Branch"),
            "happy": GraphNode(name="happy", directive="Happy"),
            "alt": GraphNode(name="alt", directive="Alt"),
        }
        edges = [
            GraphEdge(from_node="branch", to_node="happy", label="Primary"),
            GraphEdge(from_node="branch", to_node="alt", label="Alternative"),
            GraphEdge(from_node="happy", to_node="done", label="End"),
            GraphEdge(from_node="alt", to_node="done", label="End"),
        ]

        path = _compute_happy_path("branch", nodes, edges)

        assert path == ["branch", "happy"]

    def test_initial_not_in_nodes(self):
        """Returns empty path if initial node is missing from nodes."""
        nodes = {
            "a": GraphNode(name="a", directive="A"),
        }
        edges = [
            GraphEdge(from_node="a", to_node="done", label="End"),
        ]

        path = _compute_happy_path("missing", nodes, edges)

        assert path == []

    def test_no_outgoing_edges(self):
        """Stops at a node with no outgoing edges (terminal)."""
        nodes = {
            "first": GraphNode(name="first", directive="First"),
            "terminal": GraphNode(name="terminal", directive="Terminal"),
        }
        edges = [
            GraphEdge(from_node="first", to_node="terminal", label="Go"),
            # terminal has no outgoing edges
        ]

        path = _compute_happy_path("first", nodes, edges)

        assert path == ["first", "terminal"]

    def test_empty_nodes(self):
        """Empty nodes dict returns empty path."""
        path = _compute_happy_path("start", {}, [])

        assert path == []

    def test_edge_to_nonexistent_node(self):
        """Stops at edge pointing to a node not in nodes dict."""
        nodes = {
            "a": GraphNode(name="a", directive="A"),
        }
        edges = [
            GraphEdge(from_node="a", to_node="missing", label="Go"),
        ]

        path = _compute_happy_path("a", nodes, edges)

        # "a" is added, then "missing" is not in nodes so loop breaks
        assert path == ["a"]


# ============================================================================
# 7. build_skill_prompt Tests
# ============================================================================


class TestBuildSkillPromptNoActiveSkill:
    def test_no_active_workflow(self, mock_thread, skill_loader_empty):
        """Returns None if no active workflow."""
        result = build_skill_prompt(mock_thread, skill_loader_empty)
        assert result is None


class TestBuildSkillPromptSingleShot:
    def test_single_shot_skill(self, mock_thread, skill_without_graph):
        """Single-shot skill returns (instructions, None)."""
        mock_thread.metadata = {
            "workflow_skill": "single-shot",
            "workflow_node": "run",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
        }

        loader = MockSkillLoader([skill_without_graph])

        result = build_skill_prompt(mock_thread, loader)
        assert result is not None
        system_prompt, directive = result

        assert system_prompt == skill_without_graph.instructions
        assert directive is None


class TestBuildSkillPromptMultiNode:
    def test_multi_node_skill_builds_directive(self, mock_thread, skill_with_graph):
        """Multi-node skill returns (system_prompt, node_directive)."""
        mock_thread.metadata = {
            "workflow_skill": "test-workflow",
            "workflow_node": "node_one",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_traversal": [],
        }

        loader = MockSkillLoader([skill_with_graph])

        result = build_skill_prompt(mock_thread, loader)
        assert result is not None
        system_prompt, node_directive = result

        assert system_prompt == skill_with_graph.instructions
        assert node_directive is not None
        assert "WORKFLOW STATE" in node_directive
        assert "node_one" in node_directive
        assert "Do node one" in node_directive

    def test_user_message_substitution(self, mock_thread_with_history):
        """Directive with {user_message} is substituted."""
        nodes = {
            "work": GraphNode(name="work", directive="Process: {user_message}"),
        }
        edges = [
            GraphEdge(from_node="work", to_node="done", label="Done"),
        ]
        graph = SkillGraph(
            initial="work", nodes=nodes, edges=edges, happy_path=["work"]
        )
        skill = SkillDefinition(
            name="test-skill",
            description="Test",
            instructions="# Test",
            graph=graph,
            has_graph=True,
        )

        mock_thread_with_history.metadata = {
            "workflow_skill": "test-skill",
            "workflow_node": "work",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_traversal": [],
        }

        loader = MockSkillLoader([skill])

        result = build_skill_prompt(mock_thread_with_history, loader)
        assert result is not None
        _, node_directive = result

        assert node_directive is not None
        # The last user message is "Thanks, here's the transcript:\n..."
        assert "Thanks, here's the transcript" in node_directive

    def test_previous_context_from_traversal(self, mock_thread):
        """Node directive includes context from previous traversal entries."""
        nodes = {
            "node1": GraphNode(name="node1", directive="First"),
            "node2": GraphNode(name="node2", directive="Second"),
        }
        edges = [
            GraphEdge(from_node="node1", to_node="node2", label="Next"),
            GraphEdge(from_node="node2", to_node="done", label="Done"),
        ]
        graph = SkillGraph(
            initial="node1", nodes=nodes, edges=edges, happy_path=["node1", "node2"]
        )
        skill = SkillDefinition(
            name="test-skill",
            description="Test",
            instructions="# Test",
            graph=graph,
            has_graph=True,
        )

        mock_thread.metadata = {
            "workflow_skill": "test-skill",
            "workflow_node": "node2",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_traversal": [
                {
                    "node": "node1",
                    "status": "completed",
                    "summary": "Node 1 output: success!",
                    "visit": 1,
                },
                {
                    "node": "node2",
                    "status": "in_progress",
                    "started_at": "2026-06-11T10:03:00+00:00",
                    "visit": 1,
                },
            ],
        }

        loader = MockSkillLoader([skill])

        result = build_skill_prompt(mock_thread, loader)
        assert result is not None
        _, node_directive = result

        assert node_directive is not None
        assert "Node 1 output: success!" in node_directive

    def test_no_previous_context_on_first_node(self, mock_thread):
        """First node shows '(none — this is the first step)'."""
        nodes = {
            "start": GraphNode(name="start", directive="Begin here."),
        }
        edges = [
            GraphEdge(from_node="start", to_node="done", label="End"),
        ]
        graph = SkillGraph(
            initial="start", nodes=nodes, edges=edges, happy_path=["start"]
        )
        skill = SkillDefinition(
            name="test-skill",
            description="Test",
            instructions="# Test",
            graph=graph,
            has_graph=True,
        )

        mock_thread.metadata = {
            "workflow_skill": "test-skill",
            "workflow_node": "start",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_traversal": [
                {
                    "node": "start",
                    "status": "in_progress",
                    "started_at": "2026-06-11T10:00:00+00:00",
                    "visit": 1,
                },
            ],
        }

        loader = MockSkillLoader([skill])

        result = build_skill_prompt(mock_thread, loader)
        assert result is not None
        _, node_directive = result

        assert node_directive is not None
        assert "(none \u2014 this is the first step)" in node_directive

    def test_missing_skill_returns_none(self, mock_thread):
        """Returns None if skill not found."""
        mock_thread.metadata = {
            "workflow_skill": "missing-skill",
            "workflow_node": "node1",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
        }

        loader = MockSkillLoader([])

        result = build_skill_prompt(mock_thread, loader)

        assert result is None

    def test_missing_node_returns_instructions_only(self, mock_thread):
        """Returns (instructions, None) if current node not found in graph."""
        nodes = {
            "real_node": GraphNode(name="real_node", directive="Do it"),
        }
        edges = [
            GraphEdge(from_node="real_node", to_node="done", label="End"),
        ]
        graph = SkillGraph(
            initial="real_node", nodes=nodes, edges=edges, happy_path=["real_node"]
        )
        skill = SkillDefinition(
            name="test-skill",
            description="Test",
            instructions="# Test Skill",
            graph=graph,
            has_graph=True,
        )

        mock_thread.metadata = {
            "workflow_skill": "test-skill",
            "workflow_node": "missing_node",  # doesn't exist in graph
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
        }

        loader = MockSkillLoader([skill])

        result = build_skill_prompt(mock_thread, loader)
        assert result is not None
        system_prompt, node_directive = result

        assert system_prompt == skill.instructions
        assert node_directive is None

    def test_node_directive_format(self, mock_thread):
        """Node directive has correct format with markers."""
        nodes = {
            "step1": GraphNode(name="step1", directive="Do this now."),
        }
        edges = [
            GraphEdge(from_node="step1", to_node="done", label="End"),
        ]
        graph = SkillGraph(
            initial="step1", nodes=nodes, edges=edges, happy_path=["step1"]
        )
        skill = SkillDefinition(
            name="test-skill",
            description="Test",
            instructions="# Test",
            graph=graph,
            has_graph=True,
        )

        mock_thread.metadata = {
            "workflow_skill": "test-skill",
            "workflow_node": "step1",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_traversal": [],
        }

        loader = MockSkillLoader([skill])

        result = build_skill_prompt(mock_thread, loader)
        assert result is not None
        _, node_directive = result

        assert node_directive is not None
        assert "--- WORKFLOW STATE ---" in node_directive
        assert "--- END WORKFLOW STATE ---" in node_directive
        assert "=== NODE DIRECTIVE (FOLLOW THIS EXACTLY) ===" in node_directive
        assert "=== END DIRECTIVE ===" in node_directive

    def test_directive_tells_agent_to_stop_when_done(self, mock_thread):
        """Node directive tells the agent to stop when done (harness auto-advances).

        The directive should NOT mention update_workflow — the harness now
        handles node advancement automatically when the runloop completes.
        """
        nodes = {
            "task": GraphNode(name="task", directive="Do the task."),
        }
        edges = [
            GraphEdge(from_node="task", to_node="done", label="Done"),
        ]
        graph = SkillGraph(
            initial="task", nodes=nodes, edges=edges, happy_path=["task"]
        )
        skill = SkillDefinition(
            name="test-skill",
            description="Test",
            instructions="# Test",
            graph=graph,
            has_graph=True,
        )

        mock_thread.metadata = {
            "workflow_skill": "test-skill",
            "workflow_node": "task",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_traversal": [
                {"node": "task", "status": "in_progress", "visit": 1},
            ],
        }

        loader = MockSkillLoader([skill])

        result = build_skill_prompt(mock_thread, loader)
        assert result is not None
        _, node_directive = result

        assert node_directive is not None
        # Should tell agent to stop, not to call a tool
        assert "simply stop" in node_directive
        # Should NOT reference the deprecated update_workflow tool
        assert "update_workflow" not in node_directive


# ============================================================================
# Mock Helpers
# ============================================================================


class MockSkillLoader:
    """Mock SkillLoader for testing, returns predefined skills."""

    def __init__(self, skills: list[SkillDefinition]) -> None:
        self.skills = {s.name: s for s in skills}

    def get_skill(self, name: str) -> SkillDefinition | None:
        return self.skills.get(name)

    def get_all_skills(self) -> list[SkillDefinition]:
        return list(self.skills.values())

    def invalidate_cache(self) -> None:
        pass


@pytest.fixture
def skill_loader_empty() -> MockSkillLoader:
    """Loader with no skills."""
    return MockSkillLoader([])


@pytest.fixture
def skill_loader_populated(skill_with_graph, skill_without_graph) -> MockSkillLoader:
    """Loader with standard test skills."""
    return MockSkillLoader([skill_with_graph, skill_without_graph])
