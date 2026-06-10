"""
Integration tests for thread management routes.

These tests run against the real FastAPI app with litellm mocked.
The `client` fixture (from conftest.py) provides an async httpx client
connected to the app via ASGITransport, with copilot-api skipped.

The `mock_llm` fixture provides a mocked litellm.acompletion that returns
"Hello from the agent!" by default. Tests can override via mock_llm.return_value
or mock_llm.side_effect.
"""

import asyncio

from .conftest import FakeFunction, FakeToolCall, make_text_response, make_tool_response


class TestHealthCheck:
    async def test_root(self, client):
        resp = await client.get("/")
        assert resp.status_code == 200
        assert resp.json() == {"message": "Hello, World!"}


class TestCreateThread:
    async def test_create_thread_with_message(self, client):
        resp = await client.post("/threads", json={"content": "Hello!"})
        assert resp.status_code == 201
        data = resp.json()
        assert "thread_id" in data
        assert len(data["thread_id"]) == 32  # UUID hex

    async def test_create_multiple_threads(self, client):
        resp1 = await client.post("/threads", json={"content": "Thread 1"})
        resp2 = await client.post("/threads", json={"content": "Thread 2"})
        assert resp1.json()["thread_id"] != resp2.json()["thread_id"]


class TestSendMessage:
    async def test_send_to_existing_thread(self, client):
        # Create thread
        resp = await client.post("/threads", json={"content": "Hello"})
        thread_id = resp.json()["thread_id"]

        # Send follow-up
        resp = await client.post(
            f"/threads/{thread_id}/message",
            json={"content": "Follow up"},
        )
        assert resp.status_code == 200
        assert resp.json()["thread_id"] == thread_id

    async def test_send_to_nonexistent_thread(self, client):
        resp = await client.post(
            "/threads/nonexistent123/message",
            json={"content": "Hello"},
        )
        assert resp.status_code == 404


class TestHistory:
    async def test_get_history_after_message(self, client, mock_llm):
        # Create thread and wait for processing
        resp = await client.post("/threads", json={"content": "Hi there"})
        thread_id = resp.json()["thread_id"]

        # Give the drain loop a moment to process
        await asyncio.sleep(0.1)

        resp = await client.get(f"/threads/{thread_id}/history")
        assert resp.status_code == 200
        history = resp.json()
        assert len(history) >= 2  # user + assistant
        assert history[0]["role"] == "user"
        assert history[0]["content"] == "Hi there"
        assert history[1]["role"] == "assistant"
        assert history[1]["content"] == "Hello from the agent!"

    async def test_get_history_nonexistent_thread(self, client):
        resp = await client.get("/threads/nonexistent123/history")
        assert resp.status_code == 404

    async def test_history_preserves_order(self, client, mock_llm):
        mock_llm.side_effect = [
            make_text_response("Response 1"),
            make_text_response("Response 2"),
        ]

        resp = await client.post("/threads", json={"content": "First"})
        thread_id = resp.json()["thread_id"]

        await asyncio.sleep(0.1)

        await client.post(
            f"/threads/{thread_id}/message",
            json={"content": "Second"},
        )

        await asyncio.sleep(0.1)

        resp = await client.get(f"/threads/{thread_id}/history")
        history = resp.json()
        assert history[0]["content"] == "First"
        assert history[1]["content"] == "Response 1"
        assert history[2]["content"] == "Second"
        assert history[3]["content"] == "Response 2"


class TestEventTypes:
    async def test_cron_result(self, client):
        # Create a thread first
        resp = await client.post("/threads", json={"content": "Setup"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        resp = await client.post(
            f"/threads/{thread_id}/cron",
            json={"job_name": "backup", "status": "success", "output": "done"},
        )
        assert resp.status_code == 200

    async def test_error_event(self, client):
        resp = await client.post("/threads", json={"content": "Setup"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        resp = await client.post(
            f"/threads/{thread_id}/error",
            json={"error": "connection refused", "context": "db"},
        )
        assert resp.status_code == 200

    async def test_system_alert(self, client):
        resp = await client.post("/threads", json={"content": "Setup"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        resp = await client.post(
            f"/threads/{thread_id}/alert",
            json={"alert": "CPU at 95%", "severity": "warning"},
        )
        assert resp.status_code == 200

    async def test_event_to_nonexistent_thread(self, client):
        resp = await client.post(
            "/threads/fake123/cron",
            json={"job_name": "x", "status": "x", "output": "x"},
        )
        assert resp.status_code == 404


class TestListThreads:
    async def test_empty(self, client):
        resp = await client.get("/threads")
        assert resp.status_code == 200
        assert resp.json() == {"threads": []}

    async def test_lists_created_threads(self, client):
        resp1 = await client.post("/threads", json={"content": "A"})
        resp2 = await client.post("/threads", json={"content": "B"})
        id1 = resp1.json()["thread_id"]
        id2 = resp2.json()["thread_id"]

        resp = await client.get("/threads")
        thread_ids = [t["id"] for t in resp.json()["threads"]]
        assert id1 in thread_ids
        assert id2 in thread_ids


class TestDeleteThread:
    async def test_delete_existing(self, client):
        resp = await client.post("/threads", json={"content": "Temp"})
        thread_id = resp.json()["thread_id"]

        resp = await client.delete(f"/threads/{thread_id}")
        assert resp.status_code == 204

        # Verify it's gone
        resp = await client.get(f"/threads/{thread_id}/history")
        assert resp.status_code == 404

    async def test_delete_nonexistent(self, client):
        resp = await client.delete("/threads/nonexistent123")
        assert resp.status_code == 404


class TestErrorResilience:
    async def test_failed_llm_doesnt_kill_thread(self, client, mock_llm):
        """If the LLM errors on one event, the next event should still process."""
        mock_llm.side_effect = [
            Exception("LLM is down"),
            make_text_response("Back online"),
        ]

        resp = await client.post("/threads", json={"content": "This will fail"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        # Send another event — should still work
        await client.post(
            f"/threads/{thread_id}/message",
            json={"content": "Try again"},
        )
        await asyncio.sleep(0.1)

        resp = await client.get(f"/threads/{thread_id}/history")
        history = resp.json()
        # Should have at least the second user message + assistant response
        assistant_msgs = [m for m in history if m["role"] == "assistant"]
        assert any("Back online" in m["content"] for m in assistant_msgs)
