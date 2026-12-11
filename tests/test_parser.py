"""Unit tests for time, duration, and ID parsing."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from alarm_clock.exceptions import ValidationError
from alarm_clock.parser import parse_alarm_id, parse_alarm_time, parse_duration


class TestParser(unittest.TestCase):
    def setUp(self) -> None:
        self.tz = timezone(timedelta(hours=5, minutes=30))
        self.now = datetime(2026, 12, 11, 14, 0, 0, tzinfo=self.tz)

    def test_parse_duration_valid(self) -> None:
        self.assertEqual(parse_duration("10s"), timedelta(seconds=10))
        self.assertEqual(parse_duration("5m"), timedelta(minutes=5))
        self.assertEqual(parse_duration("2h"), timedelta(hours=2))
        self.assertEqual(parse_duration("1h30m15s"), timedelta(hours=1, minutes=30, seconds=15))
        self.assertEqual(parse_duration("+45s"), timedelta(seconds=45))
        self.assertEqual(parse_duration(" 1H5M "), timedelta(hours=1, minutes=5))

    def test_parse_duration_invalid(self) -> None:
        for bad in ("", "   ", "0s", "0h0m", "-5m", "10", "abc", "5d"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    parse_duration(bad)

    def test_parse_alarm_time_relative(self) -> None:
        target, rolled = parse_alarm_time("2m30s", self.now)
        self.assertEqual(target, self.now + timedelta(minutes=2, seconds=30))
        self.assertFalse(rolled)

    def test_parse_alarm_time_wall_clock_today(self) -> None:
        target, rolled = parse_alarm_time("16:45", self.now)
        self.assertEqual(target, datetime(2026, 12, 11, 16, 45, 0, tzinfo=self.tz))
        self.assertFalse(rolled)

        target_sec, rolled_sec = parse_alarm_time("14:00:01", self.now)
        self.assertEqual(target_sec, datetime(2026, 12, 11, 14, 0, 1, tzinfo=self.tz))
        self.assertFalse(rolled_sec)

    def test_parse_alarm_time_wall_clock_rolls_to_tomorrow(self) -> None:
        # Past time today -> tomorrow
        target_past, rolled_past = parse_alarm_time("07:30", self.now)
        self.assertEqual(target_past, datetime(2026, 12, 12, 7, 30, 0, tzinfo=self.tz))
        self.assertTrue(rolled_past)

        # Exact current second -> tomorrow
        target_eq, rolled_eq = parse_alarm_time("14:00:00", self.now)
        self.assertEqual(target_eq, datetime(2026, 12, 12, 14, 0, 0, tzinfo=self.tz))
        self.assertTrue(rolled_eq)

    def test_parse_alarm_time_date_specific(self) -> None:
        target, rolled = parse_alarm_time("12-12-2026 16:45", self.now)
        self.assertEqual(target, datetime(2026, 12, 12, 16, 45, tzinfo=self.tz))
        self.assertFalse(rolled)

        target_with_seconds, rolled_with_seconds = parse_alarm_time(
            "29-02-2028 08:09:10", self.now
        )
        self.assertEqual(
            target_with_seconds,
            datetime(2028, 2, 29, 8, 9, 10, tzinfo=self.tz),
        )
        self.assertFalse(rolled_with_seconds)

    def test_parse_alarm_time_date_specific_rejects_invalid_or_past(self) -> None:
        for bad in (
            "29-02-2027 08:00",
            "31-04-2027 08:00",
            "12-13-2027 08:00",
            "11-12-2026 14:00",
            "11-12-2026 13:59:59",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    parse_alarm_time(bad, self.now)

    def test_parse_alarm_time_invalid(self) -> None:
        for bad in ("", "25:00", "12:60", "12:30:99", "tomorrow", "0s"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    parse_alarm_time(bad, self.now)

        with self.assertRaisesRegex(ValidationError, "greater than zero"):
            parse_alarm_time("0s", self.now)

    def test_parse_alarm_id(self) -> None:
        self.assertEqual(parse_alarm_id("1"), 1)
        self.assertEqual(parse_alarm_id(" 42 "), 42)
        for bad in ("", "0", "-1", "abc", "1.5", "²"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    parse_alarm_id(bad)


if __name__ == "__main__":
    unittest.main()
