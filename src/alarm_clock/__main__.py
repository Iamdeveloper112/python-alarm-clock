"""Module entrypoint for `python -m alarm_clock`."""

from __future__ import annotations

import signal
import threading
from types import FrameType

from alarm_clock.cli import AlarmCLI
from alarm_clock.clock import SystemClock
from alarm_clock.notifier import ConsoleNotifier
from alarm_clock.scheduler import AlarmScheduler
from alarm_clock.service import AlarmService
from alarm_clock.store import AlarmStore


def _register_sigterm_handler() -> None:
    if threading.current_thread() is not threading.main_thread():
        return

    def _handle_sigterm(_signum: int, _frame: FrameType | None) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _handle_sigterm)


def build_cli() -> AlarmCLI:
    """Wire application components and return an AlarmCLI instance."""
    prompt = "alarm> "
    output_lock = threading.RLock()
    clock = SystemClock()
    store = AlarmStore()
    notifier = ConsoleNotifier(prompt=prompt, lock=output_lock)
    scheduler = AlarmScheduler(store=store, notifier=notifier, clock=clock)
    service = AlarmService(store=store, scheduler=scheduler, clock=clock)
    return AlarmCLI(service=service, prompt=prompt, output_lock=output_lock)


def main() -> int:
    """Run the interactive CLI alarm clock."""
    _register_sigterm_handler()
    cli = build_cli()
    cli.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
