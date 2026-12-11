"""Input parsing and validation for alarm times, durations, and IDs."""

from __future__ import annotations

import re
from datetime import datetime, time, timedelta

from alarm_clock.exceptions import ValidationError

_DURATION_PATTERN = re.compile(
    r"^\s*\+?(?:(?P<hours>\d+)h)?(?:(?P<minutes>\d+)m)?(?:(?P<seconds>\d+)s)?\s*$",
    re.IGNORECASE,
)
_WALL_TIME_PATTERN = re.compile(
    r"^\s*(?P<hour>\d{1,2}):(?P<minute>\d{2})(?::(?P<second>\d{2}))?\s*$"
)
_DATE_TIME_PATTERN = re.compile(
    r"^\s*[0-9]{2}-[0-9]{2}-[0-9]{4} [0-9]{2}:[0-9]{2}(?::[0-9]{2})?\s*$"
)


def parse_duration(raw: str) -> timedelta:
    """Parse a positive duration such as '10s', '5m', '1h30m', or '+45s'."""
    text = raw.strip()
    if not text:
        raise ValidationError("Duration cannot be empty.")

    match = _DURATION_PATTERN.match(text)
    if not match or not any(match.group(k) for k in ("hours", "minutes", "seconds")):
        raise ValidationError(
            f"Invalid duration '{raw}'. Expected formats like '10s', '5m', '1h30m'."
        )

    hours = int(match.group("hours") or 0)
    minutes = int(match.group("minutes") or 0)
    seconds = int(match.group("seconds") or 0)
    delta = timedelta(hours=hours, minutes=minutes, seconds=seconds)

    if delta <= timedelta(0):
        raise ValidationError("Duration must be greater than zero.")
    return delta


def parse_alarm_time(raw: str, now: datetime) -> tuple[datetime, bool]:
    """Parse an alarm target from a duration, wall-clock time, or date and time.

    Returns a tuple of (trigger_at, rolled_to_tomorrow).
    """
    text = raw.strip()
    if not text:
        raise ValidationError("Alarm time cannot be empty.")

    if _DATE_TIME_PATTERN.match(text):
        time_format = "%d-%m-%Y %H:%M:%S" if text.count(":") == 2 else "%d-%m-%Y %H:%M"
        try:
            target = datetime.strptime(text, time_format).replace(tzinfo=now.tzinfo)
        except ValueError as exc:
            raise ValidationError(
                f"Invalid date and time '{raw}'. Use DD-MM-YYYY HH:MM or "
                "DD-MM-YYYY HH:MM:SS."
            ) from exc
        if target <= now:
            raise ValidationError("Date-specific alarm time must be in the future.")
        return target, False

    wall_match = _WALL_TIME_PATTERN.match(text)
    if wall_match:
        hour = int(wall_match.group("hour"))
        minute = int(wall_match.group("minute"))
        second = int(wall_match.group("second") or 0)
        try:
            target_time = time(hour=hour, minute=minute, second=second)
        except ValueError as exc:
            raise ValidationError(
                f"Invalid time '{raw}'. Use 24-hour HH:MM or HH:MM:SS."
            ) from exc

        candidate = datetime.combine(now.date(), target_time, tzinfo=now.tzinfo)
        rolled = False
        if candidate <= now:
            candidate += timedelta(days=1)
            rolled = True
        return candidate, rolled

    if _DURATION_PATTERN.match(text):
        return now + parse_duration(text), False

    raise ValidationError(
        f"Invalid alarm time '{raw}'. Use duration (e.g. '10s', '5m', '1h30m') "
        "or 24-hour time (e.g. '07:30', '21:15:30') or date and time "
        "(e.g. '11-12-2026 15:00')."
    )


def parse_alarm_id(raw: str) -> int:
    """Parse and validate a positive integer alarm ID."""
    text = raw.strip()
    if not (text.isascii() and text.isdigit()):
        raise ValidationError(f"Invalid alarm ID '{raw}'. Expected a positive integer.")
    alarm_id = int(text)
    if alarm_id <= 0:
        raise ValidationError("Alarm ID must be a positive integer.")
    return alarm_id
