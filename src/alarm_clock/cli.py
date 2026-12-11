"""Interactive command-line interface for the alarm clock."""

from __future__ import annotations

import math
import shlex
import sys
import threading
from collections.abc import Callable
from datetime import datetime
from typing import TextIO

from alarm_clock.exceptions import AlarmClockError, ValidationError
from alarm_clock.models import Alarm, AlarmStatus
from alarm_clock.parser import parse_alarm_id
from alarm_clock.service import AlarmService

_HELP_TEXT = """Commands:
  add <time> [label]        Schedule an alarm (e.g. 'add 10s "Check tea"', 'add 07:30 Standup')
                            Formats: duration, 24h time (HH:MM[:SS]), or a future date
                            and time: "DD-MM-YYYY HH:MM[:SS]" (quote the date and time)
  list                      Show all alarms and their statuses
  cancel <id>               Cancel a scheduled or snoozed alarm
  delete <id>[, <id> ...]   Permanently remove one or more alarms from schedule and list
  snooze [id] [duration]    Snooze a ringing alarm (default duration: 5m)
  dismiss [id]              Dismiss a ringing alarm
  help                      Show this help message
  quit | exit               Exit the alarm clock gracefully"""


def _format_remaining(trigger_at: datetime, now: datetime) -> str:
    total_seconds = (trigger_at - now).total_seconds()
    if total_seconds <= 0:
        return "due"
    seconds = math.ceil(total_seconds)
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    parts: list[str] = []
    if hours:
        parts.append(f"{hours}h")
    if minutes or hours:
        parts.append(f"{minutes}m")
    parts.append(f"{secs}s")
    return " ".join(parts)


class AlarmCLI:
    """Interactive REPL handling user commands and formatting output."""

    def __init__(
        self,
        service: AlarmService,
        *,
        input_fn: Callable[[str], str] = input,
        output: TextIO | None = None,
        prompt: str = "alarm> ",
        output_lock: threading.RLock | None = None,
    ) -> None:
        self._service = service
        self._input_fn = input_fn
        self._output = output if output is not None else sys.stdout
        self._prompt = prompt
        self._output_lock = output_lock if output_lock is not None else threading.RLock()

    def _write(self, message: str = "") -> None:
        with self._output_lock:
            self._output.write(f"{message}\n")
            self._output.flush()

    def run(self) -> None:
        """Start the scheduler and run the interactive REPL until exit."""
        self._service.start()
        self._write("CLI Alarm Clock started. Type 'help' for available commands.")
        try:
            while True:
                try:
                    raw_line = self._input_fn(self._prompt)
                except EOFError:
                    self._write("\nShutting down...")
                    break
                except KeyboardInterrupt:
                    self._write("\nInterrupted. Shutting down...")
                    break

                try:
                    should_exit = self.execute_line(raw_line)
                except AlarmClockError as exc:
                    self._write(f"Error: {exc}")
                    continue

                if should_exit:
                    break
        finally:
            stopped = self._service.shutdown()
            if not stopped:
                self._write("Warning: scheduler thread did not stop cleanly within timeout.")

    def execute_line(self, raw_line: str) -> bool:
        """Parse and execute a single command line. Returns True if CLI should exit."""
        stripped = raw_line.strip()
        if not stripped:
            return False

        try:
            tokens = shlex.split(stripped)
        except ValueError as exc:
            raise ValidationError(f"Malformed input: {exc}") from exc

        command = tokens[0].lower()
        args = tokens[1:]

        if command in ("quit", "exit"):
            if args:
                raise ValidationError(f"'{command}' takes no arguments.")
            self._write("Goodbye.")
            return True
        if command in ("help", "?"):
            self._write(_HELP_TEXT)
            return False
        if command == "add":
            self._handle_add(args)
            return False
        if command in ("list", "ls"):
            self._handle_list(args)
            return False
        if command == "cancel":
            self._handle_cancel(args)
            return False
        if command == "delete":
            self._handle_delete(args)
            return False
        if command == "snooze":
            self._handle_snooze(args)
            return False
        if command == "dismiss":
            self._handle_dismiss(args)
            return False

        raise ValidationError(
            f"Unknown command '{command}'. Type 'help' for available commands."
        )

    def _handle_add(self, args: list[str]) -> None:
        if not args:
            raise ValidationError("Usage: add <time> [label]")
        raw_time = args[0]
        label = " ".join(args[1:]) if len(args) > 1 else ""
        alarm, rolled = self._service.add_alarm(raw_time, label=label)
        trigger_str = alarm.trigger_at.strftime("%Y-%m-%d %H:%M:%S")
        note = " (scheduled for tomorrow)" if rolled else ""
        label_part = f" '{alarm.label}'" if alarm.label else ""
        self._write(f"Scheduled alarm #{alarm.id}{label_part} for {trigger_str}{note}.")

    def _handle_list(self, args: list[str]) -> None:
        if args:
            raise ValidationError("Usage: list")
        alarms = self._service.list_alarms()
        if not alarms:
            self._write("No alarms scheduled.")
            return

        now = self._service.current_time()
        self._write(
            f"{'ID':<4} {'STATUS':<10} {'TRIGGER AT':<20} {'REMAINING':<12} {'SNOOZED':<8} LABEL"
        )
        self._write("-" * 72)
        for alarm in alarms:
            self._write(self._format_alarm_row(alarm, now))

    @staticmethod
    def _format_alarm_row(alarm: Alarm, now: datetime) -> str:
        trigger_str = alarm.trigger_at.strftime("%Y-%m-%d %H:%M:%S")
        if alarm.status.is_active:
            remaining = _format_remaining(alarm.trigger_at, now)
        elif alarm.status == AlarmStatus.RINGING:
            remaining = "RINGING!"
        else:
            remaining = "-"
        label = alarm.label or "-"
        return (
            f"{alarm.id:<4} {alarm.status.value:<10} {trigger_str:<20} "
            f"{remaining:<12} {alarm.snooze_count:<8} {label}"
        )

    def _handle_cancel(self, args: list[str]) -> None:
        if len(args) != 1:
            raise ValidationError("Usage: cancel <id>")
        alarm_id = parse_alarm_id(args[0])
        alarm = self._service.cancel_alarm(alarm_id)
        self._write(f"Cancelled alarm #{alarm.id}.")

    def _handle_delete(self, args: list[str]) -> None:
        if not args:
            raise ValidationError("Usage: delete <id>[, <id> ...]")
        raw_ids = " ".join(args).split(",")
        if any(not raw_id.strip() for raw_id in raw_ids):
            raise ValidationError("Usage: delete <id>[, <id> ...]")

        alarm_ids = [parse_alarm_id(raw_id) for raw_id in raw_ids]
        if len(set(alarm_ids)) != len(alarm_ids):
            raise ValidationError("Alarm IDs must not contain duplicates.")

        alarms = self._service.delete_alarms(alarm_ids)
        if len(alarms) == 1:
            self._write(f"Deleted alarm #{alarms[0].id}.")
        else:
            ids = ", ".join(f"#{alarm.id}" for alarm in alarms)
            self._write(f"Deleted alarms {ids}.")

    def _handle_snooze(self, args: list[str]) -> None:
        alarm_id: int | None = None
        raw_duration: str | None = None

        if len(args) == 1:
            if args[0].isascii() and args[0].isdigit():
                alarm_id = parse_alarm_id(args[0])
            else:
                raw_duration = args[0]
        elif len(args) == 2:
            alarm_id = parse_alarm_id(args[0])
            raw_duration = args[1]
        elif len(args) > 2:
            raise ValidationError("Usage: snooze [id] [duration]")

        alarm = self._service.snooze_alarm(alarm_id=alarm_id, raw_duration=raw_duration)
        trigger_str = alarm.trigger_at.strftime("%Y-%m-%d %H:%M:%S")
        self._write(
            f"Snoozed alarm #{alarm.id} until {trigger_str} (snooze #{alarm.snooze_count})."
        )

    def _handle_dismiss(self, args: list[str]) -> None:
        if len(args) > 1:
            raise ValidationError("Usage: dismiss [id]")
        alarm_id = parse_alarm_id(args[0]) if args else None
        alarm = self._service.dismiss_alarm(alarm_id=alarm_id)
        self._write(f"Dismissed alarm #{alarm.id}.")
