from __future__ import annotations

from typing import Any

import structlog

from src.events import EventType

from .base import ChannelAdapter

logger = structlog.get_logger()


class SlackAdapter(ChannelAdapter):
    """Slack channel adapter stub. SDK integration will be added later."""

    def __init__(
        self,
        bot_token: str,
        app_token: str,
        respond_to: set[EventType],
    ) -> None:
        self.bot_token = bot_token
        self.app_token = app_token
        self.respond_to = respond_to
        self._thread_manager: Any = None
        # (slack_channel, slack_thread_ts) -> thread_id
        self._slack_to_thread: dict[tuple[str, str], str] = {}
        # thread_id -> (slack_channel, slack_thread_ts)
        self._thread_to_slack: dict[str, tuple[str, str]] = {}

    async def start(self, thread_manager: Any) -> None:
        """Open connection and register inbound handler."""
        self._thread_manager = thread_manager
        logger.info("slack_adapter.started")

    async def stop(self) -> None:
        """Close connection."""
        self._thread_manager = None
        logger.info("slack_adapter.stopped")

    async def send(self, thread_id: str, content: str) -> None:
        """Send a message to the external channel mapped to the given thread."""
        slack_dest = self._thread_to_slack.get(thread_id)
        if slack_dest:
            channel, thread_ts = slack_dest
            logger.info(
                "slack_adapter.send",
                channel=channel,
                thread_ts=thread_ts,
                content_length=len(content),
            )
        else:
            logger.warning(
                "slack_adapter.send.no_mapping",
                thread_id=thread_id,
            )
