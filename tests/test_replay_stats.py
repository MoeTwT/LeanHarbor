import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from replay_stats import ReplayStats


class TestReplayStats(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.proc, self.group = root / "proc", root / "cgroup"
        (self.proc / "self").mkdir(parents=True)
        self.group.mkdir()
        self.now = 0

    def monitor(self):
        return ReplayStats(42, proc=self.proc, cgroup=self.group, clock=lambda: self.now)

    def process(self, pid, *, name="leanchecker", group=42, elapsed=0,
                start=1, state="R", rss=100, peak=140):
        path = self.proc / str(pid)
        path.mkdir(exist_ok=True)
        fields = ["0"] * 22
        fields[0] = state
        fields[2] = str(group)
        fields[11] = str(elapsed * os.sysconf("SC_CLK_TCK"))
        fields[12] = "42"
        fields[19] = str(start)
        fields[21] = "3"
        (path / "stat").write_text(f"{pid} ({name}) " + " ".join(fields))
        (path / "status").write_text(f"VmHWM:\t{peak} kB\nVmRSS:\t{rss} kB\n")
        return path

    def test_inspector_maps_are_per_process(self):
        (self.proc / "sys/vm").mkdir(parents=True)
        (self.proc / "sys/vm/max_map_count").write_text("65530\n")
        for pid, n in [(43, 20), (44, 30), (45, 50)]:
            (self.process(pid, name="lean", group=42 if pid != 45 else 90) / "maps").write_bytes(b"VMA\n" * n)
        (self.process(47, name="lh-inspect") / "maps").write_bytes(b"VMA\n" * 22)
        (self.process(46) / "maps").write_bytes(b"VMA\n" * 60)
        monitor = ReplayStats(42, proc=self.proc, cgroup=self.group, inspector=True)
        row = monitor.sample()
        self.assertEqual((row["map_count"], row["max_map_count"]), (30, 65530))
        (self.proc / "44/maps").unlink()
        row = monitor.sample()
        self.assertEqual((row["map_count"], row["peak_map_count"]), (22, 30))

    def test_group_cpu_peak_and_exit(self):
        self.process(42, name="lake")
        self.process(43, group=90)
        self.process(44, name="helper ) test")
        self.process(45, state="Z")
        monitor = self.monitor()
        self.assertIsNone(monitor.sample()["sampled_at"])
        self.process(46)
        event = monitor.sample()
        self.assertIsNotNone(event["sampled_at"])
        self.assertIsNone(event["cpu_percent"])
        self.assertEqual(event["rss_bytes"], 100 * 1024)
        self.assertEqual(event["peak_rss_bytes"], 140 * 1024)
        self.now += 2
        self.process(46, elapsed=3, rss=90)
        self.assertEqual(monitor.sample()["cpu_percent"], 150.0)
        self.now += 2
        self.assertEqual(monitor.sample()["cpu_percent"], 0.0)
        self.now += 2
        self.process(46, elapsed=10, start=2)
        self.assertIsNone(monitor.sample()["cpu_percent"])
        self.process(46, state="Z")
        gone = monitor.sample()
        self.assertIsNone(gone["sampled_at"])
        self.assertIsNone(gone["cpu_percent"])
        self.assertIsNone(gone["rss_bytes"])
        self.assertEqual(gone["peak_cpu_percent"], 150.0)
        self.assertEqual(gone["peak_rss_bytes"], 140 * 1024)

    def test_multiple_processes_and_incomplete_proc(self):
        monitor = self.monitor()
        self.process(42)
        self.process(43)
        self.assertEqual(monitor.sample()["peak_rss_bytes"], 200 * 1024)
        self.now += 2
        self.process(42, elapsed=1)
        self.process(43, elapsed=1)
        self.assertEqual(monitor.sample()["cpu_percent"], 100.0)
        (self.proc / "42/stat").write_text("42 (leanchecker) R")
        (self.proc / "43/status").unlink()
        sample = monitor.sample()
        self.assertIsNone(sample["cpu_percent"])
        self.assertEqual(sample["rss_bytes"], 3 * os.sysconf("SC_PAGE_SIZE"))
        missing = ReplayStats(42, proc=self.proc / "missing", cgroup=self.group).sample()
        self.assertTrue(all(v is None for v in missing.values()))

    def test_v2_and_unlimited(self):
        (self.proc / "self/cgroup").write_text("0::/\n")
        (self.group / "memory.current").write_text("3145728\n")
        limit = self.group / "memory.max"
        limit.write_text("8589934592")
        monitor = self.monitor()
        self.assertEqual(monitor.sample()["memory_bytes"], 3145728)
        self.assertEqual(monitor.sample()["memory_limit_bytes"], 8589934592)
        limit.write_text("max")
        self.assertIsNone(monitor.sample()["memory_limit_bytes"])

    def test_subtree_mount_and_restricted_child(self):
        (self.proc / "self/cgroup").write_text("0::/docker/verify\n")
        (self.group / "memory.current").write_text("4194304")
        self.assertIsNone(self.monitor().sample()["memory_bytes"])
        (self.proc / "self/mountinfo").write_text(
            f"10 9 0:33 /docker/verify {self.group} rw - cgroup2 cgroup rw\n")
        self.assertEqual(self.monitor().sample()["memory_bytes"], 4194304)

    def test_v1_hybrid(self):
        (self.proc / "self/cgroup").write_text("2:memory:/docker/verify\n0::/\n")
        (self.group / "memory.current").write_text("9")
        directory = self.group / "memory/docker/verify"
        directory.mkdir(parents=True)
        (directory / "memory.usage_in_bytes").write_text("1048576")
        limit = directory / "memory.limit_in_bytes"
        limit.write_text("9223372036854771712")
        monitor = self.monitor()
        self.assertEqual(monitor.sample()["memory_bytes"], 1048576)
        self.assertIsNone(monitor.sample()["memory_limit_bytes"])
        limit.write_text("4294967296")
        self.assertEqual(monitor.sample()["memory_limit_bytes"], 4294967296)

    @unittest.skipUnless(sys.platform == "linux" and Path("/proc/self/comm").exists(),
                         "requires Linux procfs")
    def test_live_kernel_process(self):
        # A real helper process in the test driver's private process group.
        child = ("with open('/proc/self/comm', 'w') as f: f.write('leanchecker')\n"
                 "print('ready', flush=True)\ninput()")
        driver = ("import subprocess, sys\n"
                  f"subprocess.run([sys.executable, '-c', {child!r}], check=True, timeout=10)")
        with subprocess.Popen([sys.executable, "-c", driver], start_new_session=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
            try:
                assert proc.stdout is not None
                self.assertEqual(proc.stdout.readline(), "ready\n")
                monitor = ReplayStats(proc.pid)
                event = monitor.sample()
                resident, high = event["rss_bytes"], event["peak_rss_bytes"]
                assert resident is not None and high is not None
                self.assertGreater(resident, 0)
                self.assertGreaterEqual(high, resident)
                self.assertIsNotNone(event["sampled_at"])
                self.assertIsNone(ReplayStats(proc.pid + 1).sample()["sampled_at"])
            finally:
                proc.communicate("\n", timeout=12)
        self.assertIsNone(monitor.sample()["sampled_at"])


class TestContainerMemory(unittest.TestCase):
    def test_idle_limits(self):
        from replay_stats import container_memory
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "self").mkdir()
        for version, group, usage, limit in [
            ("0::/", root, "memory.current", "memory.max"),
            ("5:memory:/verify", root / "memory/verify", "memory.usage_in_bytes", "memory.limit_in_bytes"),
        ]:
            group.mkdir(parents=True, exist_ok=True)
            (root / "self/cgroup").write_text(version)
            (group / usage).write_text("100")
            for raw, status, expected in [("max", "unlimited", None), ("bad", "unknown", None),
                                          (str(2**63-4096), "unlimited", None),
                                          (str(8<<30), "limited", 8<<30), (str(12<<30), "limited", 12<<30)]:
                (group / limit).write_text(raw)
                self.assertEqual(container_memory(root, root), dict(memory_bytes=100,
                                  memory_limit_bytes=expected, limit_status=status))
