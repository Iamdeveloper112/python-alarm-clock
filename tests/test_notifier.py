"""Unit tests for repeating console alarm playback."""

from __future__ import annotations

import io
import sys
import threading
import time
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from alarm_clock.models import Alarm, AlarmStatus
from alarm_clock.notifier import ConsoleNotifier, _play_platform_sound


class TestConsoleNotifier(unittest.TestCase):
    def test_windows_audio_failure_selects_terminal_bell_fallback(self) -> None:
        winsound = SimpleNamespace(
            MB_ICONEXCLAMATION=1,
            MessageBeep=Mock(side_effect=RuntimeError("unavailable")),
        )
        with (
            patch("alarm_clock.notifier.sys.platform", "win32"),
            patch.dict(sys.modules, {"winsound": winsound}),
        ):
            self.assertFalse(_play_platform_sound(threading.Event()))

    def test_terminal_bell_repeats_and_stops_for_alarm(self) -> None:
        output = io.StringIO()
        output_lock = threading.RLock()
        notifier = ConsoleNotifier(stream=output, prompt=None, lock=output_lock)
        alarm = Alarm(
            id=1,
            trigger_at=datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc),
            label="Test",
            status=AlarmStatus.RINGING,
            created_at=datetime(2026, 12, 11, 14, 0, tzinfo=timezone.utc),
        )
        attempted = threading.Event()

        def unavailable_sound(_stop_event: threading.Event) -> bool:
            attempted.set()
            return False

        try:
            with patch(
                "alarm_clock.notifier._play_platform_sound",
                side_effect=unavailable_sound,
            ) as play_sound:
                notifier.notify(alarm)
                self.assertTrue(attempted.wait(timeout=1.0))

                deadline = time.monotonic() + 1.0
                while time.monotonic() < deadline:
                    with output_lock:
                        if output.getvalue().count("\a") >= 2:
                            break
                    time.sleep(0.01)
                with output_lock:
                    self.assertGreaterEqual(output.getvalue().count("\a"), 2)

                notifier.stop_alarm(alarm.id)
                calls_after_stop = play_sound.call_count
                time.sleep(0.05)
                self.assertEqual(play_sound.call_count, calls_after_stop)
        finally:
            notifier.shutdown()

    def test_shutdown_stops_all_playback(self) -> None:
        notifier = ConsoleNotifier(stream=io.StringIO(), prompt=None)
        alarm = Alarm(
            id=1,
            trigger_at=datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc),
            label="Test",
            status=AlarmStatus.RINGING,
            created_at=datetime(2026, 12, 11, 14, 0, tzinfo=timezone.utc),
        )
        attempted = threading.Event()

        def unavailable_sound(_stop_event: threading.Event) -> bool:
            attempted.set()
            return False

        try:
            with patch(
                "alarm_clock.notifier._play_platform_sound",
                side_effect=unavailable_sound,
            ) as play_sound:
                notifier.notify(alarm)
                self.assertTrue(attempted.wait(timeout=1.0))
                notifier.shutdown()
                calls_after_shutdown = play_sound.call_count
                time.sleep(0.05)
                self.assertEqual(play_sound.call_count, calls_after_shutdown)
        finally:
            notifier.shutdown()


if __name__ == "__main__":
    unittest.main()
