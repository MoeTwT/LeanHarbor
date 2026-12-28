import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import dashboard
import harbor
from journal import merge_diagnostics
from warning_policy import Sources, WarningScan


class WarningPolicy(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.work = self.root / "proof"
        self.dep = self.work / "vendor/Library"
        self.dep.mkdir(parents=True)
        (self.dep / "Lib.lean").touch()
        (self.work / "Main.lean").touch()
        (self.work / "lake-manifest.json").write_text(json.dumps({
            "packages": [dict(type="path", dir="vendor/Library"), dict(type="git", name="mathlib")]}))

    def test_lake_status_is_not_a_diagnostic(self):
        progress = ("[Run] Mode full | targets default | strict True | replay yes | fast fail True\n"
                    "✔ [56/67] Built Cache.Warning:c.o (618ms)\n"
                    "✔ [57/67] Replayed Mathlib.Lean.Exception (30ms)\n")
        scan = WarningScan(self.work, "all", True)
        scan.feed(progress)
        self.assertEqual(scan.finish(), dict(policy="all", dependency=0, project=0, unknown=0, blocking=0))
        self.assertEqual(merge_diagnostics(progress, work_root=self.work), [])

    def test_stream_and_truncation(self):
        scan = WarningScan(self.work, "project", True)
        text = "warning: Lib.lean:2:3: deprecated\r\n" * 1100 + "Main.lean:4:3: warning: unused"
        for i in range(0, len(text), 137):
            scan.feed(text[i:i + 137])
        self.assertEqual(scan.finish(), dict(policy="project", dependency=1100, project=1, unknown=0, blocking=1))
        items = merge_diagnostics(text, work_root=self.work)
        self.assertEqual(len(items), 200)
        self.assertEqual(items[0]["origin"], "dependency")
        self.assertEqual(items[-1]["origin"], "project")

    def test_safe_fold_index_and_proof_warning_priority(self):
        text = ("warning: Lib.lean:1:3: deprecated\n" * 1229 +
                "warning: no location\nwarning: Main.lean:2:3: unused\n"
                "warning: Lib.lean:8:1: declaration uses `sorry`\n"
                "uncaught exception: failed to allocate memory")
        scan = WarningScan(self.work, "project", True)
        scan.feed(text)
        self.assertEqual(scan.finish(), dict(policy="project", dependency=1230, project=1, unknown=1, blocking=3))
        self.assertEqual(scan.files.foldable(), [])
        first = merge_diagnostics("error: Main.lean:2:4: unsolved goals")[0]
        items = merge_diagnostics(text, first, self.work)
        self.assertEqual(len(items), 200)
        self.assertEqual(items[0]["message"], "unsolved goals")
        self.assertEqual(items[-4]["origin"], "unknown")
        self.assertEqual(items[-3]["origin"], "project")
        self.assertTrue(items[-2]["proof_sensitive"])
        self.assertEqual(items[-1]["level"], "error")

    def test_folding_does_not_exempt_warning_from_policy(self):
        scan = WarningScan(self.work, "project", True)
        scan.feed("warning: ./Lib.lean:1:1: lint\n")
        self.assertEqual(scan.files.foldable(), ["Lib.lean"])
        strict = WarningScan(self.work, "project", True, scan.files)
        strict.feed("Lib.lean:1:1: warning: admit\n")
        self.assertEqual(strict.finish()["blocking"], 1)
        self.assertEqual(scan.files.foldable(), [])
        all_scan = WarningScan(self.work, "all", True)
        all_scan.feed("warning: Lib.lean:1:1: deprecated\n")
        self.assertEqual(all_scan.finish()["blocking"], 1)
        self.assertEqual(all_scan.files.foldable(), [])

    def test_display_hints_never_displace_run_status(self):
        scan = WarningScan(self.work, "project", True)
        for i in range(2000):
            scan.files.record(f"{i}/{'例' * 32}.lean", True)
        hints = scan.files.foldable()
        self.assertLessEqual(len(json.dumps(hints)), 32768)
        execution = dict(dependency_warning_files=hints, warnings=scan.finish())
        path = self.root / "live.json"
        harbor.record(path, "RUNNING", execution=execution, extra="x" * 40000)
        snapshot = harbor.read(path)
        self.assertEqual(snapshot["state"], "RUNNING")
        self.assertEqual(snapshot["execution"]["warnings"], scan.summary)
        self.assertNotIn("dependency_warning_files", snapshot["execution"])
        self.assertEqual(execution["dependency_warning_files"], hints)

    def test_build_failure_retains_warning_counts_and_full_log(self):
        text = "warning: Lib.lean:1:3: deprecated\n" * 1229 + "error: Main.lean:2:3: mismatch\nwarning: unknown"

        def fail_build(*cmd, **kwargs):
            if cmd[:2] == ("lake", "build"):
                kwargs["output"](text)
                raise subprocess.CalledProcessError(1, cmd)

        worker = harbor.Harbor(dict(REPO="Demo/Test", VERIFY_MODE="full", JOURNAL_ROOT=str(self.root)),
                               self.root, self.root / "data")
        worker.work = self.work
        worker.logfile.parent.mkdir(exist_ok=True)
        sha = "b" * 40
        harbor.record(worker.source, "SYNC", sha)
        worker.journal.publish(worker.ident, sha, "", [(sha, "demo")], [])
        with patch.object(worker, "checkout"), patch("harbor.run", side_effect=fail_build), patch("builtins.print"):
            self.assertTrue(worker.verify_once())
        row = worker.journal.detail(worker.run_id)
        self.assertEqual(row["state"], "FAIL")
        self.assertIsNone(row["audit"])
        self.assertIn(text, row["log"])
        self.assertEqual(row["execution"]["warnings"]["dependency"], 1229)
        self.assertEqual(row["execution"]["warnings"]["unknown"], 1)
        self.assertEqual(row["execution"]["dependency_warning_files"], ["Lib.lean"])
        self.assertNotIn("dependency_warning_files", worker.journal.history({})["runs"][0]["execution"])
        self.assertEqual(row["diagnostics"][-2]["level"], "error")

    def test_fail_closed(self):
        (self.work / "Lib.lean").touch()
        (self.dep / "Link.lean").symlink_to(self.work / "Main.lean")
        scan = WarningScan(self.work, "project", True)
        scan.feed("warning: Lib.lean:1:1: ambiguous\nwarning: Link.lean:1:1: alias\nwarning: no location\n")
        scan.feed("warning: vendor/Library/Lib.lean:1:1: declaration uses `sorry`\n")
        self.assertEqual(scan.finish(), dict(policy="project", dependency=1, unknown=3, project=0, blocking=4))
        (self.work / "lake-manifest.json").write_text("{")
        self.assertEqual(Sources(self.work).locate("Lib.lean")[0], "unknown")

    def test_external_package(self):
        file = self.work / ".lake/packages/mathlib/Mathlib/Basic.lean"
        file.parent.mkdir(parents=True)
        file.touch()
        scan = WarningScan(self.work, "all", True)
        scan.feed(f"warning: {file}:2:2: lint\n")
        self.assertEqual(scan.finish()["blocking"], 1)
        self.assertEqual(scan.summary["dependency"], 1)
        self.assertEqual(Sources(self.work).locate("Mathlib/Basic.lean")[0], "dependency")

    def test_settings(self):
        project = dict(repo="Example/Test")
        self.assertEqual(dashboard.normalize(project)["warning_policy"], "project")
        self.assertEqual(harbor.from_project(project | dict(warning_policy="all")).warning_policy, "all")
        with self.assertRaises(ValueError):
            dashboard.normalize(project | dict(warning_policy="ignore"))

    @unittest.skipUnless(os.getenv("TEST_LEAN") == "1", "requires Lean")
    def test_real_warning_scopes_and_proofs(self):
        (self.work / "lake-manifest.json").unlink()
        (self.work / "lakefile.toml").write_text(
            'name = "Main"\ndefaultTargets = ["Main"]\n[[require]]\nname = "Lib"\n'
            'path = "vendor/Library"\n[[lean_lib]]\nname = "Main"\n')
        (self.dep / "lakefile.toml").write_text('name = "Lib"\n[[lean_lib]]\nname = "Lib"\n')
        subprocess.run(["lake", "update"], cwd=self.dep, check=True, timeout=40)
        subprocess.run(["lake", "update"], cwd=self.work, check=True, timeout=40)
        (self.dep / "Lib.lean").write_text("def f (x : Nat) := 0\ntheorem fine : True := True.intro\n")
        (self.work / "Main.lean").write_text("import Lib\ntheorem test : True := fine\n")
        for i, policy in enumerate(("project", "all", "project", "project")):
            if i == 2:
                (self.work / "Main.lean").write_text("import Lib\ndef g (x : Nat) := 1\n")
            if i == 3:
                (self.dep / "Lib.lean").write_text("theorem gap : True := by sorry\n")
                (self.work / "Main.lean").write_text("import Lib\n")
            w = harbor.Harbor(dict(REPO=f"Demo/Test{i}", WARNING_POLICY=policy, VERIFY_MODE="full",
                                   JOURNAL_ROOT=str(self.root)), self.root, self.root / "data")
            w.work = self.work
            w.logfile.parent.mkdir(exist_ok=True)
            sha = "a" * 40
            harbor.record(w.source, "SYNC", sha)
            w.journal.publish(w.ident, sha, "", [(sha, "demo")], [])
            with patch.object(w, "checkout"):
                self.assertTrue(w.verify_once())
            row = w.journal.detail(w.run_id)
            self.assertEqual(row["state"], "PASS" if i == 0 else "FAIL", row["summary"])
            self.assertGreater(row["audit"]["warnings"]["dependency"], 0)
            if i == 0:
                self.assertEqual(row["audit"]["leanchecker"], "passed")
                self.assertEqual(row["audit"]["modules"], ["Lib", "Main"])
            elif i == 3:
                self.assertGreater(row["audit"]["unfinished_count"], 0)
            else:
                self.assertEqual(row["stage"], "strict")
                self.assertGreater(row["audit"]["warnings"]["blocking"], 0)
