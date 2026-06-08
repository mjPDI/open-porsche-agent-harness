"""Slack integration via Socket Mode (inbound) and WebClient (outbound)."""

from __future__ import annotations

import asyncio
from typing import Any

import structlog
from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler
from slack_bolt.async_app import AsyncApp
from slack_sdk.web.async_client import AsyncWebClient

from src.events import ChannelType, EventType, MessageEvent

from .base import ChannelAdapter

logger = structlog.get_logger()


class SlackAdapter(ChannelAdapter):
    """Slack channel adapter using Socket Mode for inbound and WebClient for outbound."""

    def __init__(
        self,
        bot_token: str,
        app_token: str,
        respond_to: set[EventType] | None = None,
    ) -> None:
        """Initialize the Slack adapter.

        Maintains a bidirectional mapping between Slack coordinates (channel, thread_ts)
        and internal thread IDs. These maps are rebuilt from SQLite on restart in start().
        """
        self.channel_type = ChannelType.SLACK
        self.bot_token = bot_token
        self.app_token = app_token
        self.respond_to = respond_to or {EventType.MESSAGE}
        self._thread_manager: Any = None
        self._web_client: AsyncWebClient | None = None
        self._socket_handler: AsyncSocketModeHandler | None = None
        self._bot_user_id: str | None = None

        # Bidirectional thread mapping
        # (slack_channel, slack_thread_ts) -> internal thread_id
        self._slack_to_thread: dict[tuple[str, str], str] = {}
        # internal thread_id -> (slack_channel, slack_thread_ts)
        self._thread_to_slack: dict[str, tuple[str, str]] = {}

    async def start(self, thread_manager: Any) -> None:
        """Connect to Slack via Socket Mode and start listening for messages.

        Startup sequence: auth_test → bolt app → socket mode → mapping recovery from store.
        """
        self._thread_manager = thread_manager
        self._web_client = AsyncWebClient(token=self.bot_token)

        # Get our own bot user ID so we can ignore our own messages
        auth = await self._web_client.auth_test()
        self._bot_user_id = auth["user_id"]

        # Build the Bolt app with message handler
        bolt_app = AsyncApp(token=self.bot_token)

        @bolt_app.event("message")
        async def handle_message(event: dict, say: Any) -> None:
            await self._on_message(event)

        @bolt_app.event("app_mention")
        async def handle_mention(event: dict, say: Any) -> None:
            await self._on_message(event)

        # Start Socket Mode in the background
        self._socket_handler = AsyncSocketModeHandler(bolt_app, self.app_token)
        asyncio.create_task(self._socket_handler.start_async())

        # Rebuild Slack thread mappings from store
        if (
            self._thread_manager
            and hasattr(self._thread_manager, "store")
            and self._thread_manager.store
        ):
            slack_threads = await self._thread_manager.store.list_threads(
                channel_type=ChannelType.SLACK
            )
            for row in slack_threads:
                if row.get("channel_ref"):
                    channel, thread_ts = row["channel_ref"].split(":", 1)
                    slack_key = (channel, thread_ts)
                    self._slack_to_thread[slack_key] = row["id"]
                    self._thread_to_slack[row["id"]] = slack_key
            logger.info(
                "slack_adapter.mappings_restored",
                count=len(self._slack_to_thread),
            )

        logger.info(
            "slack_adapter.started",
            bot_user_id=self._bot_user_id,
        )

    async def stop(self) -> None:
        """Disconnect from Slack."""
        if self._socket_handler:
            await self._socket_handler.close_async()
        self._thread_manager = None
        self._web_client = None
        logger.info("slack_adapter.stopped")

    async def send(self, thread_id: str, content: str) -> None:
        """Post a message to the Slack thread mapped to the given internal thread.

        Unmapped thread_ids are silently logged and skipped — the thread may have
        been created via the HTTP API, not Slack.
        """
        if not self._web_client:
            logger.warning("slack_adapter.send.not_connected")
            return

        slack_dest = self._thread_to_slack.get(thread_id)
        if not slack_dest:
            logger.warning("slack_adapter.send.no_mapping", thread_id=thread_id)
            return

        channel, thread_ts = slack_dest
        await self._web_client.chat_postMessage(
            channel=channel,
            text=content,
            thread_ts=thread_ts,
        )
        logger.info(
            "slack_adapter.sent",
            channel=channel,
            thread_ts=thread_ts,
            content_length=len(content),
        )

    async def _on_message(self, event: dict) -> None:
        """Handle an inbound Slack message event.

        Flow: ignore self → strip mention → look up or create thread → push event.
        KeyError from push_event means the thread was deleted from the store;
        the stale mapping is cleaned up and a fresh thread is created.
        """
        # Ignore our own messages
        if event.get("bot_id") or event.get("user") == self._bot_user_id:
            return

        # Strip bot mention from text
        text = event.get("text", "")
        if self._bot_user_id:
            text = text.replace(f"<@{self._bot_user_id}>", "").strip()

        if not text:
            return

        channel = event.get("channel", "")
        thread_ts = event.get("thread_ts") or event.get("ts", "")
        slack_key = (channel, thread_ts)

        # Look up or create the internal thread
        thread_id = self._slack_to_thread.get(slack_key)

        if thread_id:
            # Existing conversation — push message to existing thread
            internal_event = MessageEvent(text)
            try:
                await self._thread_manager.push_event(
                    internal_event,
                    thread_id=thread_id,
                    channel_type=ChannelType.SLACK,
                )
            except KeyError:
                # Thread was deleted, clean up mapping and create new
                del self._slack_to_thread[slack_key]
                del self._thread_to_slack[thread_id]
                thread_id = None

        if not thread_id:
            # New conversation — create thread and register mapping
            internal_event = MessageEvent(text)
            channel_ref = f"{channel}:{thread_ts}"
            thread_id = await self._thread_manager.push_event(
                internal_event,
                channel_type=ChannelType.SLACK,
                channel_ref=channel_ref,
            )

            # Store bidirectional mapping
            self._slack_to_thread[slack_key] = thread_id
            self._thread_to_slack[thread_id] = slack_key

            # Also store in thread metadata for persistence later
            thread = self._thread_manager._threads.get(thread_id)
            if thread:
                thread.metadata["slack_channel"] = channel
                thread.metadata["slack_thread_ts"] = thread_ts

        logger.info(
            "slack_adapter.message_received",
            channel=channel,
            thread_ts=thread_ts,
            thread_id=thread_id,
            text_length=len(text),
        )
