"""Branch scheduling must never silently ignore an unavailable resource threshold."""
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from scheduling import DEFAULTS, HostResources, decide, normalize


def utc(hour, minute=0):
    return datetime(2026, 12, 26, hour, minute, tzinfo=timezone.utc)


class SchedulingTests(unittest.TestCase):
    def test_legacy_branch_unchanged(self):
        counters = Mock()
        self.assertEqual(normalize({"repo": "Test/Proofs"}), DEFAULTS)
        decision = decide({}, resources=counters)
        self.assertTrue(decision["allowed"])
        self.assertEqual(decision["reason"], "ready")
        self.assertIsNone(decision["lean_num_threads"])
        self.assertIsNone(decision["replay_threads"])
        self.assertEqual(counters.mock_calls, [])

    def test_invalid_schedule_rejected_and_never_admitted(self):
        for option in (
            dict(schedule_start="09:00"), dict(schedule_end="20:00"),
            dict(schedule_start="00:00", schedule_end="00:00"),
            dict(schedule_start="09:00", schedule_end="24:00"),
            dict(schedule_start="09:60", schedule_end="10:00"),
            dict(schedule_start="8:00", schedule_end="10:00"),
            dict(schedule_timezone="Mars/NotReal"), dict(schedule_timezone=""),
            dict(schedule_timezone="../etc/passwd"), dict(schedule_timezone="/etc/passwd"),
            dict(day_build_threads="65"), dict(night_replay_threads="0"),
            dict(day_replay_threads=2), dict(night_build_threads="３"),
            dict(max_cpu_percent="101"), dict(max_cpu_percent="0"), dict(min_memory_mib="-5"),
            dict(min_memory_mib="1048577"), dict(schedule_start=None),
        ):
            with self.subTest(option=option):
                with self.assertRaises(ValueError):
                    normalize(option)
                self.assertEqual(decide(option)["reason"], "invalid")
                self.assertFalse(decide(option)["allowed"])

    def test_time_window_edges_and_monitoring_cost(self):
        settings = dict(schedule_start="08:15", schedule_end="17:45", max_cpu_percent="80")
        counters = Mock()
        counters.cpu.return_value = 65
        for now in (utc(8, 14), utc(17, 45)):
            self.assertEqual(decide(settings, now=now, resources=counters)["reason"], "window")
        self.assertEqual(counters.mock_calls, [])
        for now in (utc(8, 15), utc(17, 44)):
            self.assertTrue(decide(settings, now=now, resources=counters)["allowed"])

    def test_overnight_window_uses_branch_zone(self):
        settings = dict(schedule_start="22:00", schedule_end="01:30", schedule_timezone="Asia/Taipei")
        self.assertFalse(decide(settings, now=utc(13, 59))["allowed"])
        for now in (utc(14), utc(16), utc(17, 29)):
            self.assertTrue(decide(settings, now=now)["allowed"])
        end = decide(settings, now=utc(17, 30))
        self.assertEqual(end["local_time"], "01:30")
        self.assertFalse(end["allowed"])

    def test_repeated_local_time_on_dst_change(self):
        settings = dict(schedule_start="01:15", schedule_end="01:45", schedule_timezone="America/New_York")
        for hour in (5, 6):
            now = datetime(2026, 11, 1, hour, 30, tzinfo=timezone.utc)
            self.assertTrue(decide(settings, now=now)["allowed"])

    def test_thread_overrides_are_independent_of_window(self):
        settings = dict(day_build_threads="02", night_build_threads="4", night_replay_threads="1")
        self.assertEqual(normalize(settings)["day_build_threads"], "2")
        for now in (utc(8), utc(19, 59)):
            day = decide(settings, now=now)
            self.assertEqual(day["period"], "day")
            self.assertEqual(day["lean_num_threads"], 2)
            self.assertIsNone(day["replay_threads"])
        for now in (utc(20), utc(7, 59)):
            night = decide(settings, now=now)
            self.assertEqual(night["period"], "night")
            self.assertEqual(night["lean_num_threads"], 4)
            self.assertEqual(night["replay_threads"], 1)


class ResourceTests(unittest.TestCase):
    def setUp(self):
        self.proc = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.stat = self.proc / "stat"
        self.mem = self.proc / "meminfo"
        self.now = 0
        self.host = HostResources(proc=self.proc, clock=lambda: self.now)

    def check(self, **opts):
        return decide(opts, now=utc(9), resources=self.host)

    def test_memory_available_not_free_and_exact_mib_boundary(self):
        for data in ("", "MemFree: 2097152 kB", "MemAvailable: 2097152 MB",
                     "MemAvailable: 123", "MemAvailable: -1 kB"):
            self.mem.write_text(data)
            self.assertEqual(self.check(min_memory_mib="2048")["reason"], "memory_unknown")
        self.mem.write_text("MemFree: 1 kB\nMemAvailable: 2097151 kB\n")
        low = self.check(min_memory_mib="2048")
        self.assertEqual(low["reason"], "memory")
        self.assertEqual(low["available_memory_bytes"], (2 << 30) - 1024)
        self.mem.write_text("MemFree: 1 kB\nMemAvailable: 2097152 kB\n")
        self.assertTrue(self.check(min_memory_mib="2048")["allowed"])

    def test_nonblocking_cpu_readings_and_shared_snapshot(self):
        self.stat.write_text("cpu 100 0 0 50 0 0 0 0 0 0\ncpu0 200 0 0 200 0 0 0 0\n")
        self.assertEqual(self.check(max_cpu_percent="80")["reason"], "cpu_unknown")
        self.now = 2
        # Guest ticks are included in user time. Idle and IO wait count as idle.
        self.stat.write_text("cpu 180 0 0 60 10 0 0 0 20 0\n")
        result = self.check(max_cpu_percent="75")
        self.assertEqual(result["cpu_percent"], 80)
        self.assertEqual(result["reason"], "cpu")
        self.assertFalse(result["allowed"])
        self.assertTrue(self.check(max_cpu_percent="80")["allowed"])
        self.assertEqual(self.check(max_cpu_percent="80", min_memory_mib="128")["reason"],
                         "memory_unknown")
        self.now = 4
        self.stat.write_text("cpu 200 0 0 140 10 0 0 0\n")
        self.assertTrue(self.check(max_cpu_percent="75")["allowed"])

    def test_counter_reset_old_or_invalid_samples(self):
        self.assertEqual(self.check(max_cpu_percent="70")["reason"], "cpu_unknown")
        for now, line in ((1, "cpu 100 0 0 100 0 0 0 0"), (33, "cpu 110 0 0 200 0 0 0 0"),
                          (35, "cpu 1 0 0 1 0 0 0 0"), (37, "cpu 1 0 0 1 0 0 0 0"),
                          (39, "cpu 1 2"), (41, "cpu 1 0 0 xx 0 0 0 0"),
                          (43, "cpu0 10 0 0 100 0 0 0 0")):
            self.now = now
            self.stat.write_text(line)
            self.assertEqual(self.check(max_cpu_percent="70")["reason"], "cpu_unknown")
