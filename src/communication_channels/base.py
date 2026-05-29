from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

import structlog

from src.events import EventType

logger = structlog.get_logger()


class ChannelAdapter(ABC):
    """Abstract base for communication channel adapters."""

    respond_to: set[EventType]

    @abstractmethod
    async def start(self, thread_manager: Any) -> None:
        """Open connection and register inbound handler."""

    @abstractmethod
    async def stop(self) -> None:
        """Close connection."""

    @abstractmethod
    async def send(self, thread_id: str, content: str) -> None:
        """Send a message to the external channel mapped to the given thread."""
