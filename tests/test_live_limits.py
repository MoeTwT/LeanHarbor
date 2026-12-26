import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import dashboard
import harbor


class LiveLimits(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, REPORT_ROOT=str(self.root), JOURNAL_ROOT=str(self.root)))
        for mod in (harbor, dashboard):
            self.enterContext(patch.object(mod, "REGISTRY", self.root / "projects.json"))
        dashboard.update("add", dict(repo="Example/Test", timeout_seconds="120", replay_timeout_seconds="60"))
        self.worker = harbor.from_project(harbor.projects(harbor.REGISTRY)[0])
        self.worker.work = self.root
        self.worker.source = self.root / "source.json"
        self.sha = "1" * 40
        harbor.record(self.worker.source, "SYNC", self.sha, request=self.worker.request)
        self.worker.journal.publish(self.worker.ident, self.sha, "", [(self.sha, "demo")], [])

    def change(self, **kw):
        return dashboard.change_deadline(dict(id=self.worker.ident, run_id=self.worker.run_id,
            revision=0, timeout_seconds=3600, replay_timeout_seconds=None) | kw)

    def test_change_scoped_and_acknowledged(self):
        w = self.worker
        lib = self.root / ".lake/build/lib/lean"
        lib.mkdir(parents=True)
        (lib / "Demo.olean").touch()
        (self.root / "Demo.lean").touch()

        def fake(*cmd, **kw):
            if cmd[:3] == ("lake", "env", "lean"):
                Path(cmd[-1]).write_text(json.dumps(dict(checker_available=True, declarations=dict(theorems=[]))))
            if cmd[:3] != ("lake", "env", "leanchecker"):
                return
            for bad in [dict(run_id="other"), dict(timeout_seconds=0), dict(replay_timeout_seconds=True),
                        dict(revision=2), dict(timeout_seconds=604801)]:
                with self.assertRaises(ValueError):
                    self.change(**bad)
            self.assertEqual(self.change()["revision"], 1)
            with self.assertRaises(ValueError):
                self.change()
            end = kw["live_deadline"](time.monotonic()+60)
            self.assertAlmostEqual(end-time.monotonic(), 3600, delta=3)
            live = harbor.read(w.result)
            self.assertEqual(live["timing"]["revision"], 1)
            self.assertEqual(live["audit_progress"]["replay"]["deadline"], "total")
            self.assertGreater(live["audit_progress"]["replay"]["budget_seconds"], 3590)
            self.change(revision=1, timeout_seconds=300, replay_timeout_seconds=90)
            time.sleep(.52)
            end = kw["live_deadline"](end)
            self.assertAlmostEqual(end-time.monotonic(), 90, delta=3)
            self.assertEqual(kw["transfer"].replay["deadline"], "replay")

        with patch.object(w, "checkout"), patch("harbor.run", side_effect=fake):
            self.assertTrue(w.verify_once())
        report = w.journal.detail(w.run_id)
        self.assertEqual(report["state"], "PASS", report["summary"])
        self.assertEqual(report["limits"]["timeout_seconds"], 300)
        self.assertEqual(report["audit"]["limits"]["replay_timeout_seconds"], 90)
        with self.assertRaises(ValueError):
            self.change(revision=2)
        self.assertEqual(harbor.from_project(harbor.projects(harbor.REGISTRY)[0]).limits["timeout_seconds"],120)
        self.assertFalse(w.verify_once())
        self.assertEqual(w.limits["timeout_seconds"],120)

    def test_extend_silent_subprocess_past_original_deadline(self):
        for close in ("", "import os;os.close(1);os.close(2);"):
            start = time.monotonic()
            def adjust(old):
                return start+3 if time.monotonic()-start > .15 else old
            harbor.run(sys.executable, "-c", close+"import time;time.sleep(.65)", timeout=.35,
                       output=lambda s:None, live_deadline=adjust)
            self.assertGreater(time.monotonic()-start,.6)

    def test_shorter_timeout_kills_child(self):
        stop = time.monotonic()+.2
        with self.assertRaises(subprocess.TimeoutExpired):
            harbor.run(sys.executable, "-c", "import time; time.sleep(5)", timeout=10,
                       output=lambda s:None, live_deadline=lambda old:min(old, stop))
