"""
Integration tests for channel adapters and webhook ingress.
"""

import asyncio

from src.communication_channels.base import ChannelAdapter
from src.events import EventType


class FakeAdapter(ChannelAdapter):
    """Test adapter that records send() calls."""

    def __init__(self, respond_to: set[EventType] | None = None):
        self.respond_to = respond_to or {EventType.MESSAGE}
        self.sent: list[tuple[str, str]] = []
        self._started = False

    async def start(self, thread_manager) -> None:
        self._started = True

    async def stop(self) -> None:
        self._started = False

    async def send(self, thread_id: str, content: str) -> None:
        self.sent.append((thread_id, content))


class TestAdapterOutbound:
    async def test_adapter_receives_outbound_on_completed_message(self, client):
        adapter = FakeAdapter(respond_to={EventType.MESSAGE})
        manager = client._transport.app.state.thread_manager
        manager.adapter = adapter

        resp = await client.post("/threads", json={"content": "Hello!"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        assert len(adapter.sent) >= 1
        assert adapter.sent[0][0] == thread_id
        assert "Hello from the agent!" in adapter.sent[0][1]

    async def test_adapter_silent_on_completed_cron(self, client):
        adapter = FakeAdapter(respond_to={EventType.MESSAGE})
        manager = client._transport.app.state.thread_manager
        manager.adapter = adapter

        # Create thread first
        resp = await client.post("/threads", json={"content": "Setup"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        # Clear any sends from the setup message
        adapter.sent.clear()

        # Push a cron event — adapter should NOT send since CRON_RESULT not in respond_to
        await client.post(
            f"/threads/{thread_id}/cron",
            json={"job_name": "backup", "status": "success", "output": "done"},
        )
        await asyncio.sleep(0.1)

        assert len(adapter.sent) == 0

    async def test_no_adapter_still_works(self, client):
        # Default client has no adapter — just verify normal flow works
        resp = await client.post("/threads", json={"content": "No adapter here"})
        assert resp.status_code == 201
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        resp = await client.get(f"/threads/{thread_id}/history")
        assert resp.status_code == 200
        history = resp.json()
        assert len(history) >= 2
        assert history[1]["content"] == "Hello from the agent!"


class TestWebhookIngress:
    async def test_webhook_creates_thread_and_processes(self, client):
        resp = await client.post(
            "/hooks/transcriber",
            json={"payload": "some transcription data"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert "thread_id" in data
        assert len(data["thread_id"]) == 32

    async def test_webhook_unknown_source_accepted(self, client):
        resp = await client.post(
            "/hooks/unknown-thing",
            json={"payload": "mystery data"},
        )
        assert resp.status_code == 201

    async def test_webhook_response_includes_thread_id(self, client):
        resp = await client.post(
            "/hooks/some-source",
            json={"payload": "test"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert "thread_id" in data
        assert isinstance(data["thread_id"], str)
        assert len(data["thread_id"]) > 0
