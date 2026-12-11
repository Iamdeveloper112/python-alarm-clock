"""Min-heap, condition-variable-driven background alarm scheduler."""

from __future__ import annotations

import heapq
import itertools
import sys
import threading
from datetime import datetime

from alarm_clock.clock import Clock
from alarm_clock.models import Alarm, AlarmStatus
from alarm_clock.notifier import Notifier
from alarm_clock.store import AlarmStore

HeapEntry = tuple[datetime, int, int]


class AlarmScheduler:
    """Schedules and triggers alarms using a min-heap and a single worker thread.

    Uses lazy deletion (tombstone validation against AlarmStore) so cancellations
    and snoozes avoid O(n) heap rebuilds.
    """

    def __init__(
        self,
        store: AlarmStore,
        notifier: Notifier,
        clock: Clock,
        *,
        max_wait_seconds: float = 30.0,
    ) -> None:
        if max_wait_seconds <= 0:
            raise ValueError("max_wait_seconds must be positive.")
        self._store = store
        self._notifier = notifier
        self._clock = clock
        self._max_wait_seconds = max_wait_seconds

        self._heap: list[HeapEntry] = []
        self._seq = itertools.count()
        self._condition = threading.Condition()
        self._dispatch_lock = threading.RLock()
        self._stopped = False
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        """Return True if the background scheduler thread is currently alive."""
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Start the background scheduler worker thread (idempotent)."""
        with self._condition:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stopped = False
            self._thread = threading.Thread(
                target=self._run_loop,
                name="alarm-scheduler",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout: float = 2.0) -> bool:
        """Signal the worker thread to stop and wait up to `timeout` seconds."""
        with self._condition:
            self._stopped = True
            self._condition.notify_all()
            thread = self._thread

        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
            stopped = not thread.is_alive()
        else:
            stopped = True
        shutdown_notifier = getattr(self._notifier, "shutdown", None)
        if callable(shutdown_notifier):
            shutdown_notifier()
        return stopped

    def stop_alarm(self, alarm_id: int) -> None:
        """Stop optional notifier playback for a ringing alarm."""
        stop_alarm = getattr(self._notifier, "stop_alarm", None)
        if callable(stop_alarm):
            stop_alarm(alarm_id)

    def delete_alarm(self, alarm_id: int) -> Alarm:
        """Delete an alarm without racing its transition into RINGING."""
        return self.delete_alarms([alarm_id])[0]

    def delete_alarms(self, alarm_ids: list[int]) -> list[Alarm]:
        """Delete alarms without racing their transition into RINGING."""
        with self._dispatch_lock:
            alarms = self._store.delete_many(alarm_ids)
            for alarm in alarms:
                self.stop_alarm(alarm.id)
            return alarms

    def schedule(self, alarm: Alarm) -> None:
        """Push an alarm onto the min-heap and wake the scheduler thread."""
        with self._condition:
            heapq.heappush(self._heap, (alarm.trigger_at, next(self._seq), alarm.id))
            self._condition.notify_all()

    def process_due(self) -> list[Alarm]:
        """Pop and dispatch all currently due alarms; returns alarms that rang."""
        with self._condition:
            due_candidates = self._pop_due_locked(self._clock.now())
        return self._dispatch_candidates(due_candidates)

    def _pop_due_locked(self, now: datetime) -> list[tuple[datetime, int]]:
        """Pop all heap entries whose trigger_at <= now. Caller must hold _condition."""
        due: list[tuple[datetime, int]] = []
        while self._heap and self._heap[0][0] <= now:
            trigger_at, _seq, alarm_id = heapq.heappop(self._heap)
            due.append((trigger_at, alarm_id))
        return due

    def _dispatch_candidates(
        self, candidates: list[tuple[datetime, int]]
    ) -> list[Alarm]:
        """Validate candidates against AlarmStore and notify without holding _condition."""
        triggered: list[Alarm] = []
        for expected_trigger_at, alarm_id in candidates:
            with self._dispatch_lock:
                alarm = self._store.mark_ringing_if_due(alarm_id, expected_trigger_at)
                if alarm is None:
                    continue
                triggered.append(alarm)
                try:
                    self._notifier.notify(alarm)
                except Exception as exc:
                    print(
                        f"Notifier error for alarm #{alarm.id}: {exc}",
                        file=sys.stderr,
                    )
                if self._store.get(alarm.id).status != AlarmStatus.RINGING:
                    self.stop_alarm(alarm.id)
        return triggered

    def _run_loop(self) -> None:
        """Worker loop waiting efficiently until the earliest alarm or shutdown."""
        while True:
            due_candidates: list[tuple[datetime, int]] = []
            with self._condition:
                if self._stopped:
                    return

                now = self._clock.now()
                due_candidates = self._pop_due_locked(now)

                if not due_candidates:
                    if not self._heap:
                        self._condition.wait()
                    else:
                        remaining = (self._heap[0][0] - now).total_seconds()
                        if remaining > 0:
                            self._condition.wait(
                                timeout=min(remaining, self._max_wait_seconds)
                            )
                    continue

            self._dispatch_candidates(due_candidates)
