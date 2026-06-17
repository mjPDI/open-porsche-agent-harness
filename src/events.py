"""Event types and convenience constructors for the agent event system."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum, auto
from typing import Any


class EventType(StrEnum):
    """Determines which system prompt is loaded and which adapter respond_to filter matches."""

    MESSAGE = auto()  # User-initiated chat message from any channel
    CRON_RESULT = auto()  # Output of a completed scheduled job
    ERROR = auto()  # Internal error surfaced to the agent for self-healing
    SYSTEM_ALERT = auto()  # Infrastructure or monitoring alert (e.g. health-check)
    APPROVAL = auto()  # Human approval/rejection of a pending tool action


@dataclass
class Event:
    """Universal event envelope. All events flow through ThreadManager.push_event regardless of type."""

    type: EventType
    data: dict[str, Any]
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


# Convenience constructors


def MessageEvent(content: str, context_ids: list[str] | None = None) -> Event:
    """Wrap a plain user message as an Event."""
    data: dict[str, Any] = {"content": content}
    if context_ids:
        data["context_ids"] = context_ids
    return Event(type=EventType.MESSAGE, data=data)


def CronResultEvent(job_name: str, status: str, output: str) -> Event:
    """Wrap a completed cron job result as an Event."""
    return Event(
        type=EventType.CRON_RESULT,
        data={"job_name": job_name, "status": status, "output": output},
    )


def ErrorEvent(error: str, context: str | None = None) -> Event:
    """Wrap an internal error as an Event for agent-visible diagnostics."""
    return Event(
        type=EventType.ERROR,
        data={"error": error, "context": context},
    )


def SystemAlertEvent(alert: str, severity: str = "info") -> Event:
    """Wrap an infrastructure alert as an Event."""
    return Event(
        type=EventType.SYSTEM_ALERT,
        data={"alert": alert, "severity": severity},
    )


def ApprovalEvent(approved: bool) -> Event:
    """Create an approval/rejection event."""
    return Event(
        type=EventType.APPROVAL,
        data={"approved": approved},
    )


class ChannelType(StrEnum):
    """Identifies which communication adapter owns a thread. Used for channel-locking in persistence."""

    SLACK = auto()
    OPENAI_COMPAT = auto()
    HTTP_API = auto()
