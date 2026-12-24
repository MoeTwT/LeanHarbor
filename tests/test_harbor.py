"""Local Git fixtures, no network or credentials required for the default suite."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from harbor import Harbor, fetch_mathlib, run


class TestHarbor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.remote = self.root / "repo"
        self.remote.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.env = {"REPO": "example/proofs"}
        self.h = Harbor(self.env, self.root, self.root / "data")
        self.h.result.parent.mkdir()
        self.enterContext(patch.dict(os.environ, {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"url.{self.remote.as_uri()}.insteadOf",
            "GIT_CONFIG_VALUE_0": "https://github.com/example/proofs.git",
            "GIT_ALLOW_PROTOCOL": "file",
        }))
        (self.remote / "lean-toolchain").write_text("leanprover/lean4:v4.19.0\n")
        (self.remote / "lakefile.toml").write_text(
            'name = "Mini"\ndefaultTargets = ["Mini"]\n[[lean_lib]]\nname = "Mini"\n'
        )

    def git(self, *args):
        return run("git", *args, cwd=self.remote, capture=True)

    def push(self, proof="rfl"):
        (self.remote / "Mini.lean").write_text(f"theorem demo : 1 + 1 = 2 := {proof}\n")
        self.git("add", ".")
        self.git("commit", "-qm", "proof")
        sha = self.git("rev-parse", "HEAD")
        self.h.sync_once()
        self.assertEqual(self.h.status()["source"]["sha"], sha)
        return sha

    def test_configuration(self):
        for bad in ({"REPO": "OWNER/REPO"}, {"REPO": "https://github.com/a/b"},
                    {"STRICT": "false"}, {"POLL_SECONDS": "0"}, {"TARGETS": "--help"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                Harbor(self.env | bad)
        other = Harbor(self.env | {"BRANCH": "other"}, self.root, self.root / "data")
        self.assertNotEqual(other.mirror, self.h.mirror)
        self.assertNotEqual(other.work, self.h.work)

    def test_checkout_and_branch_selection(self):
        sha = self.push()
        self.h.checkout(sha)
        self.git("checkout", "-qb", "topic")
        self.git("commit", "-qm", "topic", "--allow-empty")
        self.h.sync_once()
        self.assertEqual(self.h.snapshot()["sha"], sha)
        self.git("checkout", "-q", "main")
        (self.h.work / "old.lean").touch()
        (self.h.work / ".lake").mkdir()
        (self.h.work / ".lake" / "cached").touch()
        latest = self.push("by rfl")
        self.h.checkout(sha)
        self.assertEqual(run("git", "rev-parse", "HEAD", cwd=self.h.work, capture=True), sha)
        self.h.checkout(latest)
        self.assertFalse((self.h.work / "old.lean").exists())
        self.assertTrue((self.h.work / ".lake" / "cached").exists())

    def test_dedup_and_status(self):
        self.assertEqual(self.h.status()["state"], "WAIT")
        sha = self.push()
        self.h.build = Mock()
        self.h.verify_once()
        self.h.verify_once()
        self.h.build.assert_called_once_with(sha)
        self.assertEqual(self.h.status()["state"], "PASS")
        self.push("by rfl")
        self.assertEqual(self.h.status()["state"], "PENDING")
        self.h.verify_once()
        with patch("harbor.time.time", return_value=self.h.snapshot()["timestamp"] + 601):
            self.assertEqual(self.h.status()["state"], "STALE")
        with patch("harbor.run", side_effect=OSError), self.assertRaises(OSError):
            self.h.sync_once()
        self.assertEqual(self.h.status()["state"], "ERROR")

    def test_failure_retries_and_new_commit(self):
        self.push()
        self.h.build = Mock(side_effect=RuntimeError("fixture"))
        self.h.verify_once()
        self.h.verify_once()
        self.assertEqual(self.h.build.call_count, 1)
        for _ in range(3):
            with self.h.journal.db(True) as db:
                db.execute("UPDATE jobs SET due=0")
            self.h.verify_once()
        self.assertEqual(self.h.build.call_count, 3)
        self.assertEqual(self.h.status()["state"], "FAIL")
        self.push("by rfl")
        self.h.build.side_effect = None
        self.h.verify_once()
        self.assertEqual(self.h.status()["result"]["attempt"], 1)
        self.assertEqual(self.h.status()["state"], "PASS")

    def test_checker_crash_requires_manual_retry(self):
        sha = self.push()

        def crash(_):
            self.h.audit = {"leanchecker": "failed", "leanchecker_exit_code": 139}
            raise RuntimeError("checker crashed")

        self.h.build = crash
        self.assertTrue(self.h.verify_once())
        self.assertEqual(self.h.status()["state"], "FAIL")
        with patch("journal.time.time", return_value=self.h.snapshot()["timestamp"] + 301):
            self.assertFalse(self.h.verify_once())
        self.h.request = "manual"
        self.h.sync_once()
        self.h.build = Mock()
        self.assertTrue(self.h.verify_once())
        self.h.build.assert_called_once_with(sha)
        self.assertEqual(self.h.status()["state"], "PASS")

    def test_mathlib_cache(self):
        check = Mock()
        fetch_mathlib(self.remote, "auto", check)
        check.assert_not_called()
        manifest = self.remote / "lake-manifest.json"
        manifest.write_text(json.dumps({"packages": [{"name": "mathlib"}]}))
        fetch_mathlib(self.remote, "auto", check)
        fetch_mathlib(self.remote, "auto", check)
        check.assert_called_once_with("lake", "exe", "cache", "get")
        (self.remote / "lean-toolchain").write_text("changed")
        fetch_mathlib(self.remote, "no", check)
        self.assertEqual(check.call_count, 1)
        fetch_mathlib(self.remote, "auto", check)
        self.assertEqual(check.call_count, 2)

    def test_multiple_pushes_and_recovery(self):
        self.h.build = Mock()
        initial = self.push()
        self.h.verify_once()
        revisions = []
        for subject in ("first", "second", "third"):
            self.git("commit", "--allow-empty", "-qm", subject)
            revisions.append(self.git("rev-parse", "HEAD"))
        self.h.sync_once()
        self.h.sync_once()
        self.assertEqual(self.h.status()["pending"], 3)
        # A new worker gets the same queue after a restart.
        fresh = Harbor(self.env, self.root, self.root / "data")
        fresh.build = fresh.checkout
        for expected in revisions:
            self.assertTrue(fresh.verify_once())
            self.assertEqual(run("git", "rev-parse", "HEAD", cwd=fresh.work, capture=True), expected)
        self.assertFalse(fresh.verify_once())
        db = fresh.journal
        history = db.history({"repo": self.env["REPO"], "branch": "main"})
        self.assertEqual(history["total"], 4)
        self.assertEqual([r["sha"] for r in history["runs"]], revisions[::-1] + [initial])
        self.assertEqual(db.history({"branch": "unrelated"})["total"], 0)
        self.assertEqual(db.history({"sha": initial[:10]})["total"], 1)
        self.assertEqual(db.history({"state": "PASS", "offset": 1, "limit": 1})["runs"][0]["subject"], "second")
        for row in history["runs"]:
            detail = db.detail(row["id"])
            self.assertIn(row["sha"], detail["log"])
            self.assertGreaterEqual(detail["duration_ms"], 0)

    def test_reject_commit_outside_branch(self):
        sha = self.push()
        self.git("checkout", "-qb", "untracked")
        self.git("commit", "-qm", "not on main", "--allow-empty")
        ticket = self.h.journal.enqueue(self.h.ident, self.git("rev-parse", "HEAD"))
        self.h.sync_once()
        self.assertEqual(self.h.journal.ticket(ticket["request"])["state"], "ERROR")
        self.h.build = Mock()
        self.h.verify_once()
        self.h.build.assert_called_once_with(sha)

    def test_interrupted_and_retried(self):
        sha = self.push()
        db = self.h.journal
        interrupted, _, _ = db.claim(self.h, sha)
        self.h.result.write_text(json.dumps({"run_id": interrupted}))
        self.h.logfile.write_text("error: Mini.lean:5:3: interrupted test")
        db.recover(self.h.result.parent)
        self.assertEqual(db.detail(interrupted)["diagnostics"][0]["line"], 5)
        self.assertEqual(db.detail(interrupted)["state"], "INTERRUPTED")
        self.h.build = Mock()
        self.h.verify_once()
        self.assertEqual(db.history({})["runs"][0]["attempt"], 2)
        self.assertEqual(db.history({"state": "INTERRUPTED"})["total"], 1)

    def test_timeout(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            run("sleep", "5", timeout=0.05)

    @unittest.skipUnless(os.getenv("TEST_LEAN") == "1", "set TEST_LEAN=1 to run Lean 4.19")
    def test_lean_with_project_scripts(self):
        self.h = Harbor(self.env | {"CHECKS": "check.sh\npython3 -I -B extra.py Mini"},
                        self.root, self.root / "data")
        (self.remote / "check.sh").write_text("set -eu\nlake build\necho ok > checked\n")
        (self.remote / "extra.py").write_text(
            "import sys\nassert sys.argv[1]=='Mini' and open('checked').read().strip()=='ok'\n")
        self.push()
        self.h.verify_once()
        detail = self.h.journal.detail(self.h.run_id)
        self.assertEqual(detail["state"], "PASS", detail["log"])
        self.assertEqual([c["state"] for c in detail["audit"]["checks"]], ["PASS", "PASS"])
        (self.remote / "extra.py").write_text("raise SystemExit(1)\n")
        self.push()
        self.h.verify_once()
        detail = self.h.journal.detail(self.h.run_id)
        self.assertEqual(detail["state"], "FAIL")
        self.assertEqual(detail["stage"], "checks:2/2")
        self.assertEqual(detail["audit"]["checks"][1]["state"], "FAIL")

    @unittest.skipUnless(os.getenv("TEST_LEAN") == "1", "set TEST_LEAN=1 to run Lean 4.19")
    def test_lean(self):
        for proof, state in [("rfl", "PASS"), ("by sorry", "FAIL"),
                             ("by exact Nat.zero_ne_one", "FAIL"), ("by rfl", "PASS")]:
            with self.subTest(proof=proof):
                self.push(proof)
                self.h.verify_once()
                self.assertEqual(self.h.status()["state"], state)
