"""
Persistence tests — verifies SQLite store is populated during normal operations.

These tests use the real service stack with an in-memory SQLite database
(set via SQLITE_DB_PATH=:memory: in the client fixture).
"""

from __future__ import annotations

import asyncio
import time

from .conftest import make_text_response


def _get_store(client):
    """Extract the MessageStore from the ASGI app bound to the client."""
    return client._transport.app.state.store


def _get_manager(client):
    """Extract the ThreadManager from the ASGI app bound to the client."""
    return client._transport.app.state.thread_manager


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


async def _wait_for_store_count(client, thread_id, min_count, timeout=5.0):
    """Poll the SQLite store until it has at least *min_count* messages."""
    store = _get_store(client)
    start = time.time()
    while time.time() - start < timeout:
        history = await store.get_history(thread_id)
        if len(history) >= min_count:
            return history
        await asyncio.sleep(0.1)
    return await store.get_history(thread_id)


class TestPersistence:
    # ------------------------------------------------------------------ #
    # Thread creation
    # ------------------------------------------------------------------ #

    async def test_thread_persisted_on_create(self, client, mock_llm):
        resp = await client.post("/threads", json={"content": "hi"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        store = _get_store(client)
        thread = await store.get_thread(thread_id)

        assert thread is not None
        assert thread["channel_type"] == "http_api"
        assert thread["created_at"] is not None

    # ------------------------------------------------------------------ #
    # Message persistence
    # ------------------------------------------------------------------ #

    async def test_messages_persisted(self, client, mock_llm):
        resp = await client.post("/threads", json={"content": "hello"})
        thread_id = resp.json()["thread_id"]

        await _wait_for_thread(client, thread_id)

        store = _get_store(client)
        history = await store.get_history(thread_id)

        assert len(history) >= 2
        roles = [m["role"] for m in history]
        assert "user" in roles
        assert "assistant" in roles

    # ------------------------------------------------------------------ #
    # Channel type tagging
    # ------------------------------------------------------------------ #

    async def test_channel_type_http_api(self, client, mock_llm):
        resp = await client.post("/threads", json={"content": "hi"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        store = _get_store(client)
        thread = await store.get_thread(thread_id)

        assert thread is not None
        assert thread["channel_type"] == "http_api"

    async def test_channel_type_openai_compat(self, client, mock_llm):
        resp = await client.post(
            "http://test/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "hi"}]},
            headers={"x-thread-create": "true"},
        )
        assert resp.status_code == 200
        thread_id = resp.headers["x-thread-id"]

        store = _get_store(client)
        thread = await store.get_thread(thread_id)

        assert thread is not None
        assert thread["channel_type"] == "openai_compat"

    # ------------------------------------------------------------------ #
    # Message ordering
    # ------------------------------------------------------------------ #

    async def test_multiple_messages_in_order(self, client, mock_llm):
        mock_llm.side_effect = [
            make_text_response("Reply 1"),
            make_text_response("Reply 2"),
            make_text_response("Reply 3"),
        ]

        resp = await client.post("/threads", json={"content": "first"})
        thread_id = resp.json()["thread_id"]
        await _wait_for_store_count(client, thread_id, min_count=2)

        await client.post(
            f"/threads/{thread_id}/message",
            json={"content": "second"},
        )
        await _wait_for_store_count(client, thread_id, min_count=4)

        await client.post(
            f"/threads/{thread_id}/message",
            json={"content": "third"},
        )
        await _wait_for_store_count(client, thread_id, min_count=6)

        store = _get_store(client)
        history = await store.get_history(thread_id)

        # Expect alternating user/assistant messages
        assert len(history) >= 6
        for i, msg in enumerate(history):
            expected_role = "user" if i % 2 == 0 else "assistant"
            assert msg["role"] == expected_role, (
                f"Message {i} expected role '{expected_role}', got '{msg['role']}'"
            )

    # ------------------------------------------------------------------ #
    # Webhook persistence
    # ------------------------------------------------------------------ #

    async def test_webhook_creates_thread_in_store(self, client, mock_llm):
        resp = await client.post(
            "/hooks/github",
            json={"payload": "push event"},
        )
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        store = _get_store(client)
        thread = await store.get_thread(thread_id)

        assert thread is not None
        assert thread["channel_type"] == "http_api"

    # ------------------------------------------------------------------ #
    # Cron event persistence
    # ------------------------------------------------------------------ #

    async def test_cron_event_messages_persisted(self, client, mock_llm):
        mock_llm.side_effect = [
            make_text_response("Setup done"),
            make_text_response("Cron handled"),
        ]

        resp = await client.post("/threads", json={"content": "setup"})
        thread_id = resp.json()["thread_id"]
        await _wait_for_thread(client, thread_id)

        await client.post(
            f"/threads/{thread_id}/cron",
            json={"job_name": "backup", "status": "ok", "output": "completed"},
        )
        await asyncio.sleep(0.5)

        store = _get_store(client)
        history = await store.get_history(thread_id)

        # Should have at least: user(setup) + assistant(Setup done) + user/system(cron) + assistant(Cron handled)
        assert len(history) >= 3
        contents = [m["content"] for m in history if m["content"]]
        assert any("backup" in c or "completed" in c for c in contents), (
            f"Expected cron-related content in history, got: {contents}"
        )

    # ------------------------------------------------------------------ #
    # Delete removes from store (prevents lazy-load resurrection)
    # ------------------------------------------------------------------ #

    async def test_thread_deleted_from_store_after_delete(self, client, mock_llm):
        resp = await client.post("/threads", json={"content": "persist me"})
        thread_id = resp.json()["thread_id"]
        await _wait_for_thread(client, thread_id)

        # Delete via API
        resp = await client.delete(f"/threads/{thread_id}")
        assert resp.status_code == 204

        # Verify gone from active thread list
        resp = await client.get("/threads")
        thread_ids = [t["id"] for t in resp.json()["threads"]]
        assert thread_id not in thread_ids

        # Verify also gone from SQLite store
        store = _get_store(client)
        thread = await store.get_thread(thread_id)
        assert thread is None

        history = await store.get_history(thread_id)
        assert len(history) == 0


class TestMultiTurnCompletions:
    """Multi-turn conversation tests via the OpenAI-compatible endpoint."""

    async def test_second_message_uses_same_thread(self, client, mock_llm):
        """Send two messages with the same thread_id — verify the thread is reused."""
        mock_llm.side_effect = [
            make_text_response("First reply"),
            make_text_response("Second reply"),
        ]

        # First message — get thread_id
        resp1 = await client.post(
            "http://test/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "hello"}]},
            headers={"x-thread-create": "true"},
        )
        assert resp1.status_code == 200
        thread_id = resp1.headers["x-thread-id"]

        # Second message — reuse thread via header
        resp2 = await client.post(
            "http://test/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "follow up"}]},
            headers={"x-thread-id": thread_id},
        )
        assert resp2.status_code == 200
        assert resp2.headers["x-thread-id"] == thread_id

        # Verify history has both turns
        resp = await client.get(f"/threads/{thread_id}/history")
        history = resp.json()
        user_msgs = [m for m in history if m["role"] == "user"]
        assistant_msgs = [m for m in history if m["role"] == "assistant"]
        assert len(user_msgs) >= 2
        assert len(assistant_msgs) >= 2

    async def test_completions_thread_persisted_to_store(self, client, mock_llm):
        """Verify completions messages are persisted to SQLite."""
        mock_llm.side_effect = [
            make_text_response("Reply 1"),
            make_text_response("Reply 2"),
        ]

        resp1 = await client.post(
            "http://test/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "turn 1"}]},
            headers={"x-thread-create": "true"},
        )
        thread_id = resp1.headers["x-thread-id"]

        await client.post(
            "http://test/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "turn 2"}]},
            headers={"x-thread-id": thread_id},
        )

        store = _get_store(client)
        history = await store.get_history(thread_id)

        # Should have at least 4 messages: user1, assistant1, user2, assistant2
        assert len(history) >= 4
        roles = [m["role"] for m in history]
        assert roles.count("user") >= 2
        assert roles.count("assistant") >= 2

    async def test_invalid_thread_id_creates_new_thread(self, client, mock_llm):
        """If the X-Thread-ID doesn't exist, a new thread is created."""
        resp = await client.post(
            "http://test/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "hi"}]},
            headers={"x-thread-id": "nonexistent-thread-id"},
        )
        assert resp.status_code == 200
        # Should get a new thread_id, not the invalid one
        new_thread_id = resp.headers["x-thread-id"]
        assert new_thread_id != "nonexistent-thread-id"


class TestLazyLoading:
    """Tests for ThreadManager lazy loading from SQLite.

    These test that when a thread is not in memory but exists in SQLite,
    push_event() and get_history() will lazily load it on demand.  Tests
    clear the in-memory thread dict (simulating eviction) and verify that
    operations still work by loading from the store.
    """

    async def test_lazy_load_on_push_event(self, client, mock_llm):
        """push_event() lazy-loads a thread from SQLite when not in memory."""
        mock_llm.side_effect = [
            make_text_response("Hello!"),
            make_text_response("Loaded!"),
        ]

        # Create a thread and wait for the agent to respond
        resp = await client.post("/threads", json={"content": "remember me"})
        thread_id = resp.json()["thread_id"]
        await _wait_for_thread(client, thread_id)

        # Evict from memory
        manager = _get_manager(client)
        for t in manager._threads.values():
            if t._task:
                t._task.cancel()
        manager._threads.clear()
        assert thread_id not in manager._threads

        # push_event should lazy-load the thread from SQLite
        from src.events import MessageEvent

        event = MessageEvent("after eviction")
        await manager.push_event(event, thread_id=thread_id)
        await manager.wait_for_thread(thread_id)

        # Thread should now be back in memory with full history
        assert thread_id in manager._threads
        history = await manager.get_history(thread_id)
        assert len(history) >= 2
        roles = [m["role"] for m in history]
        assert "user" in roles
        assert "assistant" in roles

    async def test_new_message_to_evicted_thread(self, client, mock_llm):
        """A new message can be sent to a thread not in memory; push_event lazy-loads it."""
        mock_llm.side_effect = [
            make_text_response("Before eviction"),
            make_text_response("After eviction"),
        ]

        # Create thread and let it process
        resp = await client.post("/threads", json={"content": "initial"})
        thread_id = resp.json()["thread_id"]
        await _wait_for_thread(client, thread_id)

        # Evict from memory
        manager = _get_manager(client)
        for t in manager._threads.values():
            if t._task:
                t._task.cancel()
        manager._threads.clear()

        # Send a new message — triggers lazy load from SQLite
        from src.events import MessageEvent

        event = MessageEvent("after eviction")
        await manager.push_event(event, thread_id=thread_id)
        await manager.wait_for_thread(thread_id)

        # Verify the new message was processed alongside old history
        history = await manager.get_history(thread_id)
        contents = [m["content"] for m in history]
        assert "after eviction" in contents
        assert "After eviction" in contents

    async def test_multiple_threads_lazy_loaded(self, client, mock_llm):
        """Multiple evicted threads can each be lazy-loaded independently."""
        mock_llm.side_effect = [
            make_text_response("Reply A"),
            make_text_response("Reply B"),
            make_text_response("Reply C"),
        ]

        # Create 3 threads
        thread_ids = []
        for msg in ["thread-a", "thread-b", "thread-c"]:
            resp = await client.post("/threads", json={"content": msg})
            thread_ids.append(resp.json()["thread_id"])

        # Wait for all to process
        for tid in thread_ids:
            await _wait_for_thread(client, tid)

        # Evict all from memory
        manager = _get_manager(client)
        for t in manager._threads.values():
            if t._task:
                t._task.cancel()
        manager._threads.clear()

        # Lazy-load each by accessing history via the API
        for tid in thread_ids:
            resp = await client.get(f"/threads/{tid}/history")
            assert resp.status_code == 200
            history = resp.json()
            assert len(history) >= 2

    async def test_channel_type_preserved_after_lazy_load(self, client, mock_llm):
        """Channel type survives eviction and lazy load via push_event."""
        mock_llm.side_effect = [
            make_text_response("Compat reply"),
            make_text_response("Still compat"),
        ]

        # Create via completions endpoint (channel_type = openai_compat)
        resp = await client.post(
            "http://test/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "from completions"}]},
            headers={"x-thread-create": "true"},
        )
        thread_id = resp.headers["x-thread-id"]

        # Evict from memory
        manager = _get_manager(client)
        for t in manager._threads.values():
            if t._task:
                t._task.cancel()
        manager._threads.clear()

        # Lazy-load via push_event
        from src.events import MessageEvent

        event = MessageEvent("check channel type")
        await manager.push_event(event, thread_id=thread_id)
        await manager.wait_for_thread(thread_id)

        # Verify channel type survived the eviction + lazy load
        thread = manager._threads[thread_id]
        assert thread.channel_type == "openai_compat"

    async def test_lazy_loaded_history_content_matches(self, client, mock_llm):
        """The actual message content is correct after lazy loading from SQLite."""
        mock_llm.return_value = make_text_response("I remember everything")

        resp = await client.post(
            "/threads", json={"content": "very specific test message 12345"}
        )
        thread_id = resp.json()["thread_id"]
        await _wait_for_thread(client, thread_id)

        # Evict from memory
        manager = _get_manager(client)
        for t in manager._threads.values():
            if t._task:
                t._task.cancel()
        manager._threads.clear()

        # Lazy-load via the API history endpoint
        resp = await client.get(f"/threads/{thread_id}/history")
        assert resp.status_code == 200
        history = resp.json()
        contents = [m["content"] for m in history]
        assert any("very specific test message 12345" in c for c in contents)
        assert any("I remember everything" in c for c in contents)
