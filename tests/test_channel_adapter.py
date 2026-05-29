from __future__ import annotations

import pytest

from src.communication_channels import ChannelAdapter, SlackAdapter
from src.events import EventType


@pytest.fixture
def adapter() -> SlackAdapter:
    return SlackAdapter(
        bot_token="xoxb-test",
        app_token="xapp-test",
        respond_to={EventType.MESSAGE},
    )


class TestSlackAdapter:
    def test_instantiation(self, adapter: SlackAdapter) -> None:
        assert adapter.bot_token == "xoxb-test"
        assert adapter.app_token == "xapp-test"
        assert adapter.respond_to == {EventType.MESSAGE}

    def test_is_subclass_of_channel_adapter(self) -> None:
        assert issubclass(SlackAdapter, ChannelAdapter)

    @pytest.mark.asyncio
    async def test_start_stores_thread_manager(self, adapter: SlackAdapter) -> None:
        sentinel = object()
        await adapter.start(sentinel)
        assert adapter._thread_manager is sentinel

    @pytest.mark.asyncio
    async def test_send_no_crash(self, adapter: SlackAdapter) -> None:
        await adapter.start(object())
        await adapter.send("thread-123", "hello world")

    @pytest.mark.asyncio
    async def test_stop_completes(self, adapter: SlackAdapter) -> None:
        await adapter.start(object())
        await adapter.stop()
        assert adapter._thread_manager is None
