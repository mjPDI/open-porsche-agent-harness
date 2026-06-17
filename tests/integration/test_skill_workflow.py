"""
Comprehensive integration tests for the workflow stage machine API flow.

Tests the full gate-based workflow lifecycle:
  1. Skill Activation — POST /threads/{id}/skill activates skills
  2. Workflow Status — GET /threads/{id}/workflow returns stage details
  3. Full Gate Flow — POST /threads/{id}/gate advances through stages
  4. State Persistence — workflow state survives multiple operations
  5. Error Handling — proper HTTP status codes for invalid operations
  6. Multi-stage Orchestration — complex workflows with nested skills
"""

from __future__ import annotations

import asyncio
from datetime import datetime

from src.skills import (
    get_workflow_state,
    is_skill_active,
)
from tests.integration.conftest import (
    make_text_response,
)


def _get_manager(client):
    """Extract ThreadManager from the ASGI app bound to the client."""
    return client._transport.app.state.thread_manager


def _get_skill_loader(client):
    """Extract SkillLoader from the ASGI app bound to the client."""
    return client._transport.app.state.skill_loader


# ============================================================================
# 1. SKILL ACTIVATION
# ============================================================================


class TestSkillActivation:
    """Tests for POST /threads/{id}/skill — activating skills on threads."""

    async def test_activate_skill_returns_201(self, client, mock_llm):
        """POST /threads/{id}/skill with valid skill returns 201."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        resp = await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["active"] is True
        assert data["skill"] == "standup-summarizer"

    async def test_activate_skill_sets_metadata(self, client, mock_llm):
        """Activating a skill sets workflow_* metadata on the thread."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        await asyncio.sleep(0.2)

        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        assert is_skill_active(thread)
        ws = get_workflow_state(thread)
        assert ws is not None
        assert ws.skill == "standup-summarizer"
        assert ws.stage == "summarize"  # initial_stage from stages.yaml

    async def test_activate_nonexistent_skill_returns_404(self, client):
        """POST /threads/{id}/skill with non-existent skill returns 404."""
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        resp = await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "nonexistent-skill"},
        )
        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()

    async def test_activate_skill_on_thread_with_active_skill_returns_409(
        self, client, mock_llm
    ):
        """POST /threads/{id}/skill when skill already active returns 409."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post(
            "/threads",
            json={"content": "test", "skill": "standup-summarizer"},
        )
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        # Try to activate another skill
        resp = await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "workflow-orchestrator"},
        )
        assert resp.status_code == 409
        assert "already active" in resp.json()["detail"].lower()

    async def test_activate_skill_on_nonexistent_thread_returns_404(self, client):
        """POST /threads/{id}/skill on non-existent thread returns 404."""
        resp = await client.post(
            "/threads/nonexistent-thread-id/skill",
            json={"skill": "standup-summarizer"},
        )
        assert resp.status_code == 404

    async def test_activate_skill_with_stages_initializes_history(
        self, client, mock_llm
    ):
        """Activating a staged skill initializes stage_history."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        await asyncio.sleep(0.1)

        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        ws = get_workflow_state(thread)
        assert ws is not None
        assert len(ws.stage_history) == 1
        assert ws.stage_history[0].name == "summarize"
        # After LLM response, stage moves to at_gate (waiting for gate action)
        assert ws.stage_history[0].status in ("running", "at_gate")
        assert ws.stage_history[0].started_at is not None

    async def test_activate_skill_with_workflow_started_at(self, client, mock_llm):
        """Workflow state contains workflow_started_at timestamp."""
        before = datetime.now().isoformat()
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        await asyncio.sleep(0.1)

        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        ws = get_workflow_state(thread)
        assert ws is not None
        assert ws.workflow_started_at is not None
        # Basic sanity check that timestamp is recent
        assert before < ws.workflow_started_at

    async def test_create_thread_with_skill_field_activates_skill(
        self, client, mock_llm
    ):
        """POST /threads with skill field activates the skill on the new thread."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post(
            "/threads",
            json={"content": "test", "skill": "standup-summarizer"},
        )
        assert resp.status_code == 201
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.2)

        # Verify the skill was activated by checking internal thread state
        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        assert is_skill_active(thread)
        ws = get_workflow_state(thread)
        assert ws is not None
        assert ws.skill == "standup-summarizer"
        assert ws.stage == "summarize"


# ============================================================================
# 2. WORKFLOW STATUS ENDPOINT
# ============================================================================


class TestWorkflowStatus:
    """Tests for GET /threads/{id}/workflow — inspecting workflow state."""

    async def test_get_workflow_when_no_skill_active(self, client):
        """GET /threads/{id}/workflow returns empty when no skill active."""
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        resp = await client.get(f"/threads/{thread_id}/workflow")
        assert resp.status_code == 200
        data = resp.json()
        assert data["active"] is False
        assert data["skill"] is None
        assert data["stage"] is None
        assert data["stages"] == []

    async def test_get_workflow_after_skill_activation(self, client, mock_llm):
        """GET /threads/{id}/workflow returns skill and stage after activation."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        await asyncio.sleep(0.1)

        resp = await client.get(f"/threads/{thread_id}/workflow")
        data = resp.json()
        assert data["active"] is True
        assert data["skill"] == "standup-summarizer"
        assert data["stage"] == "summarize"
        assert data["started_at"] is not None

    async def test_workflow_includes_all_stages(self, client, mock_llm):
        """GET /threads/{id}/workflow includes the happy-path stages."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        await asyncio.sleep(0.1)

        resp = await client.get(f"/threads/{thread_id}/workflow")
        data = resp.json()
        stage_names = [s["name"] for s in data["stages"]]
        # standup-summarizer happy path: summarize → publish
        # (revise is an alternative branch, not in the happy path)
        assert stage_names == ["summarize", "publish"]

    async def test_workflow_stage_detail_structure(self, client, mock_llm):
        """Each stage in workflow includes name, status, timestamps, summary."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        await asyncio.sleep(0.1)

        resp = await client.get(f"/threads/{thread_id}/workflow")
        data = resp.json()
        first_stage = data["stages"][0]
        assert "name" in first_stage
        assert "status" in first_stage
        assert "started_at" in first_stage
        assert "completed_at" in first_stage
        assert "summary" in first_stage
        assert "gate" in first_stage

    async def test_workflow_stage_index_points_to_current(self, client, mock_llm):
        """stage_index in response matches the current stage in stages list."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        await asyncio.sleep(0.1)

        resp = await client.get(f"/threads/{thread_id}/workflow")
        data = resp.json()
        current_stage_name = data["stage"]
        stage_index = data["stage_index"]
        assert data["stages"][stage_index]["name"] == current_stage_name

    async def test_get_workflow_on_nonexistent_thread_returns_404(self, client):
        """GET /threads/{id}/workflow on non-existent thread returns 404."""
        resp = await client.get("/threads/nonexistent-id/workflow")
        assert resp.status_code == 404

    async def test_workflow_includes_gate_field_for_all_stages(self, client, mock_llm):
        """Gate field exists for all stages."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        await asyncio.sleep(0.1)

        resp = await client.get(f"/threads/{thread_id}/workflow")
        data = resp.json()
        # All stages should have a gate field
        for stage in data["stages"]:
            assert "gate" in stage

    async def test_workflow_status_on_multi_stage_workflow(self, client, mock_llm):
        """Workflow status works with complex multi-stage workflows."""
        mock_llm.return_value = make_text_response("Workflow orchestrator activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "workflow-orchestrator"},
        )
        await asyncio.sleep(0.1)

        resp = await client.get(f"/threads/{thread_id}/workflow")
        data = resp.json()
        assert data["active"] is True
        assert data["skill"] == "workflow-orchestrator"
        # workflow-orchestrator happy path: summarize → publish → match_tickets → work_briefs → adr_gate
        assert len(data["stages"]) >= 5
        assert data["stages"][0]["name"] == "summarize"


# ============================================================================
# 3. GATE API ENDPOINTS
# ============================================================================


class TestGateAPIEndpoints:
    """Tests for POST /threads/{id}/gate — responding to workflow gates."""

    async def test_gate_on_nonexistent_thread_returns_404(self, client):
        """POST /threads/{id}/gate on non-existent thread returns 404."""
        resp = await client.post(
            "/threads/nonexistent-id/gate",
            json={"option": "some-value"},
        )
        assert resp.status_code == 404

    async def test_gate_without_active_skill_returns_400(self, client):
        """POST /threads/{id}/gate without active skill returns 400."""
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        resp = await client.post(
            f"/threads/{thread_id}/gate",
            json={"option": "some-value"},
        )
        assert resp.status_code == 400
        assert "no skill" in resp.json()["detail"].lower()

    async def test_gate_response_with_invalid_option_returns_400(
        self, client, mock_llm
    ):
        """POST /threads/{id}/gate with invalid option returns 400."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        await asyncio.sleep(0.3)

        # Submit gate response with an option that doesn't exist in the stages.yaml
        resp = await client.post(
            f"/threads/{thread_id}/gate",
            json={"option": "totally-bogus-option"},
        )
        # Should get 400 — either because the stage is still running (no gate yet)
        # or because the option is invalid
        assert resp.status_code == 400


# ============================================================================
# 4. STATE PERSISTENCE
# ============================================================================


class TestStatePersistence:
    """Tests for workflow state persistence across operations."""

    async def test_skill_remains_active_after_get_workflow(self, client, mock_llm):
        """Skill stays active after calling GET /threads/{id}/workflow."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        await asyncio.sleep(0.2)

        # First check
        resp = await client.get(f"/threads/{thread_id}/workflow")
        assert resp.json()["active"] is True

        await asyncio.sleep(0.1)

        # Second check
        resp = await client.get(f"/threads/{thread_id}/workflow")
        assert resp.json()["active"] is True
        assert resp.json()["skill"] == "standup-summarizer"

    async def test_stage_history_has_required_fields(self, client, mock_llm):
        """Each stage history entry includes name, status, timestamps."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        await asyncio.sleep(0.2)

        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        ws = get_workflow_state(thread)
        assert ws is not None
        entry = ws.stage_history[0]

        assert entry.name == "summarize"
        # After LLM response, status is at_gate (waiting for gate action)
        assert entry.status in ("running", "at_gate")
        assert entry.started_at is not None

    async def test_metadata_persists_to_store(self, client, mock_llm):
        """Metadata updates are flushed to SQLite store."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        await asyncio.sleep(0.2)

        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        assert is_skill_active(thread)

        # Metadata should be persisted to store
        if manager.store:
            stored_thread = await manager.store.get_thread(thread_id)
            assert stored_thread is not None
            metadata = stored_thread.get("metadata", {})
            assert metadata.get("workflow_skill") == "standup-summarizer"


# ============================================================================
# 5. ERROR HANDLING
# ============================================================================


class TestErrorHandling:
    """Tests for error handling and edge cases."""

    async def test_delete_skill_cancels_workflow(self, client, mock_llm):
        """DELETE /threads/{id}/skill cancels active workflow."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        await asyncio.sleep(0.1)

        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        assert is_skill_active(thread)

        # Delete the skill
        resp = await client.delete(f"/threads/{thread_id}/skill")
        assert resp.status_code == 200
        data = resp.json()
        assert data["cancelled"] is True

        # Skill should be cleared
        assert not is_skill_active(thread)

    async def test_delete_skill_returns_400_if_no_skill_active(self, client):
        """DELETE /threads/{id}/skill returns 400 if no skill is active."""
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        resp = await client.delete(f"/threads/{thread_id}/skill")
        assert resp.status_code == 400
        assert "no skill" in resp.json()["detail"].lower()

    async def test_delete_skill_on_nonexistent_thread_returns_404(self, client):
        """DELETE /threads/{id}/skill on non-existent thread returns 404."""
        resp = await client.delete("/threads/nonexistent-id/skill")
        assert resp.status_code == 404


# ============================================================================
# 6. MULTI-STAGE ORCHESTRATION
# ============================================================================


class TestMultiStageOrchestration:
    """Tests for complex multi-stage workflows."""

    async def test_workflow_orchestrator_has_multiple_stages(self, client, mock_llm):
        """workflow-orchestrator skill has multiple stages in happy path."""
        mock_llm.return_value = make_text_response("Orchestrator activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "workflow-orchestrator"},
        )
        await asyncio.sleep(0.1)

        resp = await client.get(f"/threads/{thread_id}/workflow")
        data = resp.json()
        # Should have multiple stages (not all 10 may be in happy path)
        assert len(data["stages"]) >= 5

    async def test_multi_stage_workflow_shows_all_stages_in_order(
        self, client, mock_llm
    ):
        """Multi-stage workflow shows happy-path stages in order."""
        mock_llm.return_value = make_text_response("Orchestrator activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "workflow-orchestrator"},
        )
        await asyncio.sleep(0.1)

        resp = await client.get(f"/threads/{thread_id}/workflow")
        data = resp.json()
        # Verify we're at the first stage
        assert data["stage"] == "summarize"
        assert data["stage_index"] == 0
        # Verify happy-path stages are listed in order
        stage_names = [s["name"] for s in data["stages"]]
        # workflow-orchestrator happy path: summarize → publish → match_tickets → work_briefs → adr_gate
        happy_path = [
            "summarize",
            "publish",
            "match_tickets",
            "work_briefs",
            "adr_gate",
        ]
        assert stage_names == happy_path

    async def test_workflow_state_in_thread_metadata(self, client, mock_llm):
        """Workflow state stored in thread metadata is correct."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        await asyncio.sleep(0.2)

        manager = _get_manager(client)
        thread = manager._threads[thread_id]

        # Check metadata directly
        ws = get_workflow_state(thread)
        assert ws is not None
        assert ws.skill == "standup-summarizer"
        assert ws.stage == "summarize"
        assert len(ws.stage_history) == 1
        # Check that metadata has the workflow fields
        assert thread.metadata.get("workflow_skill") == "standup-summarizer"
        assert thread.metadata.get("workflow_stage") == "summarize"
        assert thread.metadata.get("workflow_started_at") is not None


# ============================================================================
# 7. WORKFLOW RESPONSE VALIDATION
# ============================================================================


class TestWorkflowResponseValidation:
    """Tests to validate the structure and content of workflow responses."""

    async def test_workflow_response_has_all_required_fields(self, client, mock_llm):
        """WorkflowResponse includes all required fields."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post(
            "/threads",
            json={"content": "test", "skill": "standup-summarizer"},
        )
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        resp = await client.get(f"/threads/{thread_id}/workflow")
        data = resp.json()

        # Check required fields
        assert "active" in data
        assert "skill" in data
        assert "stage" in data
        assert "stage_index" in data
        assert "started_at" in data
        assert "stages" in data

    async def test_skill_activation_response_includes_workflow_fields(
        self, client, mock_llm
    ):
        """Skill activation response includes workflow fields."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]

        resp = await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        data = resp.json()

        assert data["active"] is True
        assert "skill" in data
        assert "stage" in data
        assert "stages" in data
        assert len(data["stages"]) > 0

    async def test_each_stage_has_required_fields(self, client, mock_llm):
        """Each stage object has all required fields."""
        mock_llm.return_value = make_text_response("Skill activated")
        resp = await client.post(
            "/threads",
            json={"content": "test", "skill": "standup-summarizer"},
        )
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        resp = await client.get(f"/threads/{thread_id}/workflow")
        data = resp.json()

        for stage in data["stages"]:
            assert "name" in stage
            assert "status" in stage
            assert "started_at" in stage
            assert "completed_at" in stage
            assert "summary" in stage
            assert "gate" in stage
