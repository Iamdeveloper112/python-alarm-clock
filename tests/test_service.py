"""Unit tests for AlarmService use cases."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from alarm_clock.exceptions import InvalidStateError, ValidationError
from alarm_clock.models import Alarm, AlarmStatus
from alarm_clock.scheduler import AlarmScheduler
from alarm_clock.service import AlarmService
from alarm_clock.store import AlarmStore


class _FakeClock:
    def __init__(self, initial: datetime) -> None:
        self._now = initial

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> None:
        self._now += delta


class _RecordingNotifier:
    def __init__(self) -> None:
        self.events: list[Alarm] = []
        self.stopped_ids: list[int] = []
        self.shutdown_count = 0

    def notify(self, alarm: Alarm) -> None:
        self.events.append(alarm)

    def stop_alarm(self, alarm_id: int) -> None:
        self.stopped_ids.append(alarm_id)

    def shutdown(self) -> None:
        self.shutdown_count += 1


class TestAlarmService(unittest.TestCase):
    def setUp(self) -> None:
        self.tz = timezone.utc
        self.now = datetime(2026, 12, 11, 14, 0, 0, tzinfo=self.tz)
        self.clock = _FakeClock(self.now)
        self.store = AlarmStore()
        self.notifier = _RecordingNotifier()
        self.scheduler = AlarmScheduler(self.store, self.notifier, self.clock)
        self.service = AlarmService(
            self.store,
            self.scheduler,
            self.clock,
            default_snooze=timedelta(minutes=5),
        )

    def test_add_trigger_snooze_and_dismiss_single_ringing(self) -> None:
        alarm, rolled = self.service.add_alarm("10s", "Check kettle")
        self.assertFalse(rolled)
        self.assertEqual(alarm.label, "Check kettle")

        self.clock.advance(timedelta(seconds=10))
        self.scheduler.process_due()
        self.assertEqual(len(self.notifier.events), 1)

        # Snooze with omitted ID and default 5m duration
        snoozed = self.service.snooze_alarm()
        self.assertEqual(snoozed.status, AlarmStatus.SNOOZED)
        self.assertIn(snoozed.id, self.notifier.stopped_ids)
        self.assertEqual(snoozed.snooze_count, 1)
        self.assertEqual(snoozed.trigger_at, self.clock.now() + timedelta(minutes=5))

        # Trigger again after 5m and dismiss with omitted ID
        self.clock.advance(timedelta(minutes=5))
        self.scheduler.process_due()
        dismissed = self.service.dismiss_alarm()
        self.assertEqual(dismissed.status, AlarmStatus.DISMISSED)
        self.assertIn(dismissed.id, self.notifier.stopped_ids)

    def test_shutdown_stops_notifier_playback(self) -> None:
        self.service.shutdown()
        self.assertEqual(self.notifier.shutdown_count, 1)

    def test_delete_removes_scheduled_alarm_and_stops_ringing_alarm(self) -> None:
        scheduled, _ = self.service.add_alarm("10s", "Scheduled")
        self.service.delete_alarm(scheduled.id)
        self.assertEqual(self.service.list_alarms(), [])

        ringing, _ = self.service.add_alarm("5s", "Ringing")
        self.clock.advance(timedelta(seconds=5))
        self.scheduler.process_due()
        self.service.delete_alarm(ringing.id)

        self.assertEqual(self.service.list_alarms(), [])
        self.assertIn(ringing.id, self.notifier.stopped_ids)

    def test_snooze_or_dismiss_when_none_ringing_raises(self) -> None:
        self.service.add_alarm("30s", "Pending")
        with self.assertRaises(InvalidStateError):
            self.service.snooze_alarm()
        with self.assertRaises(InvalidStateError):
            self.service.dismiss_alarm()

    def test_multiple_ringing_requires_explicit_id(self) -> None:
        a1, _ = self.service.add_alarm("5s", "One")
        a2, _ = self.service.add_alarm("5s", "Two")
        self.clock.advance(timedelta(seconds=5))
        self.scheduler.process_due()

        with self.assertRaises(ValidationError):
            self.service.snooze_alarm()
        with self.assertRaises(ValidationError):
            self.service.dismiss_alarm()

        snoozed = self.service.snooze_alarm(alarm_id=a1.id, raw_duration="2m")
        self.assertEqual(snoozed.id, a1.id)

        # Now only a2 is ringing, so omitting ID succeeds
        dismissed = self.service.dismiss_alarm()
        self.assertEqual(dismissed.id, a2.id)

    def test_add_wall_clock_rollover_flag(self) -> None:
        alarm, rolled = self.service.add_alarm("09:00", "Morning")
        self.assertTrue(rolled)
        self.assertEqual(alarm.trigger_at.date(), (self.now + timedelta(days=1)).date())


if __name__ == "__main__":
    unittest.main()
