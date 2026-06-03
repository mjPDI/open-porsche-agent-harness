"""Queue contention and concurrent processing integration tests."""

from __future__ import annotations

import asyncio

import pytest

from tests.integration.conftest import (
    FakeFunction,
    FakeToolCall,
    make_text_response,
    make_tool_response,
)


@pytest.mark.asyncio
class TestQueueContention:
    async def test_events_queued_during_processing_are_handled(self, client, mock_llm):
        call_count = 0

        async def slow_then_fast(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                await asyncio.sleep(0.3)
            return make_text_response(f"Response {call_count}")

        mock_llm.side_effect = slow_then_fast

        resp = await client.post("/threads", json={"content": "First"})
        thread_id = resp.json()["thread_id"]

        # Queue more while first is processing
        await client.post(f"/threads/{thread_id}/message", json={"content": "Second"})
        await client.post(f"/threads/{thread_id}/message", json={"content": "Third"})

        # Wait for all to process
        await asyncio.sleep(1.0)

        manager = client._transport.app.state.thread_manager
        thread = manager._threads[thread_id]

        user_msgs = [m for m in thread.history if m["role"] == "user"]
        assistant_msgs = [m for m in thread.history if m["role"] == "assistant"]
        assert len(user_msgs) == 3
        assert len(assistant_msgs) == 3
        assert user_msgs[0]["content"] == "First"
        assert user_msgs[1]["content"] == "Second"
        assert user_msgs[2]["content"] == "Third"

    async def test_mixed_event_types_during_processing(self, client, mock_llm):
        call_count = 0

        async def slow_first(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                await asyncio.sleep(0.3)
            return make_text_response(f"Response {call_count}")

        mock_llm.side_effect = slow_first

        resp = await client.post("/threads", json={"content": "Start"})
        thread_id = resp.json()["thread_id"]

        await asyncio.sleep(0.05)  # let first event start processing

        await client.post(
            f"/threads/{thread_id}/cron",
            json={"job_name": "build", "status": "ok", "output": "done"},
        )
        await client.post(
            f"/threads/{thread_id}/error",
            json={"error": "disk full", "context": "storage"},
        )
        await client.post(f"/threads/{thread_id}/message", json={"content": "Status?"})

        await asyncio.sleep(1.5)

        manager = client._transport.app.state.thread_manager
        thread = manager._threads[thread_id]

        user_msgs = [m for m in thread.history if m["role"] == "user"]
        assistant_msgs = [m for m in thread.history if m["role"] == "assistant"]
        assert (
            len(user_msgs) == 4
        )  # message + cron + error + message (all become user messages in history)
        assert len(assistant_msgs) == 4

    async def test_concurrent_threads_are_independent(self, client, mock_llm):
        call_count = 0

        async def track_calls(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            await asyncio.sleep(0.1)
            # Include something from the messages to verify independence
            messages = kwargs.get("messages", args[0] if args else [])
            # Just return a generic response
            return make_text_response(f"Response for call {call_count}")

        mock_llm.side_effect = track_calls

        resp_a = await client.post("/threads", json={"content": "Thread A message"})
        resp_b = await client.post("/threads", json={"content": "Thread B message"})
        thread_a_id = resp_a.json()["thread_id"]
        thread_b_id = resp_b.json()["thread_id"]

        await asyncio.sleep(0.5)

        manager = client._transport.app.state.thread_manager
        thread_a = manager._threads[thread_a_id]
        thread_b = manager._threads[thread_b_id]

        assert len(thread_a.history) >= 2
        assert len(thread_b.history) >= 2
        assert thread_a.history[0]["content"] == "Thread A message"
        assert thread_b.history[0]["content"] == "Thread B message"
        # Histories should not bleed into each other
        a_contents = " ".join(m["content"] for m in thread_a.history)
        b_contents = " ".join(m["content"] for m in thread_b.history)
        assert "Thread B message" not in a_contents
        assert "Thread A message" not in b_contents

    async def test_events_during_approval_wait_queue_correctly(
        self, client, mock_llm, register_tool
    ):
        from src.config import ApprovalConfig
        from src.thread import ThreadState

        config = ApprovalConfig(
            default="none", timeout_seconds=180, actions={"my_tool": "require"}
        )
        manager = client._transport.app.state.thread_manager
        manager.approval_config = config

        register_tool(
            "my_tool",
            handler=lambda **kw: "tool result",
            description="test",
            parameters={"type": "object", "properties": {}},
        )

        mock_llm.side_effect = [
            make_tool_response(
                [
                    FakeToolCall(
                        id="tc1", function=FakeFunction(name="my_tool", arguments="{}")
                    )
                ],
                content="Using tool",
            ),
            make_text_response("Okay, I'll do something else instead"),
        ]

        resp = await client.post("/threads", json={"content": "Use the tool"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.3)

        thread = manager._threads[thread_id]
        assert thread.state == ThreadState.AWAITING_APPROVAL

        # Send non-"yes" message — rejects and starts new turn
        await client.post(
            f"/threads/{thread_id}/message", json={"content": "actually, never mind"}
        )
        await asyncio.sleep(0.3)

        assert thread.state == ThreadState.ACTIVE
        assert thread.pending_approval is None
        # Should have the rejection message processed as a new turn
        assistant_msgs = [m for m in thread.history if m.get("role") == "assistant"]
        assert any("something else" in m.get("content", "") for m in assistant_msgs)

    async def test_rapid_fire_messages_all_processed(self, client, mock_llm):
        responses = [make_text_response(f"Reply {i}") for i in range(10)]
        mock_llm.side_effect = responses

        resp = await client.post("/threads", json={"content": "msg-0"})
        thread_id = resp.json()["thread_id"]

        for i in range(1, 10):
            await client.post(
                f"/threads/{thread_id}/message", json={"content": f"msg-{i}"}
            )

        await asyncio.sleep(3.0)

        manager = client._transport.app.state.thread_manager
        thread = manager._threads[thread_id]

        user_msgs = [m for m in thread.history if m["role"] == "user"]
        assistant_msgs = [m for m in thread.history if m["role"] == "assistant"]
        assert len(user_msgs) == 10
        assert len(assistant_msgs) == 10
