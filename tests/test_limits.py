import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from audit import AuditProgress
import dashboard
from harbor import Harbor, from_project, projects, record, run


class TestLimits(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, REPORT_ROOT=str(self.root),
                                    JOURNAL_ROOT=str(self.root), LEAN_NUM_THREADS="2",
                                    TIMEOUT_SECONDS="7200"))
        self.enterContext(patch.object(dashboard, "REGISTRY", self.root / "projects.json"))

    def test_edit_and_inherit(self):
        config = dict(repo="Example/Proofs", branch="main")
        tag = dashboard.update("add", config)
        original = projects(dashboard.REGISTRY)[0]
        limits = dict(lean_num_threads="4", replay_threads="1", timeout_seconds="14400",
                      replay_warn_seconds="60", replay_timeout_seconds="900")
        dashboard.update("edit", config | tag | limits)
        edited = projects(dashboard.REGISTRY)[0]
        dashboard.update("edit", config | tag | limits)
        self.assertEqual(projects(dashboard.REGISTRY)[0]["request"], original["request"])
        self.assertEqual(edited["request"], original["request"])
        self.assertEqual(from_project(edited).limits, {k: int(v) for k, v in limits.items()})
        dashboard.update("edit", tag | config | dict(strict="no"))
        legacy = projects(dashboard.REGISTRY)[0]
        self.assertNotEqual(legacy["request"], edited["request"])
        self.assertEqual(from_project(legacy).limits, from_project(edited).limits)
        dashboard.update("edit", tag | config | dict(strict="no", replay_threads=""))
        self.assertEqual(from_project(projects(dashboard.REGISTRY)[0]).limits["replay_threads"], 4)
        other = from_project(config | dict(branch="stable"))
        self.assertEqual(other.limits, dict(timeout_seconds=7200, lean_num_threads=2,
                         replay_threads=2, replay_warn_seconds=300, replay_timeout_seconds=None))

    def test_invalid(self):
        for name, value in (("replay_threads", "0"), ("lean_num_threads", "65"),
                            ("timeout_seconds", "59"), ("timeout_seconds", "604801"),
                            ("replay_timeout_seconds", "-60"), ("replay_warn_seconds", "86401"),
                            ("replay_warn_seconds", "9"), ("replay_threads", "1e1"),
                            ("replay_threads", 1), ("replay_threads", "３")):
            with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                dashboard.normalize({"repo": "Example/Proofs", name: value})

    def test_child_only(self):
        cmd = (sys.executable, "-c", "import os;print(os.environ['LEAN_NUM_THREADS'])")
        self.assertEqual(run(*cmd, threads=3, capture=True), "3")
        out = []
        meter = AuditProgress("replay", lambda _: None, out.append)
        run(*cmd, threads=1, output=out.append, transfer=meter)
        self.assertEqual("".join(out[1:]).strip(), "1")
        self.assertEqual(run(*cmd, capture=True), "2")

    def test_silence_warning_and_last_real_sample(self):
        events, logs = [], []
        now = 0
        meter = AuditProgress("replay", events.append, logs.append, lambda: now, warn_seconds=12)
        with patch("audit.ReplayStats") as stats:
            meter.attach(45)
            real = dict(sampled_at=42, cpu_percent=65, rss_bytes=4096, peak_rss_bytes=8192)
            stats.return_value.sample.return_value = real
            meter.feed("repla")
            meter.feed("ying Demo.First\r\n")
            for now in (10, 12, 22):
                meter.tick()
            self.assertTrue(events[-1]["replay"]["warned"])
            self.assertIn("CPU=65%", logs[-1])
            self.assertEqual(sum("Warning" in log for log in logs), 1)
            now = 25
            meter.feed("replaying Demo.Second\r\n")
            self.assertFalse(events[-1]["replay"]["warned"])
            self.assertEqual(events[-1]["idle"], 0)
            now = 28
            stats.return_value.sample.return_value = dict(sampled_at=None, cpu_percent=None, rss_bytes=None)
            meter.tick()
            self.assertIsNone(events[-1]["replay"]["sampled_at"])
            final = meter.finish(139, False)
            self.assertEqual((final["last_module"], final["announcements"]), ("Demo.Second", 2))
            self.assertEqual(final["sampled_at"], 42)
            self.assertEqual(final["idle"], 3)
            self.assertEqual(final["cpu_percent"], 65)

    def test_replay_budget_and_history(self):
        for total, cap, code in [(120, 60, 139), (60, 120, None), (120, None, 0)]:
            with self.subTest(code=code):
                self.exercise_run(total, cap, code)

    def exercise_run(self, total, cap, code):
        worker = Harbor(dict(REPO=f"Example/Proofs{code}", LEAN_NUM_THREADS="3", REPLAY_THREADS="1",
                             REPLAY_TIMEOUT_SECONDS=cap, TIMEOUT_SECONDS=total), self.root, self.root)
        lib = worker.work / ".lake/build/lib/lean"
        lib.mkdir(parents=True)
        (lib / "Demo.olean").touch()
        (worker.work / "Demo.lean").touch()
        sha = "a" * 40
        record(worker.source, "SYNC", sha)
        worker.journal.publish(worker.ident, sha, "", [(sha, "demo")], [])

        def fake(*cmd, **kw):
            if cmd[:3] == ("lake", "env", "leanchecker"):
                self.assertEqual(kw["threads"], 1)
                self.assertAlmostEqual(kw["timeout"], min(total, cap or total), delta=5)
                kw["transfer"].feed("replaying Demo\n")
                if code is None:
                    raise subprocess.TimeoutExpired(cmd, kw["timeout"])
                if code:
                    raise subprocess.CalledProcessError(code, cmd)
            elif cmd[0] != "git":
                self.assertTrue(1 <= kw["threads"] <= 3)
                self.assertEqual(kw["threads"], worker.resource_plan["build_threads"])
                if cmd[:3] == ("lake", "env", "lean"):
                    Path(cmd[-1]).write_text(json.dumps({"checker_available": True,
                                                        "declarations": {"theorems": []}}))

        with patch.object(worker, "checkout"), patch("harbor.run", side_effect=fake):
            self.assertTrue(worker.verify_once())
        report = dashboard.report(worker.run_id)
        self.assertEqual(report["limits"], worker.limits)
        self.assertEqual(report["audit"]["limits"], worker.limits)
        replay = report["audit"]["replay"]
        self.assertEqual(replay["exit_code"], code)
        self.assertEqual(replay["timeout"], code is None)
        self.assertEqual((replay["modules_total"], replay["modules_seen"]), (1, 1))
        self.assertEqual(replay["modules_confirmed"], 1 if code == 0 else None)
        self.assertEqual(replay["deadline"], "replay" if cap and cap < total else "total")
        self.assertEqual(replay["last_module"], "Demo")
        self.assertEqual(report["state"], "PASS" if code == 0 else "FAIL")
        if code == 139:
            self.assertEqual(report["audit"]["leanchecker_exit_code"], 139)
        if code is None:
            self.assertIn("Timeout (total deadline)", report["log"])

    def test_old_history(self):
        worker = from_project(dict(repo="Example/Proofs"))
        worker.journal.publish(worker.ident, "a" * 40, "", [("a" * 40, "demo")], [])
        rid, _, _ = worker.journal.claim(worker, "a" * 40)
        worker.journal.finish(rid, "PASS", 42, "prior log", None, "")
        with sqlite3.connect(worker.journal.path) as db:
            db.executescript("DROP TABLE run_limits; PRAGMA user_version=1;")
        self.assertIsNone(worker.journal.detail(rid)["limits"])
        self.assertEqual(worker.journal.detail(rid)["log"], "prior log")
