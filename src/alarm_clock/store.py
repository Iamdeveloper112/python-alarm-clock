"""Thread-safe in-memory storage for alarms."""

from __future__ import annotations

import itertools
import threading
from dataclasses import replace
from datetime import datetime

from alarm_clock.exceptions import AlarmNotFoundError, InvalidStateError, ValidationError
from alarm_clock.models import Alarm, AlarmStatus


class AlarmStore:
    """Thread-safe repository managing alarm lifecycle transitions in memory."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._alarms: dict[int, Alarm] = {}
        self._id_counter = itertools.count(1)

    def _get_or_raise(self, alarm_id: int) -> Alarm:
        alarm = self._alarms.get(alarm_id)
        if alarm is None:
            raise AlarmNotFoundError(f"Alarm #{alarm_id} not found.")
        return alarm

    def create(self, trigger_at: datetime, label: str, created_at: datetime) -> Alarm:
        """Create and store a new scheduled alarm, returning a defensive copy."""
        with self._lock:
            alarm_id = next(self._id_counter)
            alarm = Alarm(
                id=alarm_id,
                trigger_at=trigger_at,
                label=label,
                status=AlarmStatus.SCHEDULED,
                created_at=created_at,
            )
            self._alarms[alarm_id] = alarm
            return replace(alarm)

    def get(self, alarm_id: int) -> Alarm:
        """Return a defensive copy of the alarm with the given ID."""
        with self._lock:
            return replace(self._get_or_raise(alarm_id))

    def list_all(self) -> list[Alarm]:
        """Return defensive copies of all alarms ordered by trigger time then ID."""
        with self._lock:
            return [
                replace(alarm)
                for alarm in sorted(
                    self._alarms.values(),
                    key=lambda a: (a.trigger_at, a.id),
                )
            ]

    def list_ringing(self) -> list[Alarm]:
        """Return defensive copies of all currently ringing alarms."""
        with self._lock:
            return [
                replace(alarm)
                for alarm in sorted(
                    (a for a in self._alarms.values() if a.status == AlarmStatus.RINGING),
                    key=lambda a: (a.trigger_at, a.id),
                )
            ]

    def cancel(self, alarm_id: int) -> Alarm:
        """Cancel an active (scheduled or snoozed) alarm."""
        with self._lock:
            alarm = self._get_or_raise(alarm_id)
            if not alarm.status.is_active:
                raise InvalidStateError(
                    f"Cannot cancel alarm #{alarm_id} with status '{alarm.status.value}'."
                )
            alarm.status = AlarmStatus.CANCELLED
            return replace(alarm)

    def delete(self, alarm_id: int) -> Alarm:
        """Permanently remove an alarm and return its final snapshot."""
        return self.delete_many([alarm_id])[0]

    def delete_many(self, alarm_ids: list[int]) -> list[Alarm]:
        """Permanently remove multiple alarms atomically and return their snapshots."""
        if not alarm_ids:
            raise ValidationError("At least one alarm ID is required.")
        if len(set(alarm_ids)) != len(alarm_ids):
            raise ValidationError("Alarm IDs must not contain duplicates.")

        with self._lock:
            alarms = [self._get_or_raise(alarm_id) for alarm_id in alarm_ids]
            for alarm_id in alarm_ids:
                del self._alarms[alarm_id]
            return [replace(alarm) for alarm in alarms]

    def snooze(self, alarm_id: int, new_trigger_at: datetime) -> Alarm:
        """Reschedule a ringing alarm to a future trigger time."""
        with self._lock:
            alarm = self._get_or_raise(alarm_id)
            if alarm.status != AlarmStatus.RINGING:
                raise InvalidStateError(
                    f"Cannot snooze alarm #{alarm_id} with status '{alarm.status.value}'."
                )
            alarm.status = AlarmStatus.SNOOZED
            alarm.trigger_at = new_trigger_at
            alarm.snooze_count += 1
            return replace(alarm)

    def dismiss(self, alarm_id: int) -> Alarm:
        """Dismiss a currently ringing alarm."""
        with self._lock:
            alarm = self._get_or_raise(alarm_id)
            if alarm.status != AlarmStatus.RINGING:
                raise InvalidStateError(
                    f"Cannot dismiss alarm #{alarm_id} with status '{alarm.status.value}'."
                )
            alarm.status = AlarmStatus.DISMISSED
            return replace(alarm)

    def mark_ringing_if_due(
        self, alarm_id: int, expected_trigger_at: datetime
    ) -> Alarm | None:
        """Atomically transition an active alarm to RINGING if trigger_at matches.

        Returns None if the alarm was cancelled, already triggered, or rescheduled
        (stale min-heap entry).
        """
        with self._lock:
            alarm = self._alarms.get(alarm_id)
            if alarm is None or not alarm.status.is_active:
                return None
            if alarm.trigger_at != expected_trigger_at:
                return None
            alarm.status = AlarmStatus.RINGING
            return replace(alarm)
