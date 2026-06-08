"""Abstract base class for communication channel adapters (Slack, future Discord, etc.)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

import structlog

from src.events import ChannelType, EventType

logger = structlog.get_logger()


class ChannelAdapter(ABC):
    """Abstract base for communication channel adapters.

    Lifecycle: constructed → start(thread_manager) → send()/receive → stop().
    respond_to controls which EventTypes trigger outbound messages via send().
    """

    #: The channel type this adapter owns. Only threads with a matching
    #: ``channel_type`` will have their responses dispatched to this adapter.
    channel_type: ChannelType

    respond_to: set[EventType]

    @abstractmethod
    async def start(self, thread_manager: Any) -> None:
        """Open connection and register inbound handler.

        The adapter receives the ThreadManager reference here so it can push inbound events.
        """

    @abstractmethod
    async def stop(self) -> None:
        """Close connection. Must be idempotent — safe to call even if never started."""

    @abstractmethod
    async def send(self, thread_id: str, content: str) -> None:
        """Send a message to the external channel mapped to the given thread.

        If thread_id has no mapping in the adapter (e.g. slack_to_thread), the message
        is silently dropped.
        """
