"""End-to-end workflow integration tests."""

from __future__ import annotations

import asyncio

from src.config import ApprovalConfig
from src.events import EventType
from src.skills import get_workflow_state
from src.thread import ThreadState
from tests.integration.conftest import (
    FakeFunction,
    FakeToolCall,
    make_text_response,
    make_tool_response,
)
from tests.integration.test_adapter_webhook import FakeAdapter


class TestMeetingNotesWorkflow:
    async def test_full_webhook_to_approval_to_execution(
        self, client, mock_llm, register_tool
    ):
        # Setup
        tickets_created = []

        def create_ticket(**kwargs):
            tickets_created.append(kwargs.get("title", "untitled"))
            return f"JIRA-{len(tickets_created)} created"

        register_tool(
            "create_jira_ticket",
            handler=create_ticket,
            description="Create a Jira ticket",
            parameters={"type": "object", "properties": {"title": {"type": "string"}}},
        )

        config = ApprovalConfig(
            default="none",
            timeout_seconds=180,
            actions={"create_jira_ticket": "require"},
        )
        manager = client._transport.app.state.thread_manager
        manager.approval_config = config

        adapter = FakeAdapter(respond_to={EventType.CRON_RESULT})
        manager.adapter = adapter

        # LLM responses: first returns 3 tool calls, after approval+execution the loop continues
        mock_llm.side_effect = [
            make_tool_response(
                [
                    FakeToolCall(
                        id="tc1",
                        function=FakeFunction(
                            name="create_jira_ticket",
                            arguments='{"title":"Action item 1"}',
                        ),
                    ),
                    FakeToolCall(
                        id="tc2",
                        function=FakeFunction(
                            name="create_jira_ticket",
                            arguments='{"title":"Action item 2"}',
                        ),
                    ),
                    FakeToolCall(
                        id="tc3",
                        function=FakeFunction(
                            name="create_jira_ticket",
                            arguments='{"title":"Action item 3"}',
                        ),
                    ),
                ],
                content="I'll create 3 tickets from the meeting notes.",
            ),
        ]

        # Step 1: Webhook arrives
        resp = await client.post(
            "/hooks/transcriber",
            json={"payload": "Meeting transcript: discussed 3 action items..."},
        )
        assert resp.status_code == 201
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.3)

        # Step 2: Thread should be awaiting approval
        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.AWAITING_APPROVAL
        assert len(thread.pending_approval) == 3

        # Step 3: Adapter should have posted the approval request
        assert any(
            "approval" in msg.lower() or "require" in msg.lower()
            for _, msg in adapter.sent
        )

        # Step 4: Human approves
        await client.post(f"/threads/{thread_id}/approve")
        await asyncio.sleep(0.3)

        # Step 5: Tools should have executed
        assert thread.state == ThreadState.ACTIVE
        assert thread.pending_approval is None
        assert len(tickets_created) == 3

        tool_msgs = [m for m in thread.history if m.get("role") == "tool"]
        assert len(tool_msgs) == 3
        assert "JIRA-1 created" in tool_msgs[0]["content"]

        # Adapter should have sent approval confirmation
        assert any(
            "approved" in msg.lower() or "executed" in msg.lower()
            for _, msg in adapter.sent
        )

    async def test_webhook_to_rejection_to_revised_request(
        self, client, mock_llm, register_tool
    ):
        tickets_created = []

        def create_ticket(**kwargs):
            tickets_created.append(kwargs.get("title", "untitled"))
            return f"JIRA-{len(tickets_created)} created"

        register_tool(
            "create_jira_ticket",
            handler=create_ticket,
            description="Create a Jira ticket",
            parameters={"type": "object", "properties": {"title": {"type": "string"}}},
        )

        config = ApprovalConfig(
            default="none",
            timeout_seconds=180,
            actions={"create_jira_ticket": "require"},
        )
        manager = client._transport.app.state.thread_manager
        manager.approval_config = config
        adapter = FakeAdapter(respond_to={EventType.CRON_RESULT, EventType.MESSAGE})
        manager.adapter = adapter

        mock_llm.side_effect = [
            # First: propose 3 tickets
            make_tool_response(
                [
                    FakeToolCall(
                        id="tc1",
                        function=FakeFunction(
                            name="create_jira_ticket",
                            arguments='{"title":"Item 1"}',
                        ),
                    ),
                    FakeToolCall(
                        id="tc2",
                        function=FakeFunction(
                            name="create_jira_ticket",
                            arguments='{"title":"Item 2"}',
                        ),
                    ),
                    FakeToolCall(
                        id="tc3",
                        function=FakeFunction(
                            name="create_jira_ticket",
                            arguments='{"title":"Item 3"}',
                        ),
                    ),
                ],
                content="Creating 3 tickets",
            ),
            # After rejection with "only the first": propose 1 ticket
            make_tool_response(
                [
                    FakeToolCall(
                        id="tc4",
                        function=FakeFunction(
                            name="create_jira_ticket",
                            arguments='{"title":"Item 1"}',
                        ),
                    ),
                ],
                content="Creating just the first ticket",
            ),
        ]

        # Webhook
        resp = await client.post("/hooks/transcriber", json={"payload": "transcript"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.3)

        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.AWAITING_APPROVAL
        assert len(thread.pending_approval) == 3

        # Reject with instructions
        await client.post(
            f"/threads/{thread_id}/message",
            json={"content": "only create the first one"},
        )
        await asyncio.sleep(0.3)

        # Should be awaiting approval again with just 1 ticket
        assert thread.state == ThreadState.AWAITING_APPROVAL
        assert len(thread.pending_approval) == 1
        assert tickets_created == []  # nothing executed yet

        # Now approve
        await client.post(f"/threads/{thread_id}/approve")
        await asyncio.sleep(0.3)

        assert thread.state == ThreadState.ACTIVE
        assert len(tickets_created) == 1

    async def test_multi_event_conversation_flow(self, client, mock_llm):
        adapter = FakeAdapter(respond_to={EventType.MESSAGE})
        manager = client._transport.app.state.thread_manager
        manager.adapter = adapter

        mock_llm.side_effect = [
            make_text_response("Got your first message"),
            make_text_response("Processed the cron result"),
            make_text_response("Got your follow-up"),
        ]

        # Turn 1: user message
        resp = await client.post("/threads", json={"content": "Hello"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.2)

        # Turn 2: cron event (same thread)
        await client.post(
            f"/threads/{thread_id}/cron",
            json={"job_name": "backup", "status": "success", "output": "done"},
        )
        await asyncio.sleep(0.2)

        # Turn 3: follow-up message
        await client.post(
            f"/threads/{thread_id}/message", json={"content": "What happened?"}
        )
        await asyncio.sleep(0.2)

        thread = manager._threads[thread_id]

        # History should have 6 entries: 3 user/system + 3 assistant
        user_msgs = [m for m in thread.history if m["role"] == "user"]
        assistant_msgs = [m for m in thread.history if m["role"] == "assistant"]
        assert len(user_msgs) == 3
        assert len(assistant_msgs) == 3

        # Adapter should have sent 2 messages (MESSAGE events only, not CRON_RESULT)
        message_sends = [(tid, msg) for tid, msg in adapter.sent if tid == thread_id]
        assert len(message_sends) == 2
        assert "first message" in message_sends[0][1].lower()
        assert "follow-up" in message_sends[1][1].lower()


class TestSkillWorkflowE2E:
    """Comprehensive end-to-end test of the standup-summarizer skill workflow.

    Demonstrates the full skill workflow lifecycle, testing:
    - Skill activation and initial stage setup
    - Gate advancement between stages
    - State transitions with proper timestamps
    - Metadata persistence
    - Stage history accumulation
    """

    async def test_full_standup_summarizer_workflow_with_gate_advancement(
        self, client, mock_llm
    ):
        """Complete workflow: activate, advance through gate, verify history.

        Tests the core workflow mechanics:
        1. Activate standup-summarizer skill → stage set to summarize
        2. LLM processes → stage marked at_gate
        3. Submit gate response → advance to publish stage
        4. Verify state transitions and stage history
        5. Verify metadata persistence
        """
        manager = client._transport.app.state.thread_manager

        # Mock LLM responses BEFORE any requests so the drain loop has
        # them ready:
        #   [0] initial POST /threads message
        #   [1] skill-activation synthetic event (summarize stage)
        #   [2] gate-advance synthetic event (publish stage)
        mock_llm.side_effect = [
            make_text_response("Acknowledged"),
            make_text_response(
                "Summary: alice done, bob in progress\nActions: follow up"
            ),
            make_text_response("Published to Confluence"),
        ]

        resp = await client.post("/threads", json={"content": "test standup"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.3)

        # Step 1: Activate skill
        resp = await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        assert resp.status_code == 201
        assert resp.json()["skill"] == "standup-summarizer"
        await asyncio.sleep(0.5)

        # Step 2: Verify at_gate status
        resp = await client.get(f"/threads/{thread_id}/workflow")
        workflow = resp.json()
        assert workflow["active"] is True
        assert workflow["stage"] == "summarize"
        assert workflow["stages"][0]["status"] == "at_gate"

        # Step 3: Submit gate response (advance to publish)
        resp = await client.post(
            f"/threads/{thread_id}/gate",
            json={"option": "publish"},
        )
        assert resp.status_code == 200, f"Gate failed: {resp.json()}"
        assert resp.json()["stage"] == "publish"
        await asyncio.sleep(0.5)

        # Step 4: Verify summarize completed
        resp = await client.get(f"/threads/{thread_id}/workflow")
        workflow = resp.json()
        assert workflow["stages"][0]["status"] == "completed"
        assert workflow["stages"][0]["completed_at"] is not None

        # Step 5: Verify internal state
        thread = manager._threads[thread_id]
        ws = get_workflow_state(thread)
        assert ws is not None
        assert len(ws.stage_history) >= 2
        summarize_hist = [h for h in ws.stage_history if h.name == "summarize"][0]
        assert summarize_hist.status == "completed"
        assert summarize_hist.started_at is not None
        assert summarize_hist.completed_at is not None

    async def test_workflow_gate_response_with_message(self, client, mock_llm):
        """Gate response can include a message for context."""
        # Mock LLM: [0] initial msg, [1] summarize stage, [2] revise stage
        mock_llm.side_effect = [
            make_text_response("Acknowledged"),
            make_text_response("Summary"),
            make_text_response("Revised summary"),
        ]

        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.3)

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        await asyncio.sleep(0.5)

        # Submit gate with message — should advance to revise stage
        resp = await client.post(
            f"/threads/{thread_id}/gate",
            json={"option": "revise", "message": "Make it concise"},
        )
        assert resp.status_code == 200, f"Gate failed: {resp.json()}"
        assert resp.json()["stage"] == "revise"
        await asyncio.sleep(0.3)

        # Verify the gate message ended up in thread history
        manager = client._transport.app.state.thread_manager
        thread = manager._threads[thread_id]
        user_msgs = [m for m in thread.history if m.get("role") == "user"]
        assert any("Make it concise" in m.get("content", "") for m in user_msgs)

    async def test_workflow_gate_cancellation(self, client, mock_llm):
        """Choosing cancel (next=done) clears the workflow."""
        # Mock LLM: [0] initial msg, [1] summarize stage
        mock_llm.side_effect = [
            make_text_response("Acknowledged"),
            make_text_response("Summary"),
        ]

        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.3)

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        await asyncio.sleep(0.5)

        # Submit cancel — the "❌ Cancel" option has next: done
        resp = await client.post(
            f"/threads/{thread_id}/gate",
            json={"option": "done"},
        )
        assert resp.status_code == 200

        # Workflow should be cleared (advance_stage returns "done" and
        # calls clear_workflow_state)
        manager = client._transport.app.state.thread_manager
        thread = manager._threads[thread_id]
        ws = get_workflow_state(thread)
        assert ws is None, "Workflow should be cleared after cancel"

    async def test_workflow_stage_history_accumulates(self, client, mock_llm):
        """Stage history entries accumulate with proper fields."""
        # Mock LLM: [0] initial msg, [1] summarize stage
        mock_llm.side_effect = [
            make_text_response("Acknowledged"),
            make_text_response("Summary"),
        ]

        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.3)

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        await asyncio.sleep(0.6)

        manager = client._transport.app.state.thread_manager
        thread = manager._threads[thread_id]
        ws = get_workflow_state(thread)
        assert ws is not None

        # Verify history entries have required fields
        assert len(ws.stage_history) >= 1
        for entry in ws.stage_history:
            assert entry.name is not None
            assert entry.status is not None
            assert entry.started_at is not None
            if entry.status == "completed":
                assert entry.completed_at is not None

    async def test_workflow_metadata_persists(self, client, mock_llm):
        """Workflow metadata persists across requests."""
        # Mock LLM: [0] initial msg, [1] summarize stage
        mock_llm.side_effect = [
            make_text_response("Acknowledged"),
            make_text_response("Summary"),
        ]

        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.3)

        await client.post(
            f"/threads/{thread_id}/skill",
            json={"skill": "standup-summarizer"},
        )
        await asyncio.sleep(0.5)

        manager = client._transport.app.state.thread_manager
        thread = manager._threads[thread_id]

        # Verify metadata
        assert thread.metadata.get("workflow_skill") == "standup-summarizer"
        assert thread.metadata.get("workflow_started_at") is not None
        assert thread.metadata.get("workflow_stage") == "summarize"
        assert thread.metadata.get("workflow_stage_history") is not None

        # Verify persists after another request
        await client.get(f"/threads/{thread_id}/workflow")
        assert thread.metadata.get("workflow_skill") == "standup-summarizer"
