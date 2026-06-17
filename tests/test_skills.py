"""
Comprehensive unit tests for src.skills module.

Tests:
1. SkillLoader — caching, invalidation, skill discovery
2. StageHistoryEntry — to_dict/from_dict serialization
3. WorkflowState — to_metadata serialization
4. get_workflow_state / set_workflow_state / clear_workflow_state — metadata read/write
5. is_skill_active — detection logic
6. derive_happy_path — linearizing stage graphs
7. build_skill_prompt — prompt assembly from stages + context

Does NOT test:
- advance_stage (integration test)
- activate_skill (integration test)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from src.skills import (
    SkillDefinition,
    SkillLoader,
    StageHistoryEntry,
    WorkflowState,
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
def skill_with_stages() -> SkillDefinition:
    """A skill with multi-stage workflow (standup-summarizer style)."""
    return SkillDefinition(
        name="test-workflow",
        description="Test workflow skill with stages",
        instructions="---\nname: test-workflow\n---\n\n# Test Workflow\n\nMulti-stage skill.",
        stages_config={
            "initial_stage": "stage_one",
            "stages": {
                "stage_one": {
                    "directive": "Do stage one. {user_message}",
                    "gate": [
                        {"label": "Next", "next": "stage_two"},
                        {"label": "Skip", "next": "done"},
                    ],
                },
                "stage_two": {
                    "directive": "Do stage two.",
                    "gate": [
                        {"label": "Finish", "next": "done"},
                    ],
                },
            },
        },
        has_stages=True,
    )


@pytest.fixture
def skill_without_stages() -> SkillDefinition:
    """A single-shot skill (no stages.yaml)."""
    return SkillDefinition(
        name="single-shot",
        description="Single-shot skill",
        instructions="---\nname: single-shot\n---\n\n# Single Shot Skill\n\nNo stages.",
        stages_config=None,
        has_stages=False,
    )


@pytest.fixture
def skill_with_delegated_stage(skill_without_stages) -> SkillDefinition:
    """A skill where one stage delegates to another skill."""
    return SkillDefinition(
        name="orchestrator",
        description="Orchestrator skill",
        instructions="---\nname: orchestrator\n---\n\n# Orchestrator\n\nDelegates work.",
        stages_config={
            "initial_stage": "delegate",
            "stages": {
                "delegate": {
                    "directive": "Delegate to the other skill.",
                    "skill": "single-shot",
                    "gate": [{"label": "Done", "next": "done"}],
                },
            },
        },
        has_stages=True,
    )


# ============================================================================
# 1. SkillLoader Tests
# ============================================================================


class TestSkillLoaderInit:
    def test_default_skills_dir(self):
        loader = SkillLoader()
        assert loader._skills_dir.name == "skills"
        assert loader._skills_dir.parent.name == ".agents"

    def test_custom_skills_dir(self, tmp_path):
        loader = SkillLoader(tmp_path)
        assert loader._skills_dir == tmp_path

    def test_cache_starts_none(self):
        loader = SkillLoader()
        assert loader._cache is None


class TestSkillLoaderCaching:
    def test_cache_lazy_loaded_on_first_access(self, tmp_path):
        """First call to get_skill() should populate cache."""
        loader = SkillLoader(tmp_path)
        assert loader._cache is None

        result = loader.get_all_skills()
        # Cache was populated (even if empty, since tmp_path is empty)
        assert loader._cache is not None
        assert result == []

    def test_cache_reused_on_second_access(self, tmp_path):
        """Second access should return cached value, not re-scan."""
        loader = SkillLoader(tmp_path)
        loader.get_all_skills()
        first_cache_after = loader._cache

        second_cache = loader._cache
        loader.get_all_skills()
        second_cache_after = loader._cache

        # Cache should be same object across calls
        assert first_cache_after is second_cache_after
        # Cache should not change after second call
        assert first_cache_after is second_cache

    def test_invalidate_cache(self, tmp_path):
        """invalidate_cache() should reset _cache to None."""
        loader = SkillLoader(tmp_path)
        loader.get_all_skills()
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
        # Create a minimal skill directory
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

    def test_load_skill_with_stages(self, tmp_path):
        """Load a skill that includes stages.yaml."""
        skill_dir = tmp_path / "workflow-skill"
        skill_dir.mkdir()

        skill_md = skill_dir / "SKILL.md"
        skill_md.write_text("---\nname: workflow-skill\n---\n# Workflow")

        stages_yaml = skill_dir / "stages.yaml"
        stages_yaml.write_text(
            "initial_stage: step1\nstages:\n  step1:\n    directive: Do it"
        )

        loader = SkillLoader(tmp_path)
        skills = loader.get_all_skills()

        assert len(skills) == 1
        assert skills[0].has_stages is True
        assert skills[0].stages_config is not None
        assert skills[0].stages_config["initial_stage"] == "step1"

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
        # Create a file (not a directory)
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

    def test_handle_load_error(self, tmp_path):
        """Handle errors during skill loading gracefully."""
        skill_dir = tmp_path / "bad-skill"
        skill_dir.mkdir()

        # Create invalid YAML in stages.yaml to trigger an error
        skill_md = skill_dir / "SKILL.md"
        skill_md.write_text("---\nname: bad-skill\n---\n# Skill")

        stages_yaml = skill_dir / "stages.yaml"
        stages_yaml.write_text("{ invalid yaml ][")

        loader = SkillLoader(tmp_path)
        # Should not raise, but skip the skill
        skills = loader.get_all_skills()
        assert len(skills) == 0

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
# 2. StageHistoryEntry Tests
# ============================================================================


class TestStageHistoryEntry:
    def test_to_dict_complete(self):
        entry = StageHistoryEntry(
            name="stage1",
            status="completed",
            started_at="2026-06-11T10:00:00+00:00",
            completed_at="2026-06-11T10:05:00+00:00",
            summary="Stage completed successfully.",
        )

        result = entry.to_dict()

        assert result == {
            "name": "stage1",
            "status": "completed",
            "started_at": "2026-06-11T10:00:00+00:00",
            "completed_at": "2026-06-11T10:05:00+00:00",
            "summary": "Stage completed successfully.",
        }

    def test_to_dict_with_none_values(self):
        entry = StageHistoryEntry(
            name="stage2",
            status="pending",
        )

        result = entry.to_dict()

        assert result == {
            "name": "stage2",
            "status": "pending",
            "started_at": None,
            "completed_at": None,
            "summary": None,
        }

    def test_from_dict_complete(self):
        data = {
            "name": "stage1",
            "status": "completed",
            "started_at": "2026-06-11T10:00:00+00:00",
            "completed_at": "2026-06-11T10:05:00+00:00",
            "summary": "Done.",
        }

        entry = StageHistoryEntry.from_dict(data)

        assert entry.name == "stage1"
        assert entry.status == "completed"
        assert entry.started_at == "2026-06-11T10:00:00+00:00"
        assert entry.completed_at == "2026-06-11T10:05:00+00:00"
        assert entry.summary == "Done."

    def test_from_dict_with_missing_optional_keys(self):
        data = {
            "name": "stage2",
            "status": "running",
        }

        entry = StageHistoryEntry.from_dict(data)

        assert entry.name == "stage2"
        assert entry.status == "running"
        assert entry.started_at is None
        assert entry.completed_at is None
        assert entry.summary is None

    def test_roundtrip(self):
        original = StageHistoryEntry(
            name="stage3",
            status="at_gate",
            started_at="2026-06-11T10:00:00+00:00",
            summary="Waiting for input.",
        )

        dict_form = original.to_dict()
        restored = StageHistoryEntry.from_dict(dict_form)

        assert restored == original


# ============================================================================
# 3. WorkflowState Tests
# ============================================================================


class TestWorkflowState:
    def test_to_metadata_basic(self):
        state = WorkflowState(
            skill="test-skill",
            stage="stage1",
            workflow_started_at="2026-06-11T10:00:00+00:00",
        )

        metadata = state.to_metadata()

        assert metadata == {
            "workflow_skill": "test-skill",
            "workflow_stage": "stage1",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_stage_history": [],
        }

    def test_to_metadata_with_history(self):
        history = [
            StageHistoryEntry(
                name="stage1",
                status="completed",
                summary="Completed stage 1.",
            ),
            StageHistoryEntry(
                name="stage2",
                status="running",
                started_at="2026-06-11T10:05:00+00:00",
            ),
        ]

        state = WorkflowState(
            skill="test-skill",
            stage="stage2",
            workflow_started_at="2026-06-11T10:00:00+00:00",
            stage_history=history,
        )

        metadata = state.to_metadata()

        assert metadata["workflow_skill"] == "test-skill"
        assert metadata["workflow_stage"] == "stage2"
        assert len(metadata["workflow_stage_history"]) == 2
        assert metadata["workflow_stage_history"][0]["name"] == "stage1"
        assert metadata["workflow_stage_history"][1]["name"] == "stage2"


# ============================================================================
# 4. get_workflow_state / set_workflow_state / clear_workflow_state Tests
# ============================================================================


class TestGetWorkflowState:
    def test_no_active_skill(self, mock_thread):
        """Returns None if no skill is active."""
        result = get_workflow_state(mock_thread)
        assert result is None

    def test_read_active_skill_state(self, mock_thread):
        """Read workflow state from thread metadata."""
        mock_thread.metadata = {
            "workflow_skill": "test-skill",
            "workflow_stage": "stage1",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_stage_history": [],
        }

        state = get_workflow_state(mock_thread)

        assert state is not None
        assert state.skill == "test-skill"
        assert state.stage == "stage1"
        assert state.workflow_started_at == "2026-06-11T10:00:00+00:00"
        assert state.stage_history == []

    def test_read_state_with_history(self, mock_thread):
        """Read workflow state including stage history."""
        mock_thread.metadata = {
            "workflow_skill": "test-skill",
            "workflow_stage": "stage2",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_stage_history": [
                {
                    "name": "stage1",
                    "status": "completed",
                    "started_at": "2026-06-11T10:00:00+00:00",
                    "completed_at": "2026-06-11T10:02:00+00:00",
                    "summary": "Done.",
                },
            ],
        }

        state = get_workflow_state(mock_thread)

        assert state is not None
        assert len(state.stage_history) == 1
        assert state.stage_history[0].name == "stage1"
        assert state.stage_history[0].status == "completed"

    def test_handles_missing_optional_fields(self, mock_thread):
        """Handles missing workflow metadata fields gracefully."""
        mock_thread.metadata = {
            "workflow_skill": "test-skill",
            # missing: workflow_stage, workflow_started_at
        }

        state = get_workflow_state(mock_thread)

        assert state is not None
        assert state.skill == "test-skill"
        assert state.stage == ""  # defaults to empty
        assert state.workflow_started_at == ""


class TestSetWorkflowState:
    def test_set_state_in_metadata(self, mock_thread):
        """Write workflow state to thread metadata."""
        state = WorkflowState(
            skill="my-skill",
            stage="stage1",
            workflow_started_at="2026-06-11T10:00:00+00:00",
        )

        set_workflow_state(mock_thread, state)

        assert mock_thread.metadata["workflow_skill"] == "my-skill"
        assert mock_thread.metadata["workflow_stage"] == "stage1"
        assert (
            mock_thread.metadata["workflow_started_at"] == "2026-06-11T10:00:00+00:00"
        )

    def test_set_state_overwrites_previous(self, mock_thread):
        """Setting state overwrites previous values."""
        mock_thread.metadata = {
            "workflow_skill": "old-skill",
            "workflow_stage": "old_stage",
        }

        new_state = WorkflowState(
            skill="new-skill",
            stage="new_stage",
            workflow_started_at="2026-06-11T11:00:00+00:00",
        )

        set_workflow_state(mock_thread, new_state)

        assert mock_thread.metadata["workflow_skill"] == "new-skill"
        assert mock_thread.metadata["workflow_stage"] == "new_stage"

    def test_set_state_preserves_other_metadata(self, mock_thread):
        """Setting workflow state preserves other metadata keys."""
        mock_thread.metadata["other_key"] = "other_value"

        state = WorkflowState(
            skill="test-skill",
            stage="stage1",
            workflow_started_at="2026-06-11T10:00:00+00:00",
        )

        set_workflow_state(mock_thread, state)

        assert mock_thread.metadata["other_key"] == "other_value"
        assert mock_thread.metadata["workflow_skill"] == "test-skill"


class TestClearWorkflowState:
    def test_clear_removes_active_workflow_keys(self, mock_thread):
        """clear_workflow_state removes skill, stage, and started_at."""
        mock_thread.metadata = {
            "workflow_skill": "test-skill",
            "workflow_stage": "stage1",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_stage_history": [],
        }

        clear_workflow_state(mock_thread)

        assert "workflow_skill" not in mock_thread.metadata
        assert "workflow_stage" not in mock_thread.metadata
        assert "workflow_started_at" not in mock_thread.metadata

    def test_clear_preserves_history(self, mock_thread):
        """clear_workflow_state preserves stage_history (by design)."""
        mock_thread.metadata = {
            "workflow_skill": "test-skill",
            "workflow_stage": "stage1",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_stage_history": [{"name": "stage1", "status": "completed"}],
        }

        clear_workflow_state(mock_thread)

        # History is intentionally kept (per design doc)
        assert "workflow_stage_history" in mock_thread.metadata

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
            "workflow_stage": "stage1",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            # but no workflow_skill
        }
        assert is_skill_active(mock_thread) is False


# ============================================================================
# 6. derive_happy_path Tests
# ============================================================================


class TestDeriveHappyPath:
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


# ============================================================================
# 7. build_skill_prompt Tests
# ============================================================================


class TestBuildSkillPromptNoActiveSkill:
    def test_no_active_workflow(self, mock_thread, skill_loader_empty):
        """Returns None if no active workflow."""
        result = build_skill_prompt(mock_thread, skill_loader_empty)
        assert result is None


class TestBuildSkillPromptSingleShot:
    def test_single_shot_skill(self, mock_thread, skill_without_stages):
        """Single-shot skill returns (instructions, None)."""
        # Mock the active skill
        mock_thread.metadata = {
            "workflow_skill": "single-shot",
            "workflow_stage": "run",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
        }

        # Create loader that returns our skill
        loader = MockSkillLoader([skill_without_stages])

        result = build_skill_prompt(mock_thread, loader)
        assert result is not None
        system_prompt, directive = result

        assert system_prompt == skill_without_stages.instructions
        assert directive is None


class TestBuildSkillPromptMultiStage:
    def test_multi_stage_skill_builds_directive(self, mock_thread, skill_with_stages):
        """Multi-stage skill returns (system_prompt, stage_directive)."""
        mock_thread.metadata = {
            "workflow_skill": "test-workflow",
            "workflow_stage": "stage_one",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_stage_history": [],
        }

        loader = MockSkillLoader([skill_with_stages])

        result = build_skill_prompt(mock_thread, loader)
        assert result is not None
        system_prompt, stage_directive = result

        assert system_prompt == skill_with_stages.instructions
        assert stage_directive is not None
        assert "WORKFLOW STATE" in stage_directive
        assert "stage_one" in stage_directive
        assert "Do stage one" in stage_directive

    def test_user_message_substitution(self, mock_thread_with_history):
        """Directive with {user_message} is substituted."""
        skill = SkillDefinition(
            name="test-skill",
            description="Test",
            instructions="# Test",
            stages_config={
                "initial_stage": "work",
                "stages": {
                    "work": {
                        "directive": "Process: {user_message}",
                        "gate": [{"label": "Done", "next": "done"}],
                    },
                },
            },
            has_stages=True,
        )

        mock_thread_with_history.metadata = {
            "workflow_skill": "test-skill",
            "workflow_stage": "work",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_stage_history": [],
        }

        loader = MockSkillLoader([skill])

        result = build_skill_prompt(mock_thread_with_history, loader)
        assert result is not None
        _, stage_directive = result

        assert stage_directive is not None
        # The last user message is "Thanks, here's the transcript:\n..."
        assert "Thanks, here's the transcript" in stage_directive

    def test_previous_output_from_history(self, mock_thread):
        """Stage directive includes previous output from history."""
        skill = SkillDefinition(
            name="test-skill",
            description="Test",
            instructions="# Test",
            stages_config={
                "initial_stage": "stage2",
                "stages": {
                    "stage1": {"directive": "First", "gate": []},
                    "stage2": {"directive": "Second", "gate": []},
                },
            },
            has_stages=True,
        )

        mock_thread.metadata = {
            "workflow_skill": "test-skill",
            "workflow_stage": "stage2",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_stage_history": [
                {
                    "name": "stage1",
                    "status": "completed",
                    "summary": "Stage 1 output: success!",
                },
            ],
        }

        loader = MockSkillLoader([skill])

        result = build_skill_prompt(mock_thread, loader)
        assert result is not None
        _, stage_directive = result

        assert stage_directive is not None
        assert "Stage 1 output: success!" in stage_directive

    def test_no_previous_output_on_first_stage(self, mock_thread):
        """First stage shows '(none — this is the first stage)'."""
        skill = SkillDefinition(
            name="test-skill",
            description="Test",
            instructions="# Test",
            stages_config={
                "initial_stage": "stage1",
                "stages": {
                    "stage1": {"directive": "First", "gate": []},
                },
            },
            has_stages=True,
        )

        mock_thread.metadata = {
            "workflow_skill": "test-skill",
            "workflow_stage": "stage1",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_stage_history": [],
        }

        loader = MockSkillLoader([skill])

        result = build_skill_prompt(mock_thread, loader)
        assert result is not None
        _, stage_directive = result

        assert stage_directive is not None
        assert "(none — this is the first stage)" in stage_directive

    def test_skill_delegation(self, mock_thread, skill_with_delegated_stage):
        """Stage with 'skill' key uses that skill's instructions."""
        single_shot = SkillDefinition(
            name="single-shot",
            description="Delegated",
            instructions="# Delegated Skill Instructions",
            stages_config=None,
            has_stages=False,
        )

        mock_thread.metadata = {
            "workflow_skill": "orchestrator",
            "workflow_stage": "delegate",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_stage_history": [],
        }

        loader = MockSkillLoader([skill_with_delegated_stage, single_shot])

        result = build_skill_prompt(mock_thread, loader)
        assert result is not None
        system_prompt, stage_directive = result

        # System prompt should be from the delegated skill
        assert system_prompt == single_shot.instructions
        assert "# Delegated Skill Instructions" in system_prompt

    def test_missing_skill_returns_none(self, mock_thread):
        """Returns None if skill not found."""
        mock_thread.metadata = {
            "workflow_skill": "missing-skill",
            "workflow_stage": "stage1",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
        }

        loader = MockSkillLoader([])

        result = build_skill_prompt(mock_thread, loader)

        assert result is None

    def test_missing_stage_returns_instructions_only(self, mock_thread):
        """Returns (instructions, None) if current stage not found."""
        skill = SkillDefinition(
            name="test-skill",
            description="Test",
            instructions="# Test Skill",
            stages_config={
                "initial_stage": "stage1",
                "stages": {
                    "stage1": {"directive": "Do it", "gate": []},
                },
            },
            has_stages=True,
        )

        mock_thread.metadata = {
            "workflow_skill": "test-skill",
            "workflow_stage": "missing_stage",  # doesn't exist in config
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
        }

        loader = MockSkillLoader([skill])

        result = build_skill_prompt(mock_thread, loader)
        assert result is not None
        system_prompt, stage_directive = result

        assert system_prompt == skill.instructions
        assert stage_directive is None

    def test_stage_directive_format(self, mock_thread):
        """Stage directive has correct format with markers."""
        skill = SkillDefinition(
            name="test-skill",
            description="Test",
            instructions="# Test",
            stages_config={
                "initial_stage": "step1",
                "stages": {
                    "step1": {
                        "directive": "Do this now.",
                        "gate": [],
                    },
                },
            },
            has_stages=True,
        )

        mock_thread.metadata = {
            "workflow_skill": "test-skill",
            "workflow_stage": "step1",
            "workflow_started_at": "2026-06-11T10:00:00+00:00",
            "workflow_stage_history": [],
        }

        loader = MockSkillLoader([skill])

        result = build_skill_prompt(mock_thread, loader)
        assert result is not None
        _, stage_directive = result

        assert stage_directive is not None
        assert "--- WORKFLOW STATE ---" in stage_directive
        assert "--- END WORKFLOW STATE ---" in stage_directive
        assert "=== STAGE DIRECTIVE (FOLLOW THIS EXACTLY) ===" in stage_directive
        assert "=== END DIRECTIVE ===" in stage_directive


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
def skill_loader_populated(skill_with_stages, skill_without_stages) -> MockSkillLoader:
    """Loader with standard test skills."""
    return MockSkillLoader([skill_with_stages, skill_without_stages])
