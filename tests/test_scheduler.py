"""Unit and concurrency tests for AlarmScheduler."""

from __future__ import annotations

import io
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from alarm_clock.clock import SystemClock
from alarm_clock.models import Alarm
from alarm_clock.notifier import ConsoleNotifier
from alarm_clock.scheduler import AlarmScheduler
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
        self.event_signal = threading.Event()

    def notify(self, alarm: Alarm) -> None:
        self.events.append(alarm)
        self.event_signal.set()


class _FailingNotifier:
    def __init__(self) -> None:
        self.attempts = 0

    def notify(self, alarm: Alarm) -> None:
        self.attempts += 1
        raise RuntimeError("boom")


class _BlockingNotifier:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()

    def notify(self, alarm: Alarm) -> None:
        self.started.set()
        self.release.wait(timeout=2.0)


class TestAlarmScheduler(unittest.TestCase):
    def setUp(self) -> None:
        self.tz = timezone.utc
        self.base = datetime(2026, 12, 11, 12, 0, 0, tzinfo=self.tz)
        self.clock = _FakeClock(self.base)
        self.store = AlarmStore()
        self.notifier = _RecordingNotifier()
        self.scheduler = AlarmScheduler(self.store, self.notifier, self.clock)

    def test_chronological_and_fifo_tie_ordering(self) -> None:
        t_late = self.base + timedelta(seconds=30)
        t_early = self.base + timedelta(seconds=10)

        a_late = self.store.create(t_late, "Late", self.base)
        a_early_1 = self.store.create(t_early, "Early 1", self.base)
        a_early_2 = self.store.create(t_early, "Early 2", self.base)

        self.scheduler.schedule(a_late)
        self.scheduler.schedule(a_early_1)
        self.scheduler.schedule(a_early_2)

        self.assertEqual(self.scheduler.process_due(), [])
        self.clock.advance(timedelta(seconds=10))
        due_1 = self.scheduler.process_due()
        self.assertEqual([a.id for a in due_1], [a_early_1.id, a_early_2.id])

        self.clock.advance(timedelta(seconds=20))
        due_2 = self.scheduler.process_due()
        self.assertEqual([a.id for a in due_2], [a_late.id])

    def test_lazy_cancellation_and_snooze_ignore_stale_heap_entries(self) -> None:
        t1 = self.base + timedelta(seconds=10)
        t2 = self.base + timedelta(seconds=20)
        a_cancel = self.store.create(t1, "Cancel me", self.base)
        a_snooze = self.store.create(t1, "Snooze me", self.base)

        self.scheduler.schedule(a_cancel)
        self.scheduler.schedule(a_snooze)

        self.store.cancel(a_cancel.id)

        # Trigger a_snooze at t1, then snooze to t_snoozed
        self.clock.advance(timedelta(seconds=10))
        triggered = self.scheduler.process_due()
        self.assertEqual([a.id for a in triggered], [a_snooze.id])

        t_snoozed = self.base + timedelta(seconds=40)
        snoozed = self.store.snooze(a_snooze.id, t_snoozed)
        # Push a stale entry manually via schedule? No, simulate stale + new:
        self.scheduler.schedule(snoozed)

        self.clock.advance(timedelta(seconds=10))  # now = +20s
        self.assertEqual(self.scheduler.process_due(), [])

        self.clock.advance(timedelta(seconds=20))  # now = +40s
        due = self.scheduler.process_due()
        self.assertEqual([a.id for a in due], [a_snooze.id])

    def test_deleted_alarm_heap_entry_is_ignored_when_due(self) -> None:
        alarm = self.store.create(
            self.base + timedelta(seconds=5), "Delete me", self.base
        )
        self.scheduler.schedule(alarm)
        self.scheduler.delete_alarm(alarm.id)

        self.clock.advance(timedelta(seconds=5))

        self.assertEqual(self.scheduler.process_due(), [])
        self.assertEqual(self.notifier.events, [])

    def test_notifier_failure_does_not_abort_remaining_alarms(self) -> None:
        failing = _FailingNotifier()
        scheduler = AlarmScheduler(self.store, failing, self.clock)
        t1 = self.base + timedelta(seconds=5)
        a1 = self.store.create(t1, "One", self.base)
        a2 = self.store.create(t1, "Two", self.base)
        scheduler.schedule(a1)
        scheduler.schedule(a2)

        self.clock.advance(timedelta(seconds=5))
        stderr_buf = io.StringIO()
        original_stderr = __import__("sys").stderr
        __import__("sys").stderr = stderr_buf
        try:
            triggered = scheduler.process_due()
        finally:
            __import__("sys").stderr = original_stderr

        self.assertEqual(len(triggered), 2)
        self.assertEqual(failing.attempts, 2)
        self.assertIn("Notifier error", stderr_buf.getvalue())

    def test_delete_waits_for_in_progress_trigger_dispatch(self) -> None:
        notifier = _BlockingNotifier()
        scheduler = AlarmScheduler(self.store, notifier, self.clock)
        alarm = self.store.create(self.base + timedelta(seconds=1), "Delete race", self.base)
        scheduler.schedule(alarm)
        self.clock.advance(timedelta(seconds=1))

        dispatch = threading.Thread(target=scheduler.process_due)
        dispatch.start()
        self.assertTrue(notifier.started.wait(timeout=1.0))

        delete_started = threading.Event()
        delete_finished = threading.Event()

        def delete_alarm() -> None:
            delete_started.set()
            scheduler.delete_alarm(alarm.id)
            delete_finished.set()

        deletion = threading.Thread(target=delete_alarm)
        deletion.start()
        self.assertTrue(delete_started.wait(timeout=1.0))
        self.assertFalse(delete_finished.wait(timeout=0.05))

        notifier.release.set()
        dispatch.join(timeout=1.0)
        deletion.join(timeout=1.0)
        self.assertFalse(dispatch.is_alive())
        self.assertFalse(deletion.is_alive())
        self.assertTrue(delete_finished.is_set())
        self.assertEqual(self.store.list_all(), [])

    def test_multithreaded_early_wakeup_and_graceful_shutdown(self) -> None:
        real_clock = SystemClock()
        store = AlarmStore()
        notifier = _RecordingNotifier()
        scheduler = AlarmScheduler(store, notifier, real_clock)
        scheduler.start()
        self.assertTrue(scheduler.is_running)

        try:
            now = real_clock.now()
            far_alarm = store.create(now + timedelta(seconds=30), "Far", now)
            scheduler.schedule(far_alarm)
            time.sleep(0.02)

            # Adding an earlier alarm must wake the Condition.wait() promptly
            near_alarm = store.create(now + timedelta(milliseconds=60), "Near", now)
            scheduler.schedule(near_alarm)

            fired = notifier.event_signal.wait(timeout=1.0)
            self.assertTrue(fired)
            self.assertEqual([a.id for a in notifier.events], [near_alarm.id])
        finally:
            stopped = scheduler.stop(timeout=2.0)
            self.assertTrue(stopped)
            self.assertFalse(scheduler.is_running)

    def test_console_notifier_output_formatting(self) -> None:
        buf = io.StringIO()
        notifier = ConsoleNotifier(stream=buf, bell=False, prompt="alarm> ")
        alarm = self.store.create(self.base + timedelta(seconds=10), "Standup", self.base)
        try:
            with patch("alarm_clock.notifier._play_platform_sound", return_value=True):
                notifier.notify(alarm)
                text = buf.getvalue()
                self.assertIn(f"ALARM #{alarm.id} RINGING", text)
                self.assertIn("Label: Standup", text)
                self.assertTrue(text.endswith("alarm> "))
        finally:
            notifier.shutdown()


if __name__ == "__main__":
    unittest.main()
