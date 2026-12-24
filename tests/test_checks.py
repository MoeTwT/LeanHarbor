"""Exercise real additional scripts without downloading a Lean toolchain."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import checks
import harbor


class CheckConfiguration(unittest.TestCase):
    def test_canonical_and_project(self):
        source = (" ./scripts/proofs.sh  --strict\r\n\n"
                  "python3 -I -B scripts/table.py Mini\nresearch/extra.py\n")
        expected = ("bash scripts/proofs.sh --strict\n"
                    "python3 -I -B scripts/table.py Mini\npython3 -I -B research/extra.py")
        self.assertEqual(checks.normalize(source), expected)
        self.assertEqual(checks.normalize(expected), expected)
        self.assertEqual(checks.normalize("   "), "")
        with patch.dict(os.environ, {"CHECKS": "legacy.sh"}):
            worker = harbor.from_project({"repo": "example/proofs", "checks": source})
            self.assertEqual(worker.checks, checks.parse(expected))
            self.assertEqual(harbor.from_project({"repo": "example/proofs", "checks": ""}).checks, [])

    def test_forbidden_commands(self):
        for value in (None, [], "bash", "bash -c echo", "python3 -c pass", "python3 -m pip",
                      "python3 a.sh", "bash a.py", "sh a.sh", "/absolute.py", "../a.sh",
                      "a/../b.sh", "a/.git/b.sh", "-x.sh", "a.py --", "a.py /tmp",
                      "a.py ../bad", "a.py; id", "a.py | cat", "a.py $(echo)", "a.py >log",
                      "a.py\x00", "a.py\rfoo.py", "a.py\n" * 65, " " * 8193,
                      "a.py " + "arg " * 33, "a.py " + "a" * 129):
            with self.subTest(value=str(value)[:40]), self.assertRaises(ValueError):
                checks.normalize(value)

    def test_symlink_and_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "work"
            root.mkdir()
            outside = Path(tmp) / "outside.py"
            outside.write_text("pass")
            (root / "alias.py").symlink_to(outside)
            (root / "escape").symlink_to(outside.parent, target_is_directory=True)
            (root / "directory.sh").mkdir()
            for path in ("missing.py", "alias.py", "escape/outside.py", "directory.sh"):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    checks.validate_script(root, checks.parse(path)[0])


class CheckExecution(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.audit = dict(theorem_count=1, unfinished_count=0, leanchecker="skip", errors=[], ok=True)
        self.enterContext(patch("harbor.audit.run_audit", return_value=self.audit))

    def execute(self, scripts, files, timeout=30):
        worker = harbor.Harbor(dict(REPO="example/proofs", CHECKS=scripts, TIMEOUT_SECONDS=timeout),
                               self.root, self.root)
        worker.work.mkdir()
        for name, contents in files.items():
            (worker.work / name).write_text(contents)
        sha = "1" * 40
        harbor.record(worker.source, "SYNC", sha)
        worker.journal.publish(worker.ident, sha, "", [(sha, "example")], [])
        real_run = harbor.run

        def run(*cmd, **kwargs):
            if cmd[0] not in ("lean", "lake"):
                return real_run(*cmd, **kwargs)

        with patch.object(worker, "checkout"), patch("harbor.run", side_effect=run):
            self.assertTrue(worker.verify_once())
        return worker.journal.detail(worker.run_id)

    def test_order_and_arguments(self):
        detail = self.execute("first.sh\nsecond.py Example", {
            "first.sh": "echo ready > state",
            "second.py": ("import sys\nassert sys.flags.isolated and sys.dont_write_bytecode\n"
                          "assert open('state').read().strip() == 'ready'\nprint('checked', sys.argv[1])"),
        })
        self.assertEqual(detail["state"], "PASS")
        self.assertLess(detail["log"].index("lake --wfail"), detail["log"].index("bash first.sh"))
        self.assertIn("checked Example", detail["log"])
        self.assertEqual(detail["audit"]["checks"], [
            dict(command="bash first.sh", state="PASS"),
            dict(command="python3 -I -B second.py Example", state="PASS"),
        ])

    def test_no_checks_preserves_legacy_report(self):
        detail = self.execute("", {})
        self.assertNotIn("checks", detail["audit"])

    def test_failure_preserves_stage_log_and_audit(self):
        detail = self.execute("one.sh\ntwo.py\nthree.sh", {
            "one.sh": "echo first", "two.py": "raise SystemExit('bad input')", "three.sh": "exit 0",
        })
        self.assertEqual(detail["state"], "FAIL")
        self.assertEqual(detail["stage"], "checks:2/3")
        self.assertIn("bad input", detail["log"])
        self.assertNotIn("three.sh", detail["log"])
        self.assertEqual(detail["audit"]["checks"], [
            dict(command="bash one.sh", state="PASS"),
            dict(command="python3 -I -B two.py", state="FAIL"),
            dict(command="bash three.sh", state="SKIP"),
        ])

    def test_no_checks_after_failed_audit(self):
        self.audit["ok"] = False
        detail = self.execute("first.sh", {"first.sh": "echo skipped"})
        self.assertEqual(detail["state"], "FAIL")
        self.assertNotIn("first.sh", detail["log"])
        self.assertEqual(detail["audit"]["checks"][0]["state"], "SKIP")

    def test_shared_deadline(self):
        detail = self.execute("one.sh\ntwo.sh", {"one.sh": "sleep .55", "two.sh": "sleep .8"}, timeout=1)
        self.assertEqual(detail["state"], "FAIL")
        self.assertEqual(detail["stage"], "checks:2/2")
        self.assertIn("timed out", detail["summary"])
