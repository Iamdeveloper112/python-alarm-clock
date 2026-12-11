# Python CLI Alarm Clock

A thread-safe, event-driven Python CLI alarm clock built exclusively with the Python standard library. Designed with SOLID principles, a `heapq` min-heap scheduler, atomic state transitions, and protocol-based dependency injection for deterministic testing.

---

## Features

- **Multiple Concurrent Alarms**: Schedule any number of alarms simultaneously, including multiple alarms targeting the exact same timestamp (dispatched deterministically in FIFO order).
- **Flexible Time Formats**:
  - Relative durations: `10s`, `5m`, `1h30m`, `+45s`
  - 24-hour wall-clock times: `HH:MM` or `HH:MM:SS` (automatically rolls over to the next day if that time has already passed today)
- **Date-Specific Alarms**: Schedule a future timestamp with `DD-MM-YYYY HH:MM` or `DD-MM-YYYY HH:MM:SS`; invalid calendar dates and past timestamps are rejected.
- **Repeating Audible Alerts**: Platform audio plays in a background thread while an alarm is ringing. If a system audio player is unavailable, the terminal bell repeats; snoozing, dismissing, or shutting down stops playback.
- **Event-Driven Min-Heap Scheduler**: Background worker thread sleeps on a `threading.Condition` until the earliest deadline—no busy-waiting—and wakes immediately when an earlier alarm is scheduled.
- **Full Alarm Lifecycle**: `add`, `list` (`ls`), `cancel`, `delete`, `snooze`, and `dismiss`. `cancel` keeps a cancelled record in the list; `delete` permanently removes it.
- **Thread-Safe In-Memory Storage**: `AlarmStore` guarded by `threading.RLock`, returning defensive copies and performing atomic trigger validation to eliminate cancel/trigger race conditions.
- **Graceful Shutdown**: Handles `quit`/`exit`, `Ctrl+D` (`EOFError`), `Ctrl+C` (`KeyboardInterrupt`), and `SIGTERM` cleanly by signalling and joining the background scheduler thread.

---

## Setup Instructions

### Prerequisites
- Python **3.12+** (tested on Python 3.15.2)
- No third-party packages required (`requirements.txt` documents standard-library-only usage)

### Option 1: Run Directly from Source (Recommended)
```bash
git clone <repo-url>
cd alarm_clock
PYTHONPATH=src python3 -m alarm_clock
```

### Option 2: Editable Install
```bash
pip install --no-build-isolation -e .
alarm-clock
```

---

## Usage Examples

### Available Commands

| Command | Aliases | Arguments | Description |
| :--- | :--- | :--- | :--- |
| `add <time> [label]` | — | `<time>` required, `[label]` optional | Schedule an alarm (`10s`, `1h30m`, `07:30`, `21:15:30`, or quoted `"11-12-2026 15:00"`; supports quoted or unquoted labels) |
| `list` | `ls` | None | Display all alarms sorted by trigger time and ID |
| `cancel <id>` | — | `<id>` required | Cancel a `scheduled` or `snoozed` alarm |
| `delete <id>[, <id> ...]` | — | One or more comma-separated IDs | Permanently remove alarms from scheduling and the list (all-or-nothing) |
| `snooze [id] [duration]` | — | Both optional | Snooze a `ringing` alarm (defaults to sole ringing alarm and `5m`) |
| `dismiss [id]` | — | `[id]` optional | Dismiss a `ringing` alarm (defaults to sole ringing alarm) |
| `help` | `?` | None | Display command help |
| `quit` | `exit` | None | Exit the CLI and shut down the scheduler thread gracefully |

### Sample Interactive Session

```text
CLI Alarm Clock started. Type 'help' for available commands.
alarm> add 5s "Check tea"
Scheduled alarm #1 'Check tea' for 2026-12-11 14:20:05.
alarm> add 07:30 Morning standup
Scheduled alarm #2 'Morning standup' for 2026-12-12 07:30:00 (scheduled for tomorrow).
alarm> add "13-12-2026 09:00" Dentist
Scheduled alarm #3 'Dentist' for 2026-12-13 09:00:00.
alarm> list
ID   STATUS     TRIGGER AT           REMAINING    SNOOZED  LABEL
------------------------------------------------------------------------
1    scheduled  2026-12-11 14:20:05  4s           0        Check tea
2    scheduled  2026-12-12 07:30:00  17h 9m 54s   0        Morning standup
3    scheduled  2026-12-13 09:00:00  1d 18h ...   0        Dentist
alarm>
\a*** ALARM #1 RINGING [2026-12-11 14:20:05] ***
    Label: Check tea
    Action: run 'snooze 1 [duration]' or 'dismiss 1'
    (platform sound repeats until snoozed, dismissed, or shutdown)
alarm> snooze 10s
Snoozed alarm #1 until 2026-12-11 14:20:16 (snooze #1).
alarm> dismiss
Dismissed alarm #1.
alarm> cancel 2
Cancelled alarm #2.
alarm> delete 2, 3
Deleted alarms #2, #3.
alarm> quit
Goodbye.
```

> **Note on `snooze` arguments:** If one argument is provided, numeric ASCII IDs (e.g. `snooze 1`) select the alarm with the default `5m` duration, whereas duration strings (e.g. `snooze 10s`) snooze the sole ringing alarm for that duration. When multiple alarms are ringing concurrently, an explicit `<id>` is required.

---

## Tech Stack

| Layer | Technology / Module | Purpose |
| :--- | :--- | :--- |
| Language | Python 3.12+ | Modern typing, `slots=True` dataclasses, zero external runtime deps |
| Scheduling | `heapq`, `itertools.count` | $O(\log n)$ priority queue with deterministic FIFO tie-breaking |
| Concurrency | `threading.Thread`, `Condition`, `RLock` | Event-driven worker loop, synchronized store, and shared stdout locking |
| Audio | `winsound`, `afplay`, `paplay`/`aplay` | Native/system-player audio with repeating terminal-bell fallback; no Python audio dependency |
| Parsing & CLI | `shlex`, `re`, `datetime`, `signal` | Quoted label tokenization, date/calendar validation, `SIGTERM` handling |
| Testing | `unittest` | Zero-dependency unit and multithreaded integration tests |

---

## Low-Level Design (LLD)

### Package Layout

```text
src/alarm_clock/
├── __init__.py        # Public package exports
├── __main__.py        # Composition root (build_cli) and SIGTERM/main entrypoint
├── cli.py             # AlarmCLI REPL, shlex parsing, and table formatting
├── clock.py           # Clock Protocol and SystemClock
├── exceptions.py      # AlarmClockError -> ValidationError, AlarmNotFoundError, InvalidStateError
├── models.py          # Alarm dataclass and AlarmStatus enum
├── notifier.py        # Notifier Protocol and ConsoleNotifier
├── parser.py          # parse_duration, parse_alarm_time, parse_alarm_id
├── scheduler.py       # AlarmScheduler (min-heap + Condition worker thread)
├── service.py         # AlarmService facade
└── store.py           # AlarmStore thread-safe in-memory repository
```

### Component Responsibilities
- **`AlarmCLI`** (`cli.py`): Reads user lines via `input_fn`, tokenizes commands with `shlex.split`, converts domain exceptions into clean `Error: ...` messages, and ensures `service.shutdown()` executes in a `finally` block. Shares an `RLock` with `ConsoleNotifier` so prompt/table writes never interleave with background alarm alerts.
- **`AlarmService`** (`service.py`): Orchestrates parsing, storage, and scheduling. Resolves omitted alarm IDs on `snooze_alarm`/`dismiss_alarm` when exactly one alarm is `RINGING`.
- **`AlarmStore`** (`store.py`): Single source of truth protected by `threading.RLock`. Generates sequential integer IDs (`1, 2, ...`), returns defensive copies (`dataclasses.replace`), and provides atomic trigger validation and permanent deletion.
- **`AlarmScheduler`** (`scheduler.py`): Maintains a min-heap of `(trigger_at, seq, alarm_id)` entries guarded by a `threading.Condition`. Releases `_condition` before calling `AlarmStore` or `Notifier`; a separate dispatch lock serializes trigger notifications against permanent deletion. Deleted alarms leave lazy heap entries that are discarded when due.
- **`parse_alarm_time`** (`parser.py`): Supports relative durations, daily wall-clock times, and quoted future timestamps in `DD-MM-YYYY HH:MM[:SS]`; `datetime` validation rejects impossible dates (including invalid leap days) and past absolute timestamps.
- **`Clock` & `Notifier`** (`clock.py`, `notifier.py`): `typing.Protocol` interfaces enable instantaneous deterministic unit tests alongside real-time integration tests. `ConsoleNotifier` starts one daemon playback thread per ringing alarm, uses platform audio when available, and stops its player on snooze, dismiss, or scheduler shutdown.

---

## Architecture Diagrams

### Class Diagram

```mermaid
classDiagram
    class AlarmStatus {
        <<enumeration>>
        SCHEDULED
        RINGING
        SNOOZED
        DISMISSED
        CANCELLED
        +is_active() bool
    }

    class Alarm {
        +int id
        +datetime trigger_at
        +str label
        +AlarmStatus status
        +datetime created_at
        +int snooze_count
    }

    class Clock {
        <<protocol>>
        +now() datetime
    }

    class SystemClock {
        +now() datetime
    }

    class Notifier {
        <<protocol>>
        +notify(alarm: Alarm) None
    }

    class ConsoleNotifier {
        -TextIO _stream
        -bool _bell
        -str _prompt
        -RLock _lock
        +notify(alarm: Alarm) None
        +stop_alarm(alarm_id) None
        +shutdown() None
    }

    class AlarmStore {
        -RLock _lock
        -dict~int, Alarm~ _alarms
        -count _id_counter
        +create(trigger_at, label, created_at) Alarm
        +get(alarm_id) Alarm
        +list_all() list~Alarm~
        +list_ringing() list~Alarm~
        +cancel(alarm_id) Alarm
        +delete(alarm_id) Alarm
        +delete_many(alarm_ids) list~Alarm~
        +snooze(alarm_id, new_trigger_at) Alarm
        +dismiss(alarm_id) Alarm
        +mark_ringing_if_due(alarm_id, expected_trigger_at) Alarm
    }

    class AlarmScheduler {
        -list _heap
        -Condition _condition
        -RLock _dispatch_lock
        -bool _stopped
        -Thread _thread
        -float _max_wait_seconds
        +start() None
        +stop(timeout) bool
        +stop_alarm(alarm_id) None
        +schedule(alarm: Alarm) None
        +delete_alarm(alarm_id) Alarm
        +delete_alarms(alarm_ids) list~Alarm~
        +process_due() list~Alarm~
    }

    class AlarmService {
        -timedelta _default_snooze
        +start() None
        +shutdown(timeout) bool
        +add_alarm(raw_time, label) tuple~Alarm, bool~
        +list_alarms() list~Alarm~
        +cancel_alarm(alarm_id) Alarm
        +delete_alarm(alarm_id) Alarm
        +delete_alarms(alarm_ids) list~Alarm~
        +snooze_alarm(alarm_id, raw_duration) Alarm
        +dismiss_alarm(alarm_id) Alarm
    }

    class AlarmCLI {
        -RLock _output_lock
        +run() None
        +execute_line(raw_line) bool
    }

    Alarm --> AlarmStatus
    SystemClock ..|> Clock
    ConsoleNotifier ..|> Notifier
    AlarmStore o-- Alarm
    AlarmScheduler --> AlarmStore
    AlarmScheduler --> Notifier
    AlarmScheduler --> Clock
    AlarmService --> AlarmStore
    AlarmService --> AlarmScheduler
    AlarmService --> Clock
    AlarmCLI --> AlarmService
```

### Sequence Diagram (Schedule, Early Wakeup, Trigger & Race Guard)

```mermaid
sequenceDiagram
    actor User
    participant CLI as AlarmCLI
    participant Svc as AlarmService
    participant Store as AlarmStore
    participant Sched as AlarmScheduler
    participant Notif as ConsoleNotifier

    User->>CLI: add 5s "Check tea"
    CLI->>Svc: add_alarm("5s", "Check tea")
    Svc->>Store: create(trigger_at, "Check tea", now)
    Store-->>Svc: Alarm(#1, SCHEDULED)
    Svc->>Sched: schedule(Alarm #1)
    Note over Sched: Lock _condition -> heappush -> notify_all()
    Svc-->>CLI: Alarm(#1), rolled=false
    CLI-->>User: Scheduled alarm #1 'Check tea'...

    Note over Sched: Worker wakes -> wait(timeout=min(remaining, 30s))
    Note over Sched: Deadline reached -> pop (#1, trigger_at) & release _condition
    Sched->>Store: mark_ringing_if_due(1, trigger_at)
    alt Still active & trigger_at matches
        Store-->>Sched: Alarm(#1, RINGING)
        Sched->>Notif: notify(Alarm #1)
        Notif-->>User: *** ALARM #1 RINGING *** + repeating platform sound
        Note over Notif: Playback runs outside the scheduler and output locks
    else Cancelled or Snoozed concurrently
        Store-->>Sched: None (stale heap entry discarded)
    end
    User->>CLI: snooze 1
    CLI->>Svc: snooze_alarm(1)
    Svc->>Store: snooze(1, new_trigger_at)
    Svc->>Sched: stop_alarm(1), schedule(snoozed alarm)
    Note over Notif: Stop event ends audio process or terminal-bell loop
```

### State Diagram

```mermaid
stateDiagram-v2
    [*] --> SCHEDULED : create()
    SCHEDULED --> CANCELLED : cancel()
    SCHEDULED --> RINGING : mark_ringing_if_due()
    SCHEDULED --> [*] : delete()

    RINGING --> SNOOZED : snooze()
    RINGING --> DISMISSED : dismiss()
    RINGING --> [*] : delete()

    SNOOZED --> CANCELLED : cancel()
    SNOOZED --> RINGING : mark_ringing_if_due()
    SNOOZED --> [*] : delete()

    CANCELLED --> [*] : delete()
    DISMISSED --> [*] : delete()
```

---

## Key Design Decisions & Trade-Offs

1. **Min-Heap with Lazy Deletion (`AlarmScheduler`)**
   - *Decision*: Push `(trigger_at, seq, alarm_id)` onto `heapq` and validate popped items atomically in `AlarmStore.mark_ringing_if_due` instead of deleting arbitrary elements from the heap on `cancel`/`delete`/`snooze`.
   - *Trade-off*: Keeps cancellation/deletion $O(1)$ in the store and scheduling $O(\log n)$, avoiding $O(n)$ `list.remove` + `heapify` rebuilds, at the minor cost of retaining stale heap entries until their original `trigger_at` passes.
2. **Deadlock-Free Lock Separation & Shared Output Lock**
   - *Decision*: `AlarmScheduler` pops due candidates under `_condition`, releases `_condition`, and only then dispatches under a separate lock; `AlarmCLI` and `ConsoleNotifier` share a single output `RLock` in `build_cli()`.
   - *Trade-off*: The dispatch lock lets permanent deletion serialize against an in-flight trigger, while `schedule()` remains independent of stdout writes and console output remains non-interleaved.
3. **Wall-Clock Scheduling with Bounded `Condition.wait`**
   - *Decision*: Alarms store timezone-aware local `datetime` values, and `Condition.wait` caps individual sleep intervals at `30.0` seconds.
   - *Trade-off*: Waking once every 30s when an alarm is far in the future uses negligible CPU while allowing the scheduler to notice forward wall-clock jumps (laptop sleep/wake or NTP adjustments) promptly, unlike an unbounded sleep or pure `time.monotonic()` offset.
4. **Sequential Integer IDs**
   - *Decision*: Use `1, 2, 3...` via `itertools.count(1)` instead of UUIDs.
   - *Trade-off*: Assumes single-process in-memory execution (no distributed ID collision requirements) in favor of vastly cleaner CLI ergonomics (`cancel 1`, `snooze 2`).

---

## Testing

The test suite uses `unittest` with zero external dependencies and covers parser validation, platform-audio fallback and cancellation, CLI workflows, storage concurrency, and scheduler behavior:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

| Test File | Scope |
| :--- | :--- |
| [tests/test_parser.py](file:///Users/apple/projects/alarm_clock/tests/test_parser.py) | Duration parsing, 24h wall-clock parsing, midnight rollover, invalid formats, ASCII ID validation |
| [tests/test_store.py](file:///Users/apple/projects/alarm_clock/tests/test_store.py) | Defensive copies, chronological ordering, lifecycle state guards, atomic deletion, multi-threaded contention |
| [tests/test_scheduler.py](file:///Users/apple/projects/alarm_clock/tests/test_scheduler.py) | FIFO tie-breaking, lazy cancel/snooze/delete tombstone filtering, dispatch/delete synchronization, notifier fault isolation, real-thread early wakeup & shutdown |
| [tests/test_notifier.py](file:///Users/apple/projects/alarm_clock/tests/test_notifier.py) | Repeating terminal-bell fallback, per-alarm stop, and shutdown of playback |
| [tests/test_service.py](file:///Users/apple/projects/alarm_clock/tests/test_service.py) | End-to-end add/trigger/snooze/dismiss/delete flows and multi-ringing ambiguity validation |
| [tests/test_cli.py](file:///Users/apple/projects/alarm_clock/tests/test_cli.py) | Quoted/unquoted commands, single/multiple delete and list behavior, `snooze` variants, error handling, `EOFError`, `KeyboardInterrupt` |

---

## Limitations & Future Improvements

- **Ephemeral In-Memory Storage**: Alarms are lost when the process exits (by design; no database or disk persistence).
- **Platform Audio Availability**: Audible playback uses native or system audio tools where available. If unavailable, it falls back to the terminal bell (`\a`), whose sound depends on terminal emulator settings.
- **Standard `input()` Prompt Redraw**: Because `AlarmCLI` uses blocking `input()` without `curses` or `readline` buffer manipulation, a background alarm banner prints a fresh `alarm> ` prompt underneath; any half-typed text on the previous line remains valid in stdin's line buffer even though it isn't re-echoed.
- **Tombstone Retention**: Repeatedly creating and cancelling millions of far-future alarms in one long-lived process would keep tombstones in `_heap` until their scheduled time; adding a simple tombstone-ratio compaction threshold would bound memory if needed at larger scale.
