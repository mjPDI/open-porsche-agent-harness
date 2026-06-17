"""Restart survival integration tests — proves threads survive a full server restart.

These tests use a FILE-BACKED SQLite database and boot TWO separate app
lifecycles against it:

  1. Boot app → create threads → shut down (lifespan teardown)
  2. Boot a FRESH app against the same DB file → access threads via API

Threads are NOT pre-loaded at startup.  Instead, the ThreadManager lazily
loads them from SQLite when accessed through push_event() or get_history().
The API endpoints trigger this lazy loading transparently.
"""

from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from httpx import ASGITransport

from .conftest import make_text_response


async def _wait_for_assistant(client, thread_id, timeout=5.0):
    """Poll until the thread has an assistant response."""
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


@pytest.fixture
async def db_path(tmp_path):
    """Provide a file-backed SQLite path that persists across app restarts."""
    return str(tmp_path / "restart_test.db")


@pytest.fixture
def llm_mock():
    """Standalone LLM mock — not tied to a specific app lifecycle."""
    with patch("src.agent_runloop.litellm.acompletion", new_callable=AsyncMock) as mock:
        mock.return_value = make_text_response("Hello from the agent!")
        yield mock


class TestFullRestart:
    """True restart tests with file-backed SQLite and separate app lifecycles."""

    async def test_thread_survives_full_restart(
        self, db_path, llm_mock, monkeypatch, tmp_path
    ):
        """Create a thread in lifecycle 1, shut down, boot lifecycle 2, access via API."""
        from src.main import app

        monkeypatch.setenv("SKIP_COPILOT_API", "1")
        monkeypatch.setenv("SQLITE_DB_PATH", db_path)
        monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))
        monkeypatch.setenv("LOG_CONSOLE", "false")

        # --- Lifecycle 1: create a thread ---
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test/harness-api-v1"
        ) as client:
            async with app.router.lifespan_context(app):
                resp = await client.post("/threads", json={"content": "survive this"})
                assert resp.status_code == 201
                thread_id = resp.json()["thread_id"]
                await _wait_for_assistant(client, thread_id)

                # Confirm it's live
                history = (await client.get(f"/threads/{thread_id}/history")).json()
                assert len(history) >= 2
        # Lifespan teardown: store.close(), tasks cancelled

        # --- Lifecycle 2: fresh boot against same DB ---
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test/harness-api-v1"
        ) as client:
            async with app.router.lifespan_context(app):
                # Access thread via API — triggers lazy load from SQLite
                resp = await client.get(f"/threads/{thread_id}/history")
                assert resp.status_code == 200
                history = resp.json()
                assert len(history) >= 2
                contents = [m["content"] for m in history]
                assert any("survive this" in c for c in contents)

    async def test_restored_thread_accepts_new_messages(
        self, db_path, llm_mock, monkeypatch, tmp_path
    ):
        """After restart, a thread from lifecycle 1 can process new events via lazy loading."""
        llm_mock.side_effect = [
            make_text_response("Before restart"),
            make_text_response("After restart"),
        ]

        from src.main import app

        monkeypatch.setenv("SKIP_COPILOT_API", "1")
        monkeypatch.setenv("SQLITE_DB_PATH", db_path)
        monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))
        monkeypatch.setenv("LOG_CONSOLE", "false")

        # --- Lifecycle 1 ---
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test/harness-api-v1"
        ) as client:
            async with app.router.lifespan_context(app):
                resp = await client.post(
                    "/threads", json={"content": "initial message"}
                )
                thread_id = resp.json()["thread_id"]
                await _wait_for_assistant(client, thread_id)

        # --- Lifecycle 2 ---
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test/harness-api-v1"
        ) as client:
            async with app.router.lifespan_context(app):
                # Count messages before sending the new one
                resp = await client.get(f"/threads/{thread_id}/history")
                pre_count = len(resp.json())

                # Send a new message to the restored thread
                resp = await client.post(
                    f"/threads/{thread_id}/message",
                    json={"content": "post-restart message"},
                )
                assert resp.status_code == 200

                # Wait until history grows (new user + assistant message)
                start = time.time()
                while time.time() - start < 5.0:
                    resp = await client.get(f"/threads/{thread_id}/history")
                    if len(resp.json()) >= pre_count + 2:
                        break
                    await asyncio.sleep(0.1)

                # Should have messages from both lifecycles
                history = resp.json()
                contents = [m["content"] for m in history]
                assert any("initial message" in c for c in contents)
                assert any("post-restart message" in c for c in contents)

    async def test_multiple_threads_survive_restart(
        self, db_path, llm_mock, monkeypatch, tmp_path
    ):
        """Multiple threads all survive the restart and are accessible via lazy loading."""
        llm_mock.side_effect = [
            make_text_response("Reply A"),
            make_text_response("Reply B"),
            make_text_response("Reply C"),
        ]

        from src.main import app

        monkeypatch.setenv("SKIP_COPILOT_API", "1")
        monkeypatch.setenv("SQLITE_DB_PATH", db_path)
        monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))
        monkeypatch.setenv("LOG_CONSOLE", "false")

        transport = ASGITransport(app=app)
        thread_ids = []

        # --- Lifecycle 1: create 3 threads ---
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test/harness-api-v1"
        ) as client:
            async with app.router.lifespan_context(app):
                for msg in ["alpha", "beta", "gamma"]:
                    resp = await client.post("/threads", json={"content": msg})
                    thread_ids.append(resp.json()["thread_id"])
                for tid in thread_ids:
                    await _wait_for_assistant(client, tid)

        # --- Lifecycle 2: all three should be accessible via lazy loading ---
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test/harness-api-v1"
        ) as client:
            async with app.router.lifespan_context(app):
                for tid in thread_ids:
                    resp = await client.get(f"/threads/{tid}/history")
                    assert resp.status_code == 200
                    history = resp.json()
                    assert len(history) >= 2

    async def test_channel_type_survives_restart(
        self, db_path, llm_mock, monkeypatch, tmp_path
    ):
        """Channel type tagging persists across restarts."""
        from src.main import app

        monkeypatch.setenv("SKIP_COPILOT_API", "1")
        monkeypatch.setenv("SQLITE_DB_PATH", db_path)
        monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))
        monkeypatch.setenv("LOG_CONSOLE", "false")

        transport = ASGITransport(app=app)

        # --- Lifecycle 1: create threads via different channels ---
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test/harness-api-v1"
        ) as client:
            async with app.router.lifespan_context(app):
                # HTTP API thread
                resp = await client.post("/threads", json={"content": "http thread"})
                http_thread_id = resp.json()["thread_id"]

                # OpenAI compat thread
                resp = await client.post(
                    "http://test/v1/chat/completions",
                    json={"messages": [{"role": "user", "content": "compat thread"}]},
                    headers={"x-thread-create": "true"},
                )
                compat_thread_id = resp.headers["x-thread-id"]

        # --- Lifecycle 2: verify channel types ---
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test/harness-api-v1"
        ) as client:
            async with app.router.lifespan_context(app):
                store = app.state.store
                http_thread = await store.get_thread(http_thread_id)
                compat_thread = await store.get_thread(compat_thread_id)

                assert http_thread["channel_type"] == "http_api"
                assert compat_thread["channel_type"] == "openai_compat"

    async def test_completions_continues_after_restart(
        self, db_path, llm_mock, monkeypatch, tmp_path
    ):
        """A /v1/chat/completions conversation continues across restarts via X-Thread-ID."""
        llm_mock.side_effect = [
            make_text_response("First turn reply"),
            make_text_response("Second turn reply"),
        ]

        from src.main import app

        monkeypatch.setenv("SKIP_COPILOT_API", "1")
        monkeypatch.setenv("SQLITE_DB_PATH", db_path)
        monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))
        monkeypatch.setenv("LOG_CONSOLE", "false")

        transport = ASGITransport(app=app)

        # --- Lifecycle 1: first turn ---
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test/harness-api-v1"
        ) as client:
            async with app.router.lifespan_context(app):
                resp = await client.post(
                    "http://test/v1/chat/completions",
                    json={"messages": [{"role": "user", "content": "turn 1"}]},
                    headers={"x-thread-create": "true"},
                )
                thread_id = resp.headers["x-thread-id"]
                assert (
                    "First turn reply"
                    in resp.json()["choices"][0]["message"]["content"]
                )

        # --- Lifecycle 2: second turn using same thread_id ---
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test/harness-api-v1"
        ) as client:
            async with app.router.lifespan_context(app):
                resp = await client.post(
                    "http://test/v1/chat/completions",
                    json={"messages": [{"role": "user", "content": "turn 2"}]},
                    headers={"x-thread-id": thread_id},
                )
                assert resp.status_code == 200
                assert resp.headers["x-thread-id"] == thread_id

                # Verify history has both turns
                resp = await client.get(f"/threads/{thread_id}/history")
                history = resp.json()
                user_msgs = [m for m in history if m["role"] == "user"]
                assert len(user_msgs) >= 2
