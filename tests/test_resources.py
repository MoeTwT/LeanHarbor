"""Resource planning uses only local procfs fixtures and never changes host settings."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import resources

GIB = 1 << 30


class Planning(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.proc, self.cg = root / "proc", root / "cg"
        (self.proc / "self").mkdir(parents=True)
        (self.proc / "sys/vm").mkdir(parents=True)
        (self.proc / "self/cgroup").write_text("0::/\n")
        (self.proc / "sys/vm/max_map_count").write_text("65530\n")
        (self.proc / "meminfo").write_text(f"MemAvailable: {32 * GIB // 1024} kB\n")
        self.cg.mkdir()
        (self.cg / "memory.max").write_text("max")
        self.enterContext(patch("resources.os.sched_getaffinity", return_value=set(range(8)), create=True))

    def plan(self, **limits):
        return resources.plan(limits, proc=self.proc, cgroup=self.cg)

    def test_affinity_and_configured_caps(self):
        row = self.plan(lean_num_threads=12, replay_threads=2)
        self.assertEqual((row["build_threads"], row["replay_threads"]), (8, 2))
        self.assertEqual(row["configured_build_threads"], 12)
        self.assertEqual(row["configured_replay_threads"], 2)
        self.assertEqual(row["reasons"], ["cpu_limit"])
        self.assertEqual(row["max_map_count"], 65530)
        self.assertIsNone(row["memory_limit_bytes"])
        self.assertEqual(row, json.loads(json.dumps(row)))
        self.assertEqual(self.plan(lean_num_threads=1, replay_threads=1)["reasons"], [])

    def test_v2_live_headroom_and_scope(self):
        (self.cg / "memory.max").write_text(str(12 * GIB))
        (self.cg / "memory.current").write_text(str(11 * GIB))
        (self.cg / "memory.stat").write_text(
            f"active_file {GIB}\ninactive_anon {GIB}\ninactive_file {8 * GIB}\n")
        limits = {"lean_num_threads": 6, "replay_threads": 4, "strict": True, "targets": "Demo", "timeout_seconds": 300}
        before = limits.copy()
        row = resources.plan(limits, proc=self.proc, cgroup=self.cg)
        self.assertEqual(limits, before)
        self.assertEqual((row["build_threads"], row["replay_threads"]), (4, 2))
        self.assertEqual(row["available_memory_bytes"], 9 * GIB)
        self.assertEqual(row["reasons"], ["memory_limit"])
        self.assertNotIn("strict", row)
        (self.proc / "meminfo").write_text("MemAvailable: 0 kB\n")
        row = self.plan()
        self.assertEqual(row["available_memory_bytes"], 0)
        self.assertEqual((row["build_threads"], row["replay_threads"]), (1, 1))
        self.assertIn("low_memory", row["reasons"])
        self.assertEqual((self.proc / "sys/vm/max_map_count").read_text(), "65530\n")

    def test_nested_v2_uses_parent_pressure_and_quota(self):
        (self.proc / "self/cgroup").write_text("0::/verify\n")
        leaf = self.cg / "verify"
        leaf.mkdir()
        (leaf / "memory.max").write_text(str(16 * GIB))
        (leaf / "memory.current").write_text(str(GIB))
        (leaf / "cpu.max").write_text("max 100000")
        (self.cg / "memory.max").write_text(str(24 * GIB))
        (self.cg / "memory.current").write_text(str(17 * GIB))
        (self.cg / "cpu.max").write_text("250000 100000")
        row = self.plan()
        self.assertEqual(row["memory_limit_bytes"], 16 * GIB)
        self.assertEqual(row["available_memory_bytes"], 7 * GIB)
        self.assertEqual((row["cpu_count"], row["build_threads"], row["replay_threads"]), (2, 2, 1))
        (leaf / "cpu.max").write_text("25000 100000")
        self.assertEqual(self.plan()["cpu_count"], 1)

    def test_hybrid_v1_memory_and_cpu(self):
        (self.proc / "self/cgroup").write_text("2:memory:/v\n3:cpu,cpuacct:/v\n0::/\n")
        mem, cpu = self.cg / "memory/v", self.cg / "cpu,cpuacct/v"
        mem.mkdir(parents=True)
        cpu.mkdir(parents=True)
        (mem / "memory.limit_in_bytes").write_text(str(12 * GIB))
        (mem / "memory.usage_in_bytes").write_text(str(10 * GIB))
        (mem / "memory.stat").write_text(f"inactive_file 0\ntotal_inactive_file {8 * GIB}\n")
        (cpu / "cpu.cfs_quota_us").write_text("300000")
        (cpu / "cpu.cfs_period_us").write_text("100000")
        row = self.plan()
        self.assertEqual(row["available_memory_bytes"], 10 * GIB)
        self.assertEqual((row["cpu_count"], row["build_threads"], row["replay_threads"]), (3, 3, 2))
        (mem / "memory.limit_in_bytes").write_text(str(2**63 - 4096))
        self.assertIsNone(self.plan()["memory_limit_bytes"])

    def test_v2_mount_subtree(self):
        (self.proc / "self/cgroup").write_text("0::/docker/verify\n")
        (self.proc / "self/mountinfo").write_text(
            f"10 9 0:33 /docker/verify {self.cg} rw - cgroup2 cgroup rw\n")
        (self.cg / "memory.max").write_text(str(6 * GIB))
        (self.cg / "memory.current").write_text(str(GIB))
        (self.cg / "cpu.max").write_text("400000 100000")
        row = self.plan()
        self.assertEqual((row["cpu_count"], row["build_threads"], row["replay_threads"]), (4, 2, 1))

    def test_unavailable_or_inconsistent_counters(self):
        (self.proc / "meminfo").unlink()
        (self.proc / "sys/vm/max_map_count").write_text("bad")
        (self.cg / "memory.max").write_text(str(8 * GIB))
        row = self.plan()
        self.assertIsNone(row["max_map_count"])
        self.assertIsNone(row["available_memory_bytes"])
        self.assertIn("memory_unknown", row["reasons"])
        self.assertEqual((row["build_threads"], row["replay_threads"]), (1, 1))
        (self.cg / "memory.current").write_text(str(9 * GIB))
        (self.cg / "memory.stat").write_text(f"inactive_file {18 * GIB}\n")
        self.assertEqual(self.plan()["available_memory_bytes"], 0)
        (self.proc / "self/cgroup").write_text("0::/../../etc\n")
        self.assertIn("memory_unknown", self.plan()["reasons"])
