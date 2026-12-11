"""Unit tests for AlarmCLI command dispatch and REPL lifecycle."""

from __future__ import annotations

import io
import unittest
from datetime import datetime, timedelta, timezone

from alarm_clock.cli import AlarmCLI
from alarm_clock.exceptions import AlarmNotFoundError, ValidationError
from alarm_clock.models import Alarm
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


class _SilentNotifier:
    def notify(self, alarm: Alarm) -> None:
        pass


class TestAlarmCLI(unittest.TestCase):
    def setUp(self) -> None:
        self.now = datetime(2026, 12, 11, 14, 0, 0, tzinfo=timezone.utc)
        self.clock = _FakeClock(self.now)
        self.store = AlarmStore()
        self.scheduler = AlarmScheduler(self.store, _SilentNotifier(), self.clock)
        self.service = AlarmService(self.store, self.scheduler, self.clock)
        self.output = io.StringIO()
        self.cli = AlarmCLI(self.service, output=self.output)

    def test_add_list_cancel_and_quit(self) -> None:
        self.assertFalse(self.cli.execute_line('add 10s "Check tea"'))
        self.assertFalse(self.cli.execute_line("add 15:30 Afternoon sync"))
        self.assertFalse(self.cli.execute_line('add "12-12-2026 16:45" Date specific'))
        self.assertFalse(self.cli.execute_line("list"))
        self.assertFalse(self.cli.execute_line("cancel 1"))
        self.assertTrue(self.cli.execute_line("quit"))

        rendered = self.output.getvalue()
        self.assertIn("Scheduled alarm #1 'Check tea'", rendered)
        self.assertIn("Afternoon sync", rendered)
        self.assertIn("Date specific", rendered)
        self.assertIn("Cancelled alarm #1.", rendered)
        self.assertIn("Goodbye.", rendered)

    def test_delete_removes_alarm_from_list(self) -> None:
        self.cli.execute_line("add 10s Temporary")
        self.cli.execute_line("delete 1")
        self.assertIn("Deleted alarm #1.", self.output.getvalue())
        self.output.seek(0)
        self.output.truncate(0)
        self.cli.execute_line("list")

        rendered = self.output.getvalue()
        self.assertIn("No alarms scheduled.", rendered)
        self.assertNotIn("Temporary", rendered)

    def test_delete_multiple_alarms_at_once(self) -> None:
        self.cli.execute_line("add 1h First")
        self.cli.execute_line("add 2h Second")
        self.cli.execute_line("add 3h Keep")

        self.cli.execute_line("delete 1, 2")
        self.assertIn("Deleted alarms #1, #2.", self.output.getvalue())

        self.output.seek(0)
        self.output.truncate(0)
        self.cli.execute_line("list")
        rendered = self.output.getvalue()
        self.assertIn("Keep", rendered)
        self.assertNotIn("First", rendered)
        self.assertNotIn("Second", rendered)

    def test_delete_multiple_is_atomic_for_missing_id(self) -> None:
        self.cli.execute_line("add 1h First")
        self.cli.execute_line("add 2h Second")

        with self.assertRaises(AlarmNotFoundError):
            self.cli.execute_line("delete 1, 999")

        self.assertEqual(
            [alarm.id for alarm in self.service.list_alarms()],
            [1, 2],
        )

    def test_snooze_argument_variants(self) -> None:
        a1, _ = self.service.add_alarm("5s", "Tea")
        self.clock.advance(timedelta(seconds=5))
        self.scheduler.process_due()

        # `snooze 10s` -> omitted ID, explicit duration
        self.cli.execute_line("snooze 10s")
        self.assertIn("Snoozed alarm #1", self.output.getvalue())
        self.assertIn("(snooze #1)", self.output.getvalue())

        # Trigger again, then `snooze 1 15s`
        self.clock.advance(timedelta(seconds=10))
        self.scheduler.process_due()
        self.cli.execute_line(f"snooze {a1.id} 15s")
        self.assertIn("(snooze #2)", self.output.getvalue())

        # Trigger again, then `dismiss`
        self.clock.advance(timedelta(seconds=15))
        self.scheduler.process_due()
        self.cli.execute_line("dismiss")
        self.assertIn("Dismissed alarm #1.", self.output.getvalue())

    def test_validation_errors(self) -> None:
        for bad_cmd in (
            'add 10s "unclosed quote',
            "unknown_cmd",
            "add",
            "cancel",
            "cancel ²",
            "delete",
            "delete ²",
            "delete 1 2",
            "delete 1,,2",
            "delete 1, 1",
            "snooze ²",
            "list extra",
            "quit extra",
            "snooze 1 2 3",
            "dismiss 1 2",
        ):
            with self.subTest(bad_cmd=bad_cmd):
                with self.assertRaises(ValidationError):
                    self.cli.execute_line(bad_cmd)

    def test_list_subsecond_remaining_rounds_up(self) -> None:
        self.cli.execute_line("add 1s Soon")
        self.clock.advance(timedelta(milliseconds=250))
        self.output.seek(0)
        self.output.truncate(0)
        self.cli.execute_line("list")
        self.assertIn("1s", self.output.getvalue())
        self.assertNotIn("due", self.output.getvalue())

    def test_repl_handles_errors_and_eof_and_shuts_down(self) -> None:
        commands = iter(["badcmd", "add 10s Tea", "help"])

        def fake_input(_prompt: str) -> str:
            try:
                return next(commands)
            except StopIteration as exc:
                raise EOFError from exc

        cli = AlarmCLI(self.service, input_fn=fake_input, output=self.output)
        cli.run()

        rendered = self.output.getvalue()
        self.assertIn("Error: Unknown command 'badcmd'", rendered)
        self.assertIn("Scheduled alarm #1 'Tea'", rendered)
        self.assertIn("Shutting down...", rendered)
        self.assertFalse(self.scheduler.is_running)

    def test_help_includes_date_specific_and_delete_formats(self) -> None:
        self.cli.execute_line("help")
        self.assertIn("DD-MM-YYYY HH:MM[:SS]", self.output.getvalue())
        self.assertIn("delete <id>", self.output.getvalue())

    def test_repl_handles_keyboard_interrupt_gracefully(self) -> None:
        def interrupt_input(_prompt: str) -> str:
            raise KeyboardInterrupt

        cli = AlarmCLI(self.service, input_fn=interrupt_input, output=self.output)
        cli.run()
        self.assertIn("Interrupted. Shutting down...", self.output.getvalue())
        self.assertFalse(self.scheduler.is_running)


if __name__ == "__main__":
    unittest.main()
