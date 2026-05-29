from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum, auto
from typing import Any


class EventType(StrEnum):
    MESSAGE = auto()
    CRON_RESULT = auto()
    ERROR = auto()
    SYSTEM_ALERT = auto()
    APPROVAL = auto()


@dataclass
class Event:
    type: EventType
    data: dict[str, Any]
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


# Convenience constructors


def MessageEvent(content: str) -> Event:
    return Event(type=EventType.MESSAGE, data={"content": content})


def CronResultEvent(job_name: str, status: str, output: str) -> Event:
    return Event(
        type=EventType.CRON_RESULT,
        data={"job_name": job_name, "status": status, "output": output},
    )


def ErrorEvent(error: str, context: str | None = None) -> Event:
    return Event(
        type=EventType.ERROR,
        data={"error": error, "context": context},
    )


def SystemAlertEvent(alert: str, severity: str = "info") -> Event:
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
