import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from audit import AuditProgress
import dashboard
from harbor import Harbor, read, record


class TestAuditProgress(unittest.TestCase):
    def setUp(self):
        self.events, self.logs = [], []
        self.now = 0
        self.meter = AuditProgress("audit", self.events.append, self.logs.append, lambda: self.now)

    def test_checkpoints_and_heartbeat(self):
        m = self.meter
        self.assertEqual(self.events[-1]["phase"], "starting")
        m.feed("[Audit] Loading 3 Lean modules\n")
        self.assertEqual(self.events[-1]["phase"], "loading")
        self.now = 10
        m.tick()
        self.assertIn("Heartbeat | Loading Lean modules", self.logs[-1])
        self.assertIsNone(self.events[-1]["eta"])
        m.feed("[Audit] Modules loaded. Scanning declarations\n[Audit] Fou")
        self.assertEqual(self.events[-1]["phase"], "indexing")
        m.feed("nd 205 theorems. Checking axiom dependencies\n")
        self.assertEqual(self.events[-1]["current"], 0)
        self.now += 5
        m.feed("[Audit] Theorems 100/205 (48.")
        m.feed("78%) | unfinished 1 | elapsed 5s\n")
        status = self.events[-1]
        self.assertEqual((status["current"], status["total"], status["unfinished"]), (100, 205, 1))
        self.assertEqual((status["speed"], status["eta"]), (20, 5))
        m.feed("[Audit] Theorems 206/205 (100.00%) | unfinished 0 | elapsed 1s\n")
        self.assertEqual(self.events[-1], status)
        self.now += 60
        m.tick()
        self.assertEqual(self.events[-1]["idle"], 60)
        self.assertIsNone(self.events[-1]["speed"])
        self.assertIsNone(self.events[-1]["eta"])
        m.feed("[Audit] Theorems 205/205 (100.00%) | unfinished 1 | elapsed 65s\n")
        self.assertEqual(self.events[-1]["current"], 205)
        m.feed("[Audit] Writing report | theorems 205 | unfinished 1 | unfinished definitions 0\n")
        self.assertEqual(self.events[-1]["phase"], "writing")
        self.assertIsNone(self.events[-1]["eta"])

    def test_replay_counts_only_module_announcements_as_activity(self):
        meter = AuditProgress("replay", self.events.append, self.logs.append, lambda: self.now)
        self.now = 6
        meter.feed("replaying Demo.Base\r\n")
        self.now = 10
        meter.feed("other output\n")
        self.assertEqual(self.events[-1]["idle"], 4)
        self.assertIsNone(self.events[-1]["current"])
        self.assertIn("leanchecker", self.logs[-1])
        self.now = 11
        meter.tick()
        self.assertEqual(len(self.events), 3)


class TestAuditStages(unittest.TestCase):
    def run_fixture(self, status, ok, errors):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, REPORT_ROOT=str(root), JOURNAL_ROOT=str(root)))
        worker = Harbor({"REPO": "example/proofs", "LEANCHECKER": "yes"}, root, root)
        sha = "a" * 40
        record(worker.source, "SYNC", sha)
        worker.journal.publish(worker.ident, sha, "", [(sha, "demo")], [])
        seen = []

        def fake_run(*cmd, **kwargs):
            if cmd[0] != "lake" or not kwargs.get("transfer"):
                return
            live = dashboard.report(worker.run_id)
            seen.append((live["stage"], live["audit_progress"]["phase"]))
            self.assertIn("now", live)

        def fake_audit(work, check, mode):
            check("lake", "env", "lean", "--run", "Inspect.lean")
            if status != "unavailable":
                check("lake", "env", "leanchecker", "--verbose", "Demo")
            return dict(leanchecker=status, errors=errors, ok=ok, theorem_count=1,
                        unfinished_count=int(not ok and not errors))

        with patch.object(worker, "checkout"), patch("harbor.run", side_effect=fake_run), \
                patch("harbor.audit.run_audit", side_effect=fake_audit):
            self.assertTrue(worker.verify_once())
        self.assertEqual(seen[0], ("audit", "starting"))
        if status != "unavailable":
            self.assertEqual(seen[1], ("replay", "replay"))
        if ok:
            self.assertEqual(seen[-1], ("strict", "strict"))
        result = read(worker.result)
        self.assertIsNone(result["audit_progress"])
        self.assertEqual(result["replay_status"], status)
        return worker.journal.detail(worker.run_id)

    def test_failed_replay_and_unfinished_proofs(self):
        for status, errors, stage in (("failed", ["crash"], "replay"),
                                      ("unavailable", ["missing"], "replay"),
                                      ("passed", [], "audit")):
            with self.subTest(status=status):
                result = self.run_fixture(status, False, errors)
                self.assertEqual((result["state"], result["stage"]), ("FAIL", stage))

    def test_success(self):
        self.assertEqual(self.run_fixture("passed", True, [])["state"], "PASS")
