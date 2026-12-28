"""Trace diagnostics across rotation, worker restarts, API reads and old journals."""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import zlib

import dashboard
import harbor
from journal import SCHEMA, merge_diagnostics
from leanharbor_client import Client


class DiagnosticReports(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, JOURNAL_ROOT=str(self.root), REPORT_ROOT=str(self.root)))
        self.worker = harbor.from_project(dict(repo="Example/Arithmetic"))
        self.db = self.worker.journal
        self.sha = "b"*40
        self.text = "error: Lib/A.lean:12:3: unsolved goals\nn : Nat\nh : n > 0\n⊢ n ≠ 0\n"
        self.url = f"https://github.com/Example/Arithmetic/blob/{self.sha}/Lib/A.lean#L12"

    def start(self):
        w = self.worker
        self.db.publish(w.ident, self.sha, "", [(self.sha, "demo")], [])
        w.run_id, w.last, w.attempts = self.db.claim(w, self.sha)
        w.started = 1
        w.replay_status = None
        w.stage("build")
        return w.run_id

    def test_rotated_error_survives_restart_and_recovery(self):
        rid = self.start()
        w = self.worker
        w.logfile.write_text(self.text + "$ lake build\n" + "x"*2100000)
        with patch("builtins.print"):
            w.append("\nwarning: Lib/A.lean:32:7: unused\n")
        self.assertNotIn("unsolved goals", w.logfile.read_text())
        live = dashboard.report(rid)
        self.assertTrue(live["log_truncated"])
        self.assertEqual(live["diagnostics"][0]["goals"], ["n ≠ 0"])
        self.db.recover(self.root)
        detail = self.db.detail(rid)
        self.assertEqual(detail["state"], "INTERRUPTED")
        self.assertEqual(detail["diagnostics"][0]["source_url"], self.url)
        self.assertTrue(detail["log_truncated"])

    def test_failure_is_independent_of_diagnostics_and_cancel_wins(self):
        rid = self.start()
        failure = dict(kind="timeout", stage="build", deadline="total")
        self.db.finish(rid, "FAIL", 10, self.text, None, "time expired", failure=failure)
        row = self.db.history({})["runs"][0]
        self.assertEqual(row["failure"], failure)
        self.assertEqual(row["summary"], "time expired")
        rid = self.start()
        self.db.control(self.worker.ident, "cancel", run_id=rid)
        self.db.finish(rid, "FAIL", 10, self.text, None, "time expired", failure=failure)
        self.assertIsNone(self.db.detail(rid)["failure"])

    def test_links_pin_the_actual_checkout(self):
        rid = self.start()
        root = self.worker.work
        text = self.text.replace("Lib/", str(root) + "/Lib/") + "error: /tmp/Other.lean:8:1: outside\n"
        self.db.finish(rid, "FAIL", 12, text, None, "", work_root=root)
        a, b = dashboard.report(rid)["diagnostics"]
        self.assertEqual(a["source_url"], self.url)
        self.assertNotIn("source_url", b)

    def test_package_links_and_exception_survive_report_storage(self):
        rid = self.start()
        package = self.root / "vendor/CyclicHeight"
        (package / "OAI").mkdir(parents=True)
        (package / "OAI/A.lean").touch()
        (package / "OAI/Shared.lean").touch()
        (self.root / "OAI").mkdir()
        (self.root / "OAI/Shared.lean").touch()
        (self.root / "lake-manifest.json").write_text(json.dumps(
            {"packages": [{"type": "path", "dir": "vendor/CyclicHeight"}]}))
        message = "uncaught exception: failed to allocate memory"
        log = ("warning: OAI/A.lean:4:3: lint\nwarning: OAI/Shared.lean:2:1: ambiguous\n"
               f"warning: {self.root}/OAI/Shared.lean:3:1: known\n" + message)
        self.db.finish(rid, "FAIL", 12, log, None, "", work_root=self.root)
        (self.root / "lake-manifest.json").unlink()
        report = self.db.detail(rid)
        self.assertEqual(report["summary"], message)
        a, ambiguous, known, runtime = report["diagnostics"]
        self.assertEqual(a["file"], "vendor/CyclicHeight/OAI/A.lean")
        self.assertEqual(a["source_url"], self.url.replace("Lib/A.lean#L12", "vendor/CyclicHeight/OAI/A.lean#L4"))
        self.assertNotIn("source_url", ambiguous)
        self.assertEqual(known["source_url"], self.url.replace("Lib/A.lean#L12", "OAI/Shared.lean#L3"))
        self.assertNotIn("source_url", runtime)

    def test_rotated_error_and_late_exception_share_diagnostic_budget(self):
        first = merge_diagnostics(self.text)[0]
        log = "warning: OAI/A.lean:1:1: lint\n" * 1229 + "uncaught exception: failed to allocate memory"
        items = merge_diagnostics(log, first)
        self.assertEqual(len(items), 200)
        self.assertEqual(items[0], first)
        self.assertEqual(items[-1]["message"], "uncaught exception: failed to allocate memory")

    def test_bad_manifest_does_not_prevent_finalization(self):
        rid = self.start()
        (self.root / "lake-manifest.json").write_text("{")
        self.db.finish(rid, "FAIL", 12, self.text, None, "", work_root=self.root)
        self.assertEqual(self.db.detail(rid)["diagnostics"][0]["source_url"], self.url)

    def test_migrate_v4_recover_context_without_guessing_reason(self):
        with sqlite3.connect(self.db.path) as db:
            db.executescript(SCHEMA + "ALTER TABLE runs ADD COLUMN options TEXT; PRAGMA user_version=4;")
            db.execute("""INSERT INTO runs(id,project,repo,branch,sha,subject,attempt,state,started,finished,
                       stage,log,diagnostics) VALUES('old',?,'Example/Arithmetic','main',?,'demo',1,
                       'FAIL',1,2,'build',?,?)""", (self.worker.ident, self.sha, zlib.compress(self.text.encode()),
                       json.dumps([{"file":"Lib/A.lean","line":12,"column":3,"message":"unsolved goals"}])))
        db.close()
        detail = dashboard.report("old")
        self.assertIsNone(detail["failure"])
        self.assertEqual(detail["diagnostics"][0]["source_url"], self.url)
        self.assertEqual(detail["diagnostics"][0]["goals"], ["n ≠ 0"])

    def test_compact_mcp_keeps_late_error_and_marks_clipping(self):
        items = [{"level":"warning"}]*50 + [{"level":"error","context":"⊢ False"}]
        with patch.object(Client, "api", return_value=dict(id="demo", diagnostics=items, log="x"*9000)):
            result = Client(("http://localhost", "x"*32)).report("demo")
        self.assertTrue(result["log_truncated"])
        self.assertTrue(result["diagnostics_truncated"])
        self.assertEqual(result["diagnostics"][0]["context"], "⊢ False")

    def test_legacy_replay_requires_structured_evidence(self):
        for replay, expected in (({"exit_code": 139}, "segfault"),
                                 ({"exit_code": 137}, "killed"),
                                 ({"timeout": True, "deadline": "replay"}, "timeout"),
                                 ({}, None)):
            with self.subTest(replay=replay):
                rid = self.start()
                self.db.stage(rid, "replay")
                self.db.finish(rid, "FAIL", 42, "exit 139 OOM?", {"replay": replay}, "Failed")
                result = dashboard.report(rid)
                self.assertEqual((result["failure"] or {}).get("kind"), expected)
                self.assertIsNone(self.db.detail(rid)["failure"])

    def test_dashboard_tail_size(self):
        self.assertEqual(dashboard.log_tail(self.worker.logfile), ("", False))
        self.worker.logfile.write_text("abcdef")
        self.assertEqual(dashboard.log_tail(self.worker.logfile, 5), ("bcdef", True))
