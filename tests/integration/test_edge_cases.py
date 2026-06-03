"""Edge case and negative scenario integration tests."""

from __future__ import annotations

import asyncio

import pytest

from src.thread import ThreadState
from tests.integration.conftest import (
    FakeFunction,
    FakeToolCall,
    make_text_response,
    make_tool_response,
)


@pytest.mark.asyncio
class TestApprovalEdgeCases:
    async def test_approve_thread_not_awaiting_approval(self, client, mock_llm):
        resp = await client.post("/threads", json={"content": "Hello"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        manager = client._transport.app.state.thread_manager
        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.ACTIVE

        # Approve when not awaiting — should not crash
        resp = await client.post(f"/threads/{thread_id}/approve")
        assert resp.status_code == 200
        await asyncio.sleep(0.2)

        assert thread.state == ThreadState.ACTIVE

    async def test_double_approve_does_not_crash(self, client, mock_llm, register_tool):
        from src.config import ApprovalConfig

        config = ApprovalConfig(
            default="none", timeout_seconds=180, actions={"my_tool": "require"}
        )
        manager = client._transport.app.state.thread_manager
        manager.approval_config = config
        register_tool(
            "my_tool",
            handler=lambda **kw: "result",
            description="test",
            parameters={"type": "object", "properties": {}},
        )

        mock_llm.return_value = make_tool_response(
            [
                FakeToolCall(
                    id="tc1", function=FakeFunction(name="my_tool", arguments="{}")
                )
            ],
            content="Using tool",
        )

        resp = await client.post("/threads", json={"content": "Do it"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.3)

        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.AWAITING_APPROVAL

        # After first approve, second approve goes through run_event as normal.
        # Set mock to return text so it doesn't re-enter AWAITING_APPROVAL.
        mock_llm.return_value = make_text_response("All done")

        # Double approve
        resp1 = await client.post(f"/threads/{thread_id}/approve")
        resp2 = await client.post(f"/threads/{thread_id}/approve")
        assert resp1.status_code == 200
        assert resp2.status_code == 200
        await asyncio.sleep(0.5)

        # Thread should be stable — no crash from double approve
        assert thread.state == ThreadState.ACTIVE

    async def test_delete_thread_while_awaiting_approval(
        self, client, mock_llm, register_tool
    ):
        from src.config import ApprovalConfig

        config = ApprovalConfig(
            default="none", timeout_seconds=180, actions={"my_tool": "require"}
        )
        manager = client._transport.app.state.thread_manager
        manager.approval_config = config
        register_tool(
            "my_tool",
            handler=lambda **kw: "result",
            description="test",
            parameters={"type": "object", "properties": {}},
        )

        mock_llm.return_value = make_tool_response(
            [
                FakeToolCall(
                    id="tc1", function=FakeFunction(name="my_tool", arguments="{}")
                )
            ],
            content="Using tool",
        )

        resp = await client.post("/threads", json={"content": "Do it"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.3)

        # Delete while awaiting
        resp = await client.delete(f"/threads/{thread_id}")
        assert resp.status_code == 204

        # Thread should be gone
        resp = await client.get(f"/threads/{thread_id}/history")
        assert resp.status_code == 404

    async def test_send_events_to_thread_mid_processing(self, client, mock_llm):
        call_count = 0

        async def slow_then_fast(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                await asyncio.sleep(0.5)
                return make_text_response("Done thinking")
            return make_text_response("Got your message")

        mock_llm.side_effect = slow_then_fast

        resp = await client.post("/threads", json={"content": "Think hard"})
        thread_id = resp.json()["thread_id"]

        await asyncio.sleep(0.1)  # let processing start

        # Send message while processing
        resp = await client.post(
            f"/threads/{thread_id}/message", json={"content": "Also this"}
        )
        assert resp.status_code == 200

        await asyncio.sleep(1.0)

        manager = client._transport.app.state.thread_manager
        thread = manager._threads[thread_id]
        user_msgs = [m for m in thread.history if m["role"] == "user"]
        assert len(user_msgs) == 2
        assistant_msgs = [m for m in thread.history if m["role"] == "assistant"]
        assert len(assistant_msgs) == 2

    async def test_webhook_empty_payload(self, client):
        resp = await client.post("/hooks/test-source", json={"payload": ""})
        assert resp.status_code == 201
        assert "thread_id" in resp.json()

    async def test_webhook_missing_payload_field(self, client):
        resp = await client.post("/hooks/test-source", json={})
        assert resp.status_code == 422  # Pydantic validation error

    async def test_message_to_deleted_thread(self, client, mock_llm):
        resp = await client.post("/threads", json={"content": "Temp"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        await client.delete(f"/threads/{thread_id}")

        resp = await client.post(
            f"/threads/{thread_id}/message", json={"content": "Hello?"}
        )
        assert resp.status_code == 404

    async def test_empty_message_content(self, client, mock_llm):
        resp = await client.post("/threads", json={"content": ""})
        assert resp.status_code == 201
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        manager = client._transport.app.state.thread_manager
        thread = manager._threads[thread_id]
        assert len(thread.history) >= 2  # still processes
