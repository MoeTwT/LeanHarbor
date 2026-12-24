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
        with self.assertRaisesRegex(RuntimeError, "Branch moved"):
            self.h.checkout(sha)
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
            self.h.retry_at = 0
            self.h.verify_once()
        self.assertEqual(self.h.build.call_count, 3)
        self.assertEqual(self.h.status()["state"], "FAIL")
        self.push("by rfl")
        self.h.build.side_effect = None
        self.h.verify_once()
        self.assertEqual(self.h.status()["result"]["attempt"], 1)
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

    def test_timeout(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            run("sleep", "5", timeout=0.05)

    @unittest.skipUnless(os.getenv("TEST_LEAN") == "1", "set TEST_LEAN=1 to run Lean 4.19")
    def test_lean(self):
        for proof, state in [("rfl", "PASS"), ("by sorry", "FAIL"),
                             ("by exact Nat.zero_ne_one", "FAIL"), ("by rfl", "PASS")]:
            with self.subTest(proof=proof):
                self.push(proof)
                self.h.verify_once()
                self.assertEqual(self.h.status()["state"], state)
