"""Whole-phase recovery must never turn partial work into proof evidence."""

from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch

from audit import Cancelled
from checkpoints import Checkpoints


class TestCheckpoints(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.work = root / "work"
        self.prefix = root / "toolchain"
        self.lib = self.work / ".lake/build/lib/lean"
        self.dependency = self.work / ".lake/packages/Dep/.lake/build/lib/lean"
        self.inputs = [self.work / "Mini.lean", self.work / "lake-manifest.json",
                       self.lib / "Mini.olean", self.lib / "Mini.olean.private",
                       self.lib / "Mini.olean.server", self.lib / "Mini.ir",
                       self.dependency / "Dep.olean", self.prefix / "lib/lean/Init.olean",
                       self.prefix / "bin/lean", self.prefix / "bin/lake", self.prefix / "bin/leanchecker"]
        for path in self.inputs:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("abc")
        self.search = os.pathsep.join(map(str, [self.dependency, self.lib, self.prefix / "lib/lean"]))
        self.enterContext(patch.object(Checkpoints, "_probe", side_effect=self.probe))
        self.modules = ["Mini"]
        self.report = dict(modules=self.modules, declarations_complete=True, errors=[],
                           theorem_count=1, theorems=[dict(name="demo", unfinished=False)],
                           unfinished_count=0, unfinished_definitions=[], leanchecker="not_run",
                           policy={"violations": []}, ok=False)

    def probe(self, cmd, *args):
        return self.search if cmd == "lake" else str(self.prefix)

    def cache(self, **changes):
        args = dict(project="demo", sha="abcdef", run_id="scan", context={"threads": 2})
        return Checkpoints(self.work, **(args | changes))

    def saved(self):
        cache = self.cache()
        self.assertIsNone(cache.load(self.modules))
        self.assertTrue(cache.save_scan(self.report, True))
        return cache

    def test_recover_scan_then_replay_with_distinct_provenance(self):
        first = self.saved()
        self.assertFalse(first.path.is_relative_to(self.work))
        second = self.cache(run_id="retry")
        scan = second.load(self.modules)
        self.assertEqual(scan["run_id"], "scan")
        self.assertIsNone(scan["replay_run_id"])
        for field in ("leanchecker", "policy", "ok"):
            self.assertNotIn(field, scan["report"])
        for state in ("failed", "cancelled", "not_run", "unavailable"):
            self.assertFalse(second.save_replay(dict(self.report, leanchecker=state)))
        self.assertIsNone(self.cache().load(self.modules)["replay_run_id"])
        self.assertTrue(second.save_replay(dict(self.report, leanchecker="passed")))
        recovered = self.cache().load(self.modules)
        self.assertEqual((recovered["run_id"], recovered["replay_run_id"]), ("scan", "retry"))

    def test_reject_incomplete_or_invalid(self):
        cache = self.cache()
        cache.load(self.modules)
        for change in (dict(modules=[]), dict(declarations_complete=False), dict(unfinished_count=1),
                       dict(errors=["broken"]), dict(unfinished_definitions=["hole"]), dict(theorem_count=2),
                       dict(theorems=[{"unfinished": True}]), dict(policy={"violations": ["bad"]})):
            self.assertFalse(cache.save_scan(self.report | change, True))
        self.assertFalse(cache.path.exists())
        self.assertTrue(cache.save_scan(self.report, False))
        self.assertFalse(cache.save_replay(dict(self.report, leanchecker="passed")))

    def test_content_changes_invalidate_even_with_preserved_times(self):
        self.saved()
        for path in self.inputs:
            with self.subTest(path=path):
                before = path.stat()
                path.write_text("def")
                os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
                self.assertIsNone(self.cache().load(self.modules))
                path.write_text("abc")
        (self.lib / "Mini.trace").touch()
        self.assertIsNotNone(self.cache().load(self.modules))
        self.assertIsNone(self.cache().load(["Mini", "Next"]))
        for change in (dict(context={"threads": 1}), dict(sha="changed"), dict(project="other")):
            self.assertIsNone(self.cache(**change).load(self.modules))
        self.search = os.pathsep.join(reversed(self.search.split(os.pathsep)))
        self.assertIsNone(self.cache().load(self.modules))

    def test_unsafe_or_changing_inputs_are_not_saved(self):
        cache = self.cache()
        cache.load(self.modules)
        new = self.lib / "Extra.olean"
        new.touch()
        self.assertFalse(cache.save_scan(self.report, True))
        new.unlink()
        new.symlink_to(self.lib / "Mini.olean")
        self.assertIsNone(cache.load(self.modules))
        self.assertFalse(cache.save_scan(self.report, True))
        new.unlink()
        self.search = "/external"
        self.assertIsNone(cache.load(self.modules))
        self.assertFalse(cache.save_scan(self.report, True))

    def test_interrupted_write_and_corruption_are_safe(self):
        cache = self.saved()
        with patch.object(Path, "replace", side_effect=OSError("disk full")):
            self.assertFalse(cache.save_replay(dict(self.report, leanchecker="passed")))
        self.assertIsNone(self.cache().load(self.modules)["replay_run_id"])
        cache.path.write_bytes(cache.path.read_bytes()[:-1])
        self.assertIsNone(self.cache().load(self.modules))

    def test_cancellation_and_timeout_propagate(self):
        self.saved()
        for error in (Cancelled, TimeoutError):
            def stop():
                raise error()
            with self.assertRaises(error):
                self.cache(check=stop).load(self.modules)
            cache = self.cache()
            cache.load(self.modules)
            cache.check = stop
            with self.assertRaises(error):
                cache.save_scan(self.report, True)

    def test_empty_cache_defers_hash_until_success_and_hit_rehashes(self):
        cache = self.cache()
        with patch.object(cache, "_fingerprint", wraps=cache._fingerprint) as fingerprint:
            self.assertIsNone(cache.load(self.modules))
            self.assertEqual(cache.reason, "empty")
            self.assertFalse(cache.save_scan(self.report | {"errors": ["failed"]}, True))
            fingerprint.assert_not_called()
            self.assertTrue(cache.save_scan(self.report, True))
            fingerprint.assert_called_once_with()
        retry = self.cache()
        with patch.object(retry, "_fingerprint", wraps=retry._fingerprint) as fingerprint:
            self.assertIsNotNone(retry.load(self.modules))
            fingerprint.assert_called_once_with()

    def test_cold_scan_rejects_replaced_input_and_search_path(self):
        cache = self.cache()
        cache.load(self.modules)
        path = self.inputs[0]
        before = path.stat()
        replacement = path.with_suffix(".new")
        replacement.write_text("def")
        os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
        replacement.replace(path)
        self.assertFalse(cache.save_scan(self.report, True))
        self.assertFalse(cache.path.exists())
        cache.load(self.modules)
        self.search = os.pathsep.join(reversed(self.search.split(os.pathsep)))
        self.assertFalse(cache.save_scan(self.report, True))
        self.assertFalse(cache.path.exists())

    def test_cold_scan_does_not_publish_if_changed_during_hash(self):
        cache = self.cache()
        cache.load(self.modules)
        fingerprint = cache._fingerprint

        def change():
            key = fingerprint()
            (self.dependency / "Another.olean").touch()
            return key

        with patch.object(cache, "_fingerprint", side_effect=change):
            self.assertFalse(cache.save_scan(self.report, True))
        self.assertFalse(cache.path.exists())
