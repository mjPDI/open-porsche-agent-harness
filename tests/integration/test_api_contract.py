"""
API contract tests — exercises every endpoint and validates response shapes.

These tests ensure the API surface remains stable. If a response format
changes, these tests catch it before clients break.
"""

from __future__ import annotations

import asyncio
import time


async def _wait_for_thread(client, thread_id, timeout=5.0):
    """Poll until the thread has an assistant message."""
    resp = None
    start = time.time()
    while time.time() - start < timeout:
        resp = await client.get(f"/threads/{thread_id}/history")
        history = resp.json()
        if any(m.get("role") == "assistant" for m in history):
            return history
        await asyncio.sleep(0.1)
    assert resp is not None
    return resp.json()


class TestApiContract:
    # ------------------------------------------------------------------ #
    # Root
    # ------------------------------------------------------------------ #

    async def test_status(self, client):
        resp = await client.get("/status")
        assert resp.status_code == 200
        data = resp.json()
        assert "status" in data

    # ------------------------------------------------------------------ #
    # Thread CRUD
    # ------------------------------------------------------------------ #

    async def test_create_thread(self, client):
        resp = await client.post("/threads", json={"content": "hi"})
        assert resp.status_code == 201
        data = resp.json()
        assert "thread_id" in data
        assert isinstance(data["thread_id"], str)

    async def test_list_threads(self, client):
        resp = await client.post("/threads", json={"content": "hi"})
        thread_id = resp.json()["thread_id"]

        resp = await client.get("/threads")
        assert resp.status_code == 200
        data = resp.json()
        assert "threads" in data
        thread_ids = [t["id"] for t in data["threads"]]
        assert thread_id in thread_ids

    async def test_get_history(self, client, mock_llm):
        resp = await client.post("/threads", json={"content": "hi"})
        thread_id = resp.json()["thread_id"]

        history = await _wait_for_thread(client, thread_id)

        assert isinstance(history, list)
        assert len(history) >= 2
        for msg in history:
            assert "role" in msg
            assert "content" in msg
        roles = [m["role"] for m in history]
        assert "user" in roles
        assert "assistant" in roles

    async def test_send_message(self, client):
        resp = await client.post("/threads", json={"content": "hello"})
        thread_id = resp.json()["thread_id"]

        resp = await client.post(
            f"/threads/{thread_id}/message",
            json={"content": "follow up"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["thread_id"] == thread_id

    # ------------------------------------------------------------------ #
    # Event endpoints
    # ------------------------------------------------------------------ #

    async def test_send_cron_result(self, client):
        resp = await client.post("/threads", json={"content": "setup"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        resp = await client.post(
            f"/threads/{thread_id}/cron",
            json={"job_name": "test", "status": "ok", "output": "done"},
        )
        assert resp.status_code == 200

    async def test_send_error(self, client):
        resp = await client.post("/threads", json={"content": "setup"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        resp = await client.post(
            f"/threads/{thread_id}/error",
            json={"error": "boom", "context": "test"},
        )
        assert resp.status_code == 200

    async def test_send_alert(self, client):
        resp = await client.post("/threads", json={"content": "setup"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        resp = await client.post(
            f"/threads/{thread_id}/alert",
            json={"alert": "disk full", "severity": "warning"},
        )
        assert resp.status_code == 200

    # ------------------------------------------------------------------ #
    # Approval / rejection
    # ------------------------------------------------------------------ #

    async def test_approve_thread(self, client):
        resp = await client.post("/threads", json={"content": "setup"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        resp = await client.post(f"/threads/{thread_id}/approve")
        assert resp.status_code == 200

    async def test_reject_thread(self, client):
        resp = await client.post("/threads", json={"content": "setup"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        resp = await client.post(f"/threads/{thread_id}/reject")
        assert resp.status_code == 200

    # ------------------------------------------------------------------ #
    # Delete
    # ------------------------------------------------------------------ #

    async def test_delete_thread(self, client):
        resp = await client.post("/threads", json={"content": "temp"})
        thread_id = resp.json()["thread_id"]

        resp = await client.delete(f"/threads/{thread_id}")
        assert resp.status_code == 204

        resp = await client.get("/threads")
        thread_ids = [t["id"] for t in resp.json()["threads"]]
        assert thread_id not in thread_ids

    # ------------------------------------------------------------------ #
    # Webhooks
    # ------------------------------------------------------------------ #

    async def test_webhook_ingress(self, client):
        resp = await client.post(
            "/hooks/github",
            json={"payload": "push event"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert "thread_id" in data
        assert isinstance(data["thread_id"], str)

    # ------------------------------------------------------------------ #
    # OpenAI-compat endpoints
    # ------------------------------------------------------------------ #

    async def test_chat_completions(self, client, mock_llm):
        # /v1/* is at app root, not under /harness-api-v1
        resp = await client.post(
            "http://test/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "hi"}]},
        )
        assert resp.status_code == 200
        data = resp.json()

        # Top-level keys
        assert "id" in data
        assert data["object"] == "chat.completion"
        assert "created" in data
        assert "model" in data
        assert "choices" in data

        # Choices shape
        assert len(data["choices"]) >= 1
        choice = data["choices"][0]
        assert "message" in choice
        assert "role" in choice["message"]
        assert "content" in choice["message"]

        # Stateless mode — no thread created, no X-Thread-ID header
        assert "x-thread-id" not in resp.headers

    async def test_list_models(self, client):
        # /v1/* is at app root, not under /harness-api-v1
        resp = await client.get("http://test/v1/models")
        assert resp.status_code == 200
        data = resp.json()
        assert data["object"] == "list"
        assert "data" in data
        assert len(data["data"]) >= 1
        model = data["data"][0]
        assert "id" in model
        assert isinstance(model["id"], str)

    # ------------------------------------------------------------------ #
    # Error cases
    # ------------------------------------------------------------------ #

    async def test_404_nonexistent_thread(self, client):
        resp = await client.post(
            "/threads/nonexistent/message",
            json={"content": "hi"},
        )
        assert resp.status_code == 404

    async def test_422_invalid_body(self, client):
        resp = await client.post("/threads", json={})
        assert resp.status_code == 422
