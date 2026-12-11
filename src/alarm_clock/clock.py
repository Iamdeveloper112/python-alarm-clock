"""Clock abstraction to decouple time retrieval for deterministic testing."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol


class Clock(Protocol):
    """Protocol for obtaining the current timezone-aware local datetime."""

    def now(self) -> datetime:
        """Return the current local timezone-aware datetime."""
        ...


class SystemClock:
    """Default clock implementation backed by the OS local wall clock."""

    def now(self) -> datetime:
        """Return the current timezone-aware local datetime."""
        return datetime.now().astimezone()
