"""
Integration tests for the approval flow.
"""

import asyncio

import pytest

from src.config import ApprovalConfig
from src.events import EventType
from src.thread import ThreadState
from tests.integration.conftest import (
    FakeFunction,
    FakeToolCall,
    make_text_response,
    make_tool_response,
)


def _get_manager(client):
    """Extract ThreadManager from the ASGI app bound to the client."""
    return client._transport.app.state.thread_manager


def _set_approval_config(client, config):
    manager = _get_manager(client)
    manager.approval_config = config
    # Also update any existing threads' drain tasks won't pick this up,
    # but new threads created after this will use it.


APPROVAL_CONFIG = ApprovalConfig(
    default="none",
    timeout_seconds=180,
    actions={"create_jira_ticket": "require"},
)


@pytest.fixture
def approval_setup(client, mock_llm, register_tool):
    """Set up approval config and register the tool."""
    _set_approval_config(client, APPROVAL_CONFIG)
    register_tool(
        "create_jira_ticket",
        handler=lambda **kwargs: "JIRA-123 created",
        description="Create a Jira ticket",
        parameters={"type": "object", "properties": {"title": {"type": "string"}}},
    )
    return mock_llm


def _tool_call_response():
    return make_tool_response(
        [
            FakeToolCall(
                id="tc_1",
                function=FakeFunction(
                    name="create_jira_ticket", arguments='{"title":"bug"}'
                ),
            )
        ],
        content="I need to create a ticket.",
    )


async def _create_thread_awaiting_approval(client, mock_llm):
    """Helper: create a thread that enters AWAITING_APPROVAL state."""
    mock_llm.return_value = _tool_call_response()
    resp = await client.post("/threads", json={"content": "Create a ticket"})
    thread_id = resp.json()["thread_id"]
    await asyncio.sleep(0.2)
    return thread_id


class TestApprovalRoutes:
    async def test_approve_endpoint_returns_200(self, client, approval_setup):
        thread_id = await _create_thread_awaiting_approval(client, approval_setup)
        resp = await client.post(f"/threads/{thread_id}/approve")
        assert resp.status_code == 200

    async def test_reject_endpoint_returns_200(self, client, approval_setup):
        thread_id = await _create_thread_awaiting_approval(client, approval_setup)
        resp = await client.post(f"/threads/{thread_id}/reject")
        assert resp.status_code == 200

    async def test_approve_nonexistent_thread_404(self, client):
        resp = await client.post("/threads/nonexistent123/approve")
        assert resp.status_code == 404

    async def test_reject_nonexistent_thread_404(self, client):
        resp = await client.post("/threads/nonexistent123/reject")
        assert resp.status_code == 404


class TestApprovalBehavior:
    async def test_require_action_pauses_thread(self, client, approval_setup):
        thread_id = await _create_thread_awaiting_approval(client, approval_setup)
        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.AWAITING_APPROVAL
        assert thread.pending_approval is not None
        assert thread.pending_approval[0]["name"] == "create_jira_ticket"

    async def test_approve_executes_pending_calls(self, client, approval_setup):
        thread_id = await _create_thread_awaiting_approval(client, approval_setup)
        await client.post(f"/threads/{thread_id}/approve")
        await asyncio.sleep(0.2)

        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.ACTIVE
        assert thread.pending_approval is None
        # Tool result should be in history
        tool_msgs = [m for m in thread.history if m.get("role") == "tool"]
        assert len(tool_msgs) >= 1
        assert "JIRA-123 created" in tool_msgs[-1]["content"]

    async def test_reject_discards_pending_calls(self, client, approval_setup):
        thread_id = await _create_thread_awaiting_approval(client, approval_setup)
        await client.post(f"/threads/{thread_id}/reject")
        await asyncio.sleep(0.2)

        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.ACTIVE
        assert thread.pending_approval is None
        # No tool result should have been added after the assistant message
        tool_msgs = [m for m in thread.history if m.get("role") == "tool"]
        assert len(tool_msgs) == 0

    async def test_message_yes_approves(self, client, approval_setup):
        thread_id = await _create_thread_awaiting_approval(client, approval_setup)
        await client.post(f"/threads/{thread_id}/message", json={"content": "yes"})
        await asyncio.sleep(0.2)

        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.ACTIVE
        assert thread.pending_approval is None
        tool_msgs = [m for m in thread.history if m.get("role") == "tool"]
        assert len(tool_msgs) >= 1
        assert "JIRA-123 created" in tool_msgs[-1]["content"]

    async def test_message_yes_case_insensitive(self, client, approval_setup):
        for word in ["YES", "Yes"]:
            # Create a fresh thread for each case
            approval_setup.return_value = _tool_call_response()
            thread_id = await _create_thread_awaiting_approval(client, approval_setup)
            await client.post(f"/threads/{thread_id}/message", json={"content": word})
            await asyncio.sleep(0.2)

            manager = _get_manager(client)
            thread = manager._threads[thread_id]
            assert thread.state == ThreadState.ACTIVE, f"Failed for '{word}'"
            tool_msgs = [m for m in thread.history if m.get("role") == "tool"]
            assert len(tool_msgs) >= 1, f"No tool msg for '{word}'"

    async def test_message_other_rejects_and_starts_new_turn(
        self, client, approval_setup
    ):
        thread_id = await _create_thread_awaiting_approval(client, approval_setup)
        # Next LLM call (for the new turn) should return text
        approval_setup.return_value = make_text_response("Okay, never mind.")
        await client.post(
            f"/threads/{thread_id}/message", json={"content": "no, do something else"}
        )
        await asyncio.sleep(0.2)

        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.ACTIVE
        assert thread.pending_approval is None
        # The rejection message + new turn should have produced an assistant response
        assistant_msgs = [m for m in thread.history if m.get("role") == "assistant"]
        assert any("never mind" in m.get("content", "") for m in assistant_msgs)


class TestApprovalThreadState:
    async def test_thread_state_active_by_default(self, client, mock_llm):
        resp = await client.post("/threads", json={"content": "Hello"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)
        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.ACTIVE

    async def test_thread_state_transitions_to_awaiting(self, client, approval_setup):
        thread_id = await _create_thread_awaiting_approval(client, approval_setup)
        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.AWAITING_APPROVAL

    async def test_thread_state_returns_to_active_after_approve(
        self, client, approval_setup
    ):
        thread_id = await _create_thread_awaiting_approval(client, approval_setup)
        await client.post(f"/threads/{thread_id}/approve")
        await asyncio.sleep(0.2)
        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.ACTIVE

    async def test_thread_state_returns_to_active_after_reject(
        self, client, approval_setup
    ):
        thread_id = await _create_thread_awaiting_approval(client, approval_setup)
        await client.post(f"/threads/{thread_id}/reject")
        await asyncio.sleep(0.2)
        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.ACTIVE

    async def test_thread_state_returns_to_active_after_timeout(
        self, client, mock_llm, register_tool
    ):
        config = ApprovalConfig(
            default="none",
            timeout_seconds=1,
            actions={"create_jira_ticket": "require"},
        )
        _set_approval_config(client, config)
        register_tool(
            "create_jira_ticket",
            handler=lambda **kw: "JIRA-123",
            description="Create ticket",
            parameters={"type": "object", "properties": {"title": {"type": "string"}}},
        )

        mock_llm.return_value = _tool_call_response()
        resp = await client.post("/threads", json={"content": "Create ticket"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.3)

        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.AWAITING_APPROVAL

        await asyncio.sleep(1.5)
        assert thread.state == ThreadState.ACTIVE

    async def test_thread_metadata_preserved_across_events(self, client, mock_llm):
        resp = await client.post("/threads", json={"content": "Hello"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        thread.metadata["slack_channel"] = "C123"

        await client.post(
            f"/threads/{thread_id}/message", json={"content": "Follow up"}
        )
        await asyncio.sleep(0.1)

        assert thread.metadata["slack_channel"] == "C123"


class TestApprovalMissing:
    async def test_approval_timeout_auto_rejects(self, client, mock_llm, register_tool):
        config = ApprovalConfig(
            default="none",
            timeout_seconds=1,
            actions={"create_jira_ticket": "require"},
        )
        _set_approval_config(client, config)
        register_tool(
            "create_jira_ticket",
            handler=lambda **kw: "JIRA-123",
            description="Create ticket",
            parameters={"type": "object", "properties": {"title": {"type": "string"}}},
        )

        from tests.integration.test_adapter_webhook import FakeAdapter

        adapter = FakeAdapter(respond_to={EventType.MESSAGE})
        manager = _get_manager(client)
        manager.adapter = adapter

        mock_llm.return_value = _tool_call_response()
        resp = await client.post("/threads", json={"content": "Create a ticket"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.3)

        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.AWAITING_APPROVAL

        await asyncio.sleep(1.5)

        assert thread.state == ThreadState.ACTIVE
        assert thread.pending_approval is None
        assert any("timed out" in msg.lower() for _, msg in adapter.sent)

    async def test_notify_action_executes_and_notifies(
        self, client, mock_llm, register_tool
    ):
        config = ApprovalConfig(
            default="none",
            timeout_seconds=180,
            actions={"notify_tool": "notify"},
        )
        _set_approval_config(client, config)
        register_tool(
            "notify_tool",
            handler=lambda **kw: "done",
            description="A tool",
            parameters={"type": "object", "properties": {}},
        )

        from tests.integration.test_adapter_webhook import FakeAdapter

        adapter = FakeAdapter(respond_to={EventType.MESSAGE})
        manager = _get_manager(client)
        manager.adapter = adapter

        mock_llm.side_effect = [
            make_tool_response(
                [
                    FakeToolCall(
                        id="tc1",
                        function=FakeFunction(name="notify_tool", arguments="{}"),
                    )
                ],
                content="Using tool",
            ),
            make_text_response("All done"),
        ]

        resp = await client.post("/threads", json={"content": "Do it"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.3)

        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.ACTIVE
        tool_msgs = [m for m in thread.history if m.get("role") == "tool"]
        assert len(tool_msgs) >= 1
        assert any("Executed: notify_tool" in msg for _, msg in adapter.sent)

    async def test_mixed_approval_levels_holds_entire_batch(
        self, client, mock_llm, register_tool
    ):
        config = ApprovalConfig(
            default="none",
            timeout_seconds=180,
            actions={"create_jira_ticket": "require", "safe_tool": "none"},
        )
        _set_approval_config(client, config)
        register_tool(
            "create_jira_ticket",
            handler=lambda **kw: "JIRA-123",
            description="Create ticket",
            parameters={"type": "object", "properties": {"title": {"type": "string"}}},
        )
        register_tool(
            "safe_tool",
            handler=lambda **kw: "safe result",
            description="Safe",
            parameters={"type": "object", "properties": {}},
        )

        mock_llm.return_value = make_tool_response(
            [
                FakeToolCall(
                    id="tc1",
                    function=FakeFunction(
                        name="create_jira_ticket", arguments='{"title":"bug"}'
                    ),
                ),
                FakeToolCall(
                    id="tc2", function=FakeFunction(name="safe_tool", arguments="{}")
                ),
            ],
            content="Using both tools",
        )

        resp = await client.post("/threads", json={"content": "Do both"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.3)

        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.AWAITING_APPROVAL
        assert len(thread.pending_approval) == 2
        tool_msgs = [m for m in thread.history if m.get("role") == "tool"]
        assert len(tool_msgs) == 0

    async def test_none_action_executes_immediately(
        self, client, mock_llm, register_tool
    ):
        config = ApprovalConfig(default="none", timeout_seconds=180, actions={})
        _set_approval_config(client, config)
        register_tool(
            "free_tool",
            handler=lambda **kw: "free result",
            description="Free",
            parameters={"type": "object", "properties": {}},
        )

        mock_llm.side_effect = [
            make_tool_response(
                [
                    FakeToolCall(
                        id="tc1",
                        function=FakeFunction(name="free_tool", arguments="{}"),
                    )
                ],
                content="Using free tool",
            ),
            make_text_response("Done"),
        ]

        resp = await client.post("/threads", json={"content": "Use the tool"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.3)

        manager = _get_manager(client)
        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.ACTIVE
        assert thread.pending_approval is None
        tool_msgs = [m for m in thread.history if m.get("role") == "tool"]
        assert len(tool_msgs) >= 1
        assert "free result" in tool_msgs[0]["content"]
