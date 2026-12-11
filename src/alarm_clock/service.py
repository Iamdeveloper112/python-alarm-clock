"""Application service layer coordinating parsing, storage, and scheduling."""

from __future__ import annotations

from datetime import datetime, timedelta

from alarm_clock.clock import Clock
from alarm_clock.exceptions import InvalidStateError, ValidationError
from alarm_clock.models import Alarm
from alarm_clock.parser import parse_alarm_time, parse_duration
from alarm_clock.scheduler import AlarmScheduler
from alarm_clock.store import AlarmStore


class AlarmService:
    """High-level facade for managing alarm lifecycle operations."""

    def __init__(
        self,
        store: AlarmStore,
        scheduler: AlarmScheduler,
        clock: Clock,
        *,
        default_snooze: timedelta = timedelta(minutes=5),
    ) -> None:
        if default_snooze <= timedelta(0):
            raise ValueError("default_snooze must be positive.")
        self._store = store
        self._scheduler = scheduler
        self._clock = clock
        self._default_snooze = default_snooze

    def start(self) -> None:
        """Start background scheduling."""
        self._scheduler.start()

    def shutdown(self, timeout: float = 2.0) -> bool:
        """Gracefully stop background scheduling."""
        return self._scheduler.stop(timeout=timeout)

    def current_time(self) -> datetime:
        """Return the current clock timestamp."""
        return self._clock.now()

    def add_alarm(self, raw_time: str, label: str = "") -> tuple[Alarm, bool]:
        """Validate, store, and schedule a new alarm.

        Returns (created_alarm, rolled_to_tomorrow).
        """
        now = self._clock.now()
        trigger_at, rolled_to_tomorrow = parse_alarm_time(raw_time, now)
        alarm = self._store.create(
            trigger_at=trigger_at,
            label=label.strip(),
            created_at=now,
        )
        self._scheduler.schedule(alarm)
        return alarm, rolled_to_tomorrow

    def list_alarms(self) -> list[Alarm]:
        """Return snapshots of all alarms ordered by trigger time."""
        return self._store.list_all()

    def cancel_alarm(self, alarm_id: int) -> Alarm:
        """Cancel an active alarm."""
        return self._store.cancel(alarm_id)

    def delete_alarm(self, alarm_id: int) -> Alarm:
        """Permanently remove an alarm from storage and scheduling."""
        return self._scheduler.delete_alarm(alarm_id)

    def delete_alarms(self, alarm_ids: list[int]) -> list[Alarm]:
        """Permanently remove multiple alarms atomically."""
        return self._scheduler.delete_alarms(alarm_ids)

    def snooze_alarm(
        self, alarm_id: int | None = None, raw_duration: str | None = None
    ) -> Alarm:
        """Snooze a ringing alarm by the given duration or default snooze interval."""
        delta = (
            parse_duration(raw_duration)
            if raw_duration is not None
            else self._default_snooze
        )
        target_id = self._resolve_ringing_id(alarm_id)
        new_trigger_at = self._clock.now() + delta
        alarm = self._store.snooze(target_id, new_trigger_at)
        self._scheduler.stop_alarm(target_id)
        self._scheduler.schedule(alarm)
        return alarm

    def dismiss_alarm(self, alarm_id: int | None = None) -> Alarm:
        """Dismiss a ringing alarm."""
        target_id = self._resolve_ringing_id(alarm_id)
        alarm = self._store.dismiss(target_id)
        self._scheduler.stop_alarm(target_id)
        return alarm

    def _resolve_ringing_id(self, alarm_id: int | None) -> int:
        if alarm_id is not None:
            return alarm_id

        ringing = self._store.list_ringing()
        if not ringing:
            raise InvalidStateError("No alarm is currently ringing.")
        if len(ringing) > 1:
            ids = ", ".join(f"#{alarm.id}" for alarm in ringing)
            raise ValidationError(
                f"Multiple alarms are ringing ({ids}). Please specify an alarm ID."
            )
        return ringing[0].id
