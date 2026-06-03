from __future__ import annotations

from unittest.mock import AsyncMock, patch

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
    @patch("src.communication_channels.slack_adapter.AsyncSocketModeHandler")
    @patch("src.communication_channels.slack_adapter.AsyncWebClient")
    async def test_start_stores_thread_manager(
        self, mock_web_client_cls, mock_socket_cls, adapter: SlackAdapter
    ) -> None:
        mock_client = AsyncMock()
        mock_client.auth_test.return_value = {"user_id": "U_BOT"}
        mock_web_client_cls.return_value = mock_client

        mock_handler = AsyncMock()
        mock_socket_cls.return_value = mock_handler

        sentinel = object()
        await adapter.start(sentinel)
        assert adapter._thread_manager is sentinel
        assert adapter._bot_user_id == "U_BOT"

    @pytest.mark.asyncio
    @patch("src.communication_channels.slack_adapter.AsyncSocketModeHandler")
    @patch("src.communication_channels.slack_adapter.AsyncWebClient")
    async def test_send_no_crash(
        self, mock_web_client_cls, mock_socket_cls, adapter: SlackAdapter
    ) -> None:
        mock_client = AsyncMock()
        mock_client.auth_test.return_value = {"user_id": "U_BOT"}
        mock_web_client_cls.return_value = mock_client
        mock_socket_cls.return_value = AsyncMock()

        await adapter.start(object())
        # No mapping exists — should log warning but not crash
        await adapter.send("thread-123", "hello world")

    @pytest.mark.asyncio
    @patch("src.communication_channels.slack_adapter.AsyncSocketModeHandler")
    @patch("src.communication_channels.slack_adapter.AsyncWebClient")
    async def test_send_with_mapping(
        self, mock_web_client_cls, mock_socket_cls, adapter: SlackAdapter
    ) -> None:
        mock_client = AsyncMock()
        mock_client.auth_test.return_value = {"user_id": "U_BOT"}
        mock_web_client_cls.return_value = mock_client
        mock_socket_cls.return_value = AsyncMock()

        await adapter.start(object())

        # Register a mapping
        adapter._thread_to_slack["thread-123"] = ("C_CHAN", "1234.5678")

        await adapter.send("thread-123", "hello world")

        mock_client.chat_postMessage.assert_called_once_with(
            channel="C_CHAN",
            text="hello world",
            thread_ts="1234.5678",
        )

    @pytest.mark.asyncio
    @patch("src.communication_channels.slack_adapter.AsyncSocketModeHandler")
    @patch("src.communication_channels.slack_adapter.AsyncWebClient")
    async def test_stop_completes(
        self, mock_web_client_cls, mock_socket_cls, adapter: SlackAdapter
    ) -> None:
        mock_client = AsyncMock()
        mock_client.auth_test.return_value = {"user_id": "U_BOT"}
        mock_web_client_cls.return_value = mock_client

        mock_handler = AsyncMock()
        mock_socket_cls.return_value = mock_handler

        await adapter.start(object())
        await adapter.stop()
        assert adapter._thread_manager is None
        mock_handler.close_async.assert_called_once()

    @pytest.mark.asyncio
    @patch("src.communication_channels.slack_adapter.AsyncSocketModeHandler")
    @patch("src.communication_channels.slack_adapter.AsyncWebClient")
    async def test_ignores_own_messages(
        self, mock_web_client_cls, mock_socket_cls, adapter: SlackAdapter
    ) -> None:
        mock_client = AsyncMock()
        mock_client.auth_test.return_value = {"user_id": "U_BOT"}
        mock_web_client_cls.return_value = mock_client
        mock_socket_cls.return_value = AsyncMock()

        mock_manager = AsyncMock()
        await adapter.start(mock_manager)

        # Message from the bot itself — should be ignored
        await adapter._on_message(
            {"user": "U_BOT", "text": "I said this", "channel": "C1", "ts": "1"}
        )
        mock_manager.push_event.assert_not_called()

        # Message with bot_id — should be ignored
        await adapter._on_message(
            {"bot_id": "B123", "text": "Bot msg", "channel": "C1", "ts": "2"}
        )
        mock_manager.push_event.assert_not_called()

    @pytest.mark.asyncio
    @patch("src.communication_channels.slack_adapter.AsyncSocketModeHandler")
    @patch("src.communication_channels.slack_adapter.AsyncWebClient")
    async def test_inbound_creates_thread_and_maps(
        self, mock_web_client_cls, mock_socket_cls, adapter: SlackAdapter
    ) -> None:
        mock_client = AsyncMock()
        mock_client.auth_test.return_value = {"user_id": "U_BOT"}
        mock_web_client_cls.return_value = mock_client
        mock_socket_cls.return_value = AsyncMock()

        mock_manager = AsyncMock()
        mock_manager.push_event.return_value = "new-thread-id"
        mock_manager._threads = {"new-thread-id": AsyncMock(metadata={})}

        await adapter.start(mock_manager)

        await adapter._on_message(
            {
                "user": "U_HUMAN",
                "text": "Hello agent",
                "channel": "C_CHAN",
                "ts": "111.222",
            }
        )

        mock_manager.push_event.assert_called_once()
        assert adapter._slack_to_thread[("C_CHAN", "111.222")] == "new-thread-id"
        assert adapter._thread_to_slack["new-thread-id"] == ("C_CHAN", "111.222")

    @pytest.mark.asyncio
    @patch("src.communication_channels.slack_adapter.AsyncSocketModeHandler")
    @patch("src.communication_channels.slack_adapter.AsyncWebClient")
    async def test_inbound_reuses_existing_thread(
        self, mock_web_client_cls, mock_socket_cls, adapter: SlackAdapter
    ) -> None:
        mock_client = AsyncMock()
        mock_client.auth_test.return_value = {"user_id": "U_BOT"}
        mock_web_client_cls.return_value = mock_client
        mock_socket_cls.return_value = AsyncMock()

        mock_manager = AsyncMock()
        await adapter.start(mock_manager)

        # Pre-register a mapping
        adapter._slack_to_thread[("C_CHAN", "111.222")] = "existing-thread"
        adapter._thread_to_slack["existing-thread"] = ("C_CHAN", "111.222")

        await adapter._on_message(
            {
                "user": "U_HUMAN",
                "text": "Follow up",
                "channel": "C_CHAN",
                "thread_ts": "111.222",
                "ts": "111.333",
            }
        )

        # Should push to existing thread, not create new
        mock_manager.push_event.assert_called_once()
        call_kwargs = mock_manager.push_event.call_args
        assert call_kwargs.kwargs["thread_id"] == "existing-thread"

    @pytest.mark.asyncio
    @patch("src.communication_channels.slack_adapter.AsyncSocketModeHandler")
    @patch("src.communication_channels.slack_adapter.AsyncWebClient")
    async def test_strips_bot_mention(
        self, mock_web_client_cls, mock_socket_cls, adapter: SlackAdapter
    ) -> None:
        mock_client = AsyncMock()
        mock_client.auth_test.return_value = {"user_id": "U_BOT"}
        mock_web_client_cls.return_value = mock_client
        mock_socket_cls.return_value = AsyncMock()

        mock_manager = AsyncMock()
        mock_manager.push_event.return_value = "t1"
        mock_manager._threads = {"t1": AsyncMock(metadata={})}

        await adapter.start(mock_manager)

        await adapter._on_message(
            {
                "user": "U_HUMAN",
                "text": "<@U_BOT> summarize the meeting",
                "channel": "C1",
                "ts": "1",
            }
        )

        event = mock_manager.push_event.call_args[0][0]
        assert event.data["content"] == "summarize the meeting"
