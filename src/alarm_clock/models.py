"""Domain models for alarms and their lifecycle states."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class AlarmStatus(str, Enum):
    """Lifecycle states of an alarm."""

    SCHEDULED = "scheduled"
    RINGING = "ringing"
    SNOOZED = "snoozed"
    DISMISSED = "dismissed"
    CANCELLED = "cancelled"

    @property
    def is_active(self) -> bool:
        """Return True if the alarm is awaiting a trigger."""
        return self in (AlarmStatus.SCHEDULED, AlarmStatus.SNOOZED)


@dataclass(slots=True)
class Alarm:
    """Represents a scheduled, ringing, or completed alarm."""

    id: int
    trigger_at: datetime
    label: str
    status: AlarmStatus
    created_at: datetime
    snooze_count: int = 0
