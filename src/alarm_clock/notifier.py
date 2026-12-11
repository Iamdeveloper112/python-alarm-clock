"""Notification abstractions and console implementation for triggered alarms."""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Protocol, TextIO

from alarm_clock.models import Alarm


class Notifier(Protocol):
    """Protocol for delivering alarm notifications."""

    def notify(self, alarm: Alarm) -> None:
        """Deliver a notification when an alarm enters the RINGING state."""
        ...


class ConsoleNotifier:
    """Thread-safe terminal notifier with repeating platform audio playback."""

    _REPEAT_INTERVAL_SECONDS = 1.0
    _AUDIO_POLL_SECONDS = 0.1

    def __init__(
        self,
        stream: TextIO | None = None,
        *,
        bell: bool = True,
        prompt: str | None = "alarm> ",
        lock: threading.RLock | None = None,
    ) -> None:
        self._stream = stream if stream is not None else sys.stdout
        self._bell = bell
        self._prompt = prompt
        self._lock = lock if lock is not None else threading.RLock()
        self._players_lock = threading.Lock()
        self._players: dict[int, tuple[threading.Event, threading.Thread]] = {}

    def notify(self, alarm: Alarm) -> None:
        """Print an alert and start non-blocking, repeating alarm playback."""
        trigger_str = alarm.trigger_at.strftime("%Y-%m-%d %H:%M:%S")
        label = alarm.label or "(no label)"
        bell_char = "\a" if self._bell else ""
        lines = [
            "",
            f"{bell_char}*** ALARM #{alarm.id} RINGING [{trigger_str}] ***",
            f"    Label: {label}",
            f"    Action: run 'snooze {alarm.id} [duration]' or 'dismiss {alarm.id}'",
        ]
        payload = "\n".join(lines) + "\n"
        if self._prompt:
            payload += self._prompt

        with self._lock:
            self._stream.write(payload)
            self._stream.flush()
        self._start_playback(alarm.id)

    def _start_playback(self, alarm_id: int) -> None:
        with self._players_lock:
            if alarm_id in self._players:
                return
            stop_event = threading.Event()
            thread = threading.Thread(
                target=self._playback_loop,
                args=(alarm_id, stop_event),
                name=f"alarm-audio-{alarm_id}",
                daemon=True,
            )
            self._players[alarm_id] = (stop_event, thread)
            thread.start()

    def _playback_loop(self, alarm_id: int, stop_event: threading.Event) -> None:
        try:
            while not stop_event.is_set():
                played = _play_platform_sound(stop_event)
                if stop_event.is_set():
                    break
                if not played and self._bell:
                    with self._lock:
                        if not stop_event.is_set():
                            self._stream.write("\a")
                            self._stream.flush()
                stop_event.wait(self._REPEAT_INTERVAL_SECONDS)
        finally:
            with self._players_lock:
                player = self._players.get(alarm_id)
                if player is not None and player[0] is stop_event:
                    del self._players[alarm_id]

    def stop_alarm(self, alarm_id: int) -> None:
        """Stop playback for one alarm without waiting on the terminal thread."""
        with self._players_lock:
            player = self._players.pop(alarm_id, None)
        if player is not None:
            player[0].set()

    def shutdown(self) -> None:
        """Stop playback for every currently ringing alarm."""
        with self._players_lock:
            players = list(self._players.values())
            self._players.clear()
        for stop_event, _thread in players:
            stop_event.set()
        for _stop_event, thread in players:
            thread.join(timeout=1.0)


def _play_platform_sound(stop_event: threading.Event) -> bool:
    """Play one tone with an available system audio player; return success."""
    if sys.platform == "win32":
        try:
            import winsound

            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except (ImportError, OSError, RuntimeError):
            return False
        return True

    if sys.platform == "darwin":
        player = shutil.which("afplay")
        sound_path = Path("/System/Library/Sounds/Glass.aiff")
        candidates = [(player, sound_path)] if player and sound_path.is_file() else []
    elif sys.platform.startswith("linux"):
        candidates = []
        for command, sound_path in (
            ("paplay", Path("/usr/share/sounds/alsa/Front_Center.wav")),
            ("paplay", Path("/usr/share/sounds/freedesktop/stereo/alarm-clock-elapsed.oga")),
            ("aplay", Path("/usr/share/sounds/alsa/Front_Center.wav")),
        ):
            player = shutil.which(command)
            if player and sound_path.is_file():
                candidates.append((player, sound_path))
    else:
        candidates = []

    if not candidates:
        return False

    player, sound_path = candidates[0]
    try:
        process = subprocess.Popen(
            [player, str(sound_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return False

    while process.poll() is None:
        if stop_event.wait(ConsoleNotifier._AUDIO_POLL_SECONDS):
            try:
                process.terminate()
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            return True
    return process.returncode == 0
