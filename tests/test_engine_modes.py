"""Exercise the real queue, task isolation and cancellation on a local worker."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import harbor


class EngineModes(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.worker = harbor.Harbor(dict(REPO="example/local", STRICT="no", LEANCHECKER="no"),
                                    self.root, self.root / "data")
        self.worker.result.parent.mkdir()
        self.sha = "a" * 40
        harbor.record(self.worker.source, "SYNC", self.sha)
        self.journal = self.worker.journal

    def enqueue(self, **options):
        w = self.worker
        self.journal.enqueue(w.ident, self.sha, options)
        row, = self.journal.requested(w.ident)
        self.journal.publish(w.ident, self.sha, "", [], [("demo", row["seq"])])

    def test_defaults_and_validation(self):
        w = harbor.from_project(dict(repo="Example/Demo", verify_mode="daily", targets="Demo",
                                     queue_policy="hybrid", fail_fast="no", strict="yes"))
        self.assertEqual(w.queue_policy, "hybrid")
        self.assertEqual(w.resolve_options({"mode": "inherit"}),
                         dict(mode="daily", targets="Demo", fail_fast=False, strict=True, leanchecker="no"))
        for bad in ({"mode": "unknown"}, {"fail_fast": 0}, {"targets": "--help"},
                    {"targets": "a 'b"}, {"targets": "''"}, {"targets": "a\n"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                w.resolve_options(bad)
        for bad in ({"verify_mode": "extra"}, {"queue_policy": "new"}, {"fail_fast": "true"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                harbor.from_project(dict(repo="Example/Demo", **bad))

    def exercise(self, mode, *, unfinished=False, available=True, definition=False, **options):
        self.enqueue(mode=mode, **options)
        calls = []
        w = self.worker
        original = w.work

        def checkout(sha):
            lib = w.work / ".lake/build/lib/lean"
            lib.mkdir(parents=True, exist_ok=True)
            (lib / "Demo.olean").touch()
            (w.work / "Demo.lean").touch()

        def command(*args, **kwargs):
            calls.append(args)
            if args[:3] == ("lake", "env", "lean"):
                declarations = dict(theorems=[dict(name="demo", unfinished=unfinished, axioms=[])],
                                    unfinished_definitions=["gap"] if definition else [])
                Path(args[-1]).write_text(json.dumps(dict(checker_available=available, declarations=declarations)))

        with patch.object(w, "checkout", side_effect=checkout), patch("harbor.run", side_effect=command):
            self.assertTrue(w.verify_once())
        self.assertEqual(w.work, original)
        run = self.journal.detail(w.run_id)
        self.assertEqual(run["options"], harbor.read(w.result)["options"])
        if run["audit"]:
            self.assertEqual(run["audit"]["options"], run["options"])
        return run, calls

    def test_scope_and_isolation(self):
        w = self.worker
        full, calls = self.exercise("full")
        self.assertEqual(full["state"], "PASS")
        self.assertIn(("lake", "--wfail", "build"), calls)
        self.assertEqual(full["audit"]["leanchecker"], "passed")
        quick, calls = self.exercise("quick", targets="Demo")
        self.assertEqual(calls, [("lean", "--version"), ("lake", "build", "Demo")])
        self.assertIsNone(quick["audit"])
        self.assertTrue((w.work_path(w.work.parent, ["Demo"]) / "Demo.lean").is_file())
        self.assertEqual(w.status()["latest_full"]["id"], full["id"])
        daily, calls = self.exercise("daily")
        self.assertEqual(daily["audit"]["leanchecker"], "disabled")
        self.assertFalse(any("--wfail" in c or "leanchecker" in c for c in calls))
        paper, calls = self.exercise("paper")
        self.assertEqual(paper["audit"]["leanchecker"], "passed")
        self.assertFalse(list(w.work.parent.glob("leanharbor-paper-*")))
        self.assertEqual(w.status()["latest_full"]["id"], paper["id"])
        inherited, _ = self.exercise("inherit")
        self.assertEqual(inherited["options"], w.resolve_options())
        self.assertEqual(inherited["options"]["targets"], "")
        self.assertFalse(w.strict)
        self.assertEqual(w.checker, "no")

    def test_strict_fast_fail_keeps_audit(self):
        for fixture in (dict(unfinished=True), dict(definition=True)):
            report, calls = self.exercise("full", **fixture)
            self.assertEqual(report["state"], "FAIL")
            self.assertTrue(report["audit"]["stopped_early"])
            self.assertEqual(report["audit"]["leanchecker"], "not_run")
            self.assertFalse(any("leanchecker" in c for c in calls))
        report, _ = self.exercise("full", unfinished=True, fail_fast=False)
        self.assertEqual(report["state"], "FAIL")
        self.assertEqual(report["audit"]["leanchecker"], "passed")
        report, _ = self.exercise("daily", unfinished=True)
        self.assertEqual(report["state"], "PASS")
        self.assertFalse(report["audit"]["ok"])
        report, _ = self.exercise("paper", available=False)
        self.assertEqual((report["state"], report["stage"]), ("FAIL", "replay"))
        self.assertFalse(list(self.worker.work.parent.glob("leanharbor-paper-*")))

    def test_cancel_silent_build_kills_group_and_never_retries(self):
        w = self.worker
        w.work.mkdir()
        self.journal.publish(w.ident, self.sha, "", [(self.sha, "auto")], [])
        # Even if the parent exits, the silent child keeps stdout open.
        marker = w.work / "survived"
        child = "import time,pathlib; time.sleep(2); pathlib.Path('survived').touch()"
        parent = ("import subprocess,sys,pathlib; subprocess.Popen([sys.executable,'-c',sys.argv[1]]); "
                  "pathlib.Path('started').touch()")
        real_run = harbor.run

        def command(*args, **kwargs):
            if args[:2] == ("lake", "build"):
                real_run(sys.executable, "-c", parent, child, **kwargs)

        with patch.object(w, "checkout"), patch("harbor.run", side_effect=command):
            thread = threading.Thread(target=w.verify_once, daemon=True)
            thread.start()
            deadline = time.monotonic() + 5
            while not (w.work / "started").exists() and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertTrue((w.work / "started").exists())
            self.journal.control(w.ident, "cancel", run_id=w.run_id)
            thread.join(timeout=3)
            self.assertFalse(thread.is_alive())
        self.assertEqual(self.journal.detail(w.run_id)["state"], "CANCELLED")
        self.assertEqual(harbor.read(w.result)["state"], "CANCELLED")
        with patch("journal.time.time", return_value=time.time() + 3600):
            self.assertIsNone(self.journal.claim(w, self.sha))
        time.sleep(2.1)
        self.assertFalse(marker.exists())

    def test_cancel_replay_keeps_declarations(self):
        w = self.worker
        self.enqueue(mode="full")
        lib = w.work / ".lake/build/lib/lean"
        lib.mkdir(parents=True)
        (lib / "Demo.olean").touch()
        (w.work / "Demo.lean").touch()

        def command(*args, **kwargs):
            if args[:3] == ("lake", "env", "lean"):
                declarations = dict(theorems=[dict(name="ok", unfinished=False, axioms=[])])
                Path(args[-1]).write_text(json.dumps(dict(checker_available=True, declarations=declarations)))
            if args[:3] == ("lake", "env", "leanchecker"):
                self.journal.control(w.ident, "cancel", run_id=w.run_id)
                kwargs["live_deadline"](time.monotonic() + 3)

        with patch.object(w, "checkout"), patch("harbor.run", side_effect=command):
            self.assertTrue(w.verify_once())
        result = self.journal.detail(w.run_id)
        self.assertEqual((result["state"], result["stage"]), ("CANCELLED", "replay"))
        self.assertEqual(result["audit"]["theorems"][0]["name"], "ok")
        self.assertEqual(result["audit"]["leanchecker"], "cancelled")
        self.assertIsNone(result["audit"]["replay"]["exit_code"])

    @unittest.skipUnless(os.getenv("TEST_LEAN") == "1", "requires local Lean and leanchecker")
    def test_real_lean_modes_and_branch_request_race(self):
        w = self.worker
        repo = self.root / "remote"
        repo.mkdir()
        harbor.run("git", "init", "-q", "-b", "main", cwd=repo)
        toolchain = os.getenv("TEST_AUDIT_TOOLCHAIN", "leanprover/lean4:v4.19.0")
        (repo / "lean-toolchain").write_text(toolchain + "\n")
        (repo / "lakefile.toml").write_text(
            'name = "Demo"\ndefaultTargets = ["Demo"]\n[[lean_lib]]\nname = "Demo"\n')
        (repo / "Demo.lean").write_text("theorem ok : True := by trivial\n")
        harbor.run("git", "add", ".", cwd=repo)
        harbor.run("git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                   "commit", "-qm", "fixture", cwd=repo)
        self.sha = harbor.run("git", "rev-parse", "HEAD", capture=True, cwd=repo)
        self.enterContext(patch.dict(os.environ, GIT_CONFIG_COUNT="1",
                          GIT_CONFIG_KEY_0=f"url.{repo.as_uri()}.insteadOf",
                          GIT_CONFIG_VALUE_0="https://github.com/example/local.git", GIT_ALLOW_PROTOCOL="file"))
        prefix = harbor.run("lean", "--print-prefix", capture=True, cwd=repo)
        has_checker = (Path(prefix) / "bin" / "leanchecker").is_file()
        self.journal.enqueue(w.ident, self.sha, dict(mode="quick", targets="Demo"))
        w.sync_once()
        self.assertEqual(self.journal.pending(w.ident), 2)
        for mode in ("quick", "inherit", "daily", "full", "paper"):
            if mode not in ("quick", "inherit"):
                self.journal.enqueue(w.ident, self.sha, dict(mode=mode))
                w.sync_once()
            self.assertTrue(w.verify_once())
            result = self.journal.detail(w.run_id)
            self.assertEqual(result["options"]["mode"], mode)
            if mode in ("full", "paper") and not has_checker:
                self.assertEqual(result["state"], "FAIL")
                self.assertEqual(result["audit"]["leanchecker"], "unavailable")
                continue
            self.assertEqual(result["state"], "PASS", result["log"])
            if mode != "quick":
                self.assertEqual(result["audit"]["theorem_count"], 1)
                self.assertEqual(result["audit"]["leanchecker"],
                                 "passed" if mode in ("full", "paper") else "disabled")
