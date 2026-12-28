import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import audit
import resources


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("audit._module_sources", return_value={"A": "A.lean", "B": "B.lean"}))
        self.check = Mock()
        self.cache = Mock()
        self.cache.load.return_value = None
        self.calls = []

    def inspect(self, helper, source, result, count):
        batch = source.read_text().splitlines()
        self.calls.append(batch)
        if len(batch) > 1:
            result.write_text("stale")
            raise audit.MappingFailure("mapping failed")
        mod, = batch
        name = mod + ".thm"
        row = dict(name=name, module=mod, axioms=[], direct_axioms=[], unfinished=False, dependencies=["B.thm", "Library"] if mod == "A" else [])
        report = dict(expected=[[mod, name]], theorems=[row], statements=[], declared_axioms=[], unfinished_definitions=[])
        result.write_text(json.dumps(dict(scanned=batch, checker_available=True, declarations=report)))
        Path(str(result) + ".names").write_text(json.dumps([mod, [name]]) + "\n" + json.dumps(batch))

    def run_scan(self, inspector, **kw):
        return audit.run_audit(self.root, self.check, "yes", inspector=inspector, checkpoint=self.cache, **kw)

    def test_split_without_skipping_or_replaying_twice(self):
        progress = []
        report = self.run_scan(self.inspect, progress=progress.append)
        self.assertTrue(report["ok"], report)
        self.assertEqual(self.calls, [["A", "B"], ["A"], ["B"]])
        self.assertEqual(report["theorems"][0]["dependencies"], ["B.thm"])
        self.assertEqual(report["batches"], dict(completed=2, total=2, modules_completed=2, modules_total=2, retries=1))
        self.assertEqual([s["modules_completed"] for s in progress], [0, 1])
        self.check.assert_called_once_with("lake", "env", "leanchecker", "--verbose", "A", "B",
                                           replay_modules=["A", "B"])
        self.cache.save_scan.assert_called_once()
        self.cache.save_replay.assert_called_once()

    def test_abort_partial_or_inconsistent_batches(self):
        for reason in ("mapping", "crash", "missing", "wrong", "duplicate", "checker", "imports", "conflict", "dropped", "sorry"):
            def bad(helper, source, result, count):
                self.inspect(helper, source, result, count)
                if source.read_text().strip() == "A":
                    return
                if reason == "mapping":
                    raise audit.MappingFailure("mapping failed")
                if reason == "crash":
                    raise RuntimeError("crash")
                if reason == "missing":
                    result.unlink()
                    return
                data = json.loads(result.read_text())
                if reason == "dropped":
                    data["declarations"]["theorems"] = []
                if reason == "sorry":
                    data["declarations"]["theorems"][0]["axioms"] = ["sorryAx"]
                if reason == "wrong":
                    data["scanned"] = ["A"]
                if reason == "duplicate":
                    data["declarations"]["theorems"][0]["name"] = "A.thm"
                if reason == "checker":
                    data["checker_available"] = False
                if reason == "imports":
                    Path(str(result) + ".names").write_text("")
                if reason == "conflict":
                    Path(str(result) + ".names").write_text('["B", ["A.thm"]]\n["B"]')
                result.write_text(json.dumps(data))

            with self.subTest(reason=reason):
                report = self.run_scan(bad, batch_size=1)
                self.assertFalse(report["ok"])
                self.assertFalse(report["declarations_complete"])
                self.assertEqual(report["batches"]["modules_completed"], 1)
                self.assertEqual(report["leanchecker"], "not_run")
                self.assertTrue(report["errors"])
                self.cache.save_scan.assert_not_called()
                self.check.assert_not_called()

    def test_auto_size_and_override(self):
        self.assertEqual(resources.audit_batch_size({"max_map_count": 65530}), 512)
        self.assertEqual(resources.audit_batch_size({}, "128"), 128)
        for value in ("0", "-1", "1.5", "65536", "bad"):
            with self.assertRaises(ValueError):
                resources.audit_batch_size({}, value)
