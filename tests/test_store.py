"""Unit and concurrency tests for AlarmStore."""

from __future__ import annotations

import threading
import unittest
from datetime import datetime, timedelta, timezone

from alarm_clock.exceptions import AlarmNotFoundError, InvalidStateError
from alarm_clock.models import AlarmStatus
from alarm_clock.store import AlarmStore


class TestAlarmStore(unittest.TestCase):
    def setUp(self) -> None:
        self.tz = timezone.utc
        self.now = datetime(2026, 12, 11, 10, 0, 0, tzinfo=self.tz)
        self.store = AlarmStore()

    def test_create_get_and_defensive_copy(self) -> None:
        created = self.store.create(self.now + timedelta(seconds=30), "Tea", self.now)
        self.assertEqual(created.id, 1)
        self.assertEqual(created.status, AlarmStatus.SCHEDULED)

        # Mutating returned copy must not affect stored state
        created.label = "Mutated"
        fetched = self.store.get(1)
        self.assertEqual(fetched.label, "Tea")

    def test_list_all_ordered_by_trigger_then_id(self) -> None:
        a1 = self.store.create(self.now + timedelta(seconds=60), "Later", self.now)
        a2 = self.store.create(self.now + timedelta(seconds=10), "First", self.now)
        a3 = self.store.create(self.now + timedelta(seconds=10), "Second", self.now)

        ordered_ids = [a.id for a in self.store.list_all()]
        self.assertEqual(ordered_ids, [a2.id, a3.id, a1.id])

    def test_missing_alarm_raises(self) -> None:
        with self.assertRaises(AlarmNotFoundError):
            self.store.get(999)
        with self.assertRaises(AlarmNotFoundError):
            self.store.cancel(999)
        with self.assertRaises(AlarmNotFoundError):
            self.store.dismiss(999)

    def test_cancel_lifecycle(self) -> None:
        alarm = self.store.create(self.now + timedelta(seconds=30), "Test", self.now)
        cancelled = self.store.cancel(alarm.id)
        self.assertEqual(cancelled.status, AlarmStatus.CANCELLED)

        with self.assertRaises(InvalidStateError):
            self.store.cancel(alarm.id)

    def test_delete_removes_alarm_and_rejects_missing_id(self) -> None:
        alarm = self.store.create(self.now + timedelta(seconds=30), "Remove me", self.now)

        deleted = self.store.delete(alarm.id)

        self.assertEqual(deleted.id, alarm.id)
        self.assertEqual(self.store.list_all(), [])
        with self.assertRaises(AlarmNotFoundError):
            self.store.delete(alarm.id)

    def test_delete_many_is_atomic_when_an_id_is_missing(self) -> None:
        first = self.store.create(self.now + timedelta(seconds=30), "First", self.now)
        second = self.store.create(self.now + timedelta(seconds=60), "Second", self.now)

        with self.assertRaises(AlarmNotFoundError):
            self.store.delete_many([first.id, 999])

        self.assertEqual([alarm.id for alarm in self.store.list_all()], [first.id, second.id])

    def test_mark_ringing_snooze_and_dismiss(self) -> None:
        t1 = self.now + timedelta(seconds=10)
        alarm = self.store.create(t1, "Standup", self.now)

        # Stale trigger timestamp must be ignored
        self.assertIsNone(
            self.store.mark_ringing_if_due(alarm.id, self.now + timedelta(seconds=5))
        )
        ringing = self.store.mark_ringing_if_due(alarm.id, t1)
        self.assertIsNotNone(ringing)
        self.assertEqual(ringing.status, AlarmStatus.RINGING)  # type: ignore[union-attr]

        # Cannot cancel while ringing
        with self.assertRaises(InvalidStateError):
            self.store.cancel(alarm.id)

        # Snooze transitions to SNOOZED and ignores old trigger timestamp
        t2 = self.now + timedelta(minutes=5)
        snoozed = self.store.snooze(alarm.id, t2)
        self.assertEqual(snoozed.status, AlarmStatus.SNOOZED)
        self.assertEqual(snoozed.snooze_count, 1)
        self.assertIsNone(self.store.mark_ringing_if_due(alarm.id, t1))

        # Trigger at new snoozed time, then dismiss
        self.assertIsNotNone(self.store.mark_ringing_if_due(alarm.id, t2))
        dismissed = self.store.dismiss(alarm.id)
        self.assertEqual(dismissed.status, AlarmStatus.DISMISSED)

        with self.assertRaises(InvalidStateError):
            self.store.snooze(alarm.id, t2 + timedelta(minutes=5))
        with self.assertRaises(InvalidStateError):
            self.store.dismiss(alarm.id)

    def test_thread_safe_concurrent_access(self) -> None:
        errors: list[Exception] = []
        created_ids: list[int] = []
        ids_lock = threading.Lock()

        def worker(worker_idx: int) -> None:
            try:
                for i in range(50):
                    trigger = self.now + timedelta(seconds=worker_idx * 100 + i + 1)
                    alarm = self.store.create(trigger, f"w{worker_idx}-{i}", self.now)
                    with ids_lock:
                        created_ids.append(alarm.id)
                    if i % 3 == 0:
                        self.store.cancel(alarm.id)
                    elif i % 3 == 1:
                        self.store.mark_ringing_if_due(alarm.id, trigger)
                    _ = self.store.list_all()
            except Exception as exc:  # pragma: no cover - assertion catches
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(idx,)) for idx in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5.0)

        self.assertEqual(errors, [])
        self.assertEqual(len(created_ids), 300)
        self.assertEqual(len(set(created_ids)), 300)
        self.assertEqual(len(self.store.list_all()), 300)


if __name__ == "__main__":
    unittest.main()
