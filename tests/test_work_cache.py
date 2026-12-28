import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import work_cache as cache


class CacheTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.registry, self.reports, self.root = [base / p for p in ("registry", "reports", "data")]
        for p in self.registry, self.reports, self.root:
            p.mkdir()
        self.ident, self.other = "a" * 20, "b" * 20
        self.paths = [self.root / self.ident, self.root / (self.ident + "-" + "d" * 12)]
        self.keep = [self.root / self.other, self.root / (self.ident + "-not-a-target"),
                     self.root / "elan", self.root / "leanharbor-paper-example"]
        for p in self.paths + self.keep:
            (p / ".lake/build").mkdir(parents=True)
            (p / ".lake/build/output").write_bytes(b"x" * 8192)
            (p / ".lake/packages").mkdir()
            (p / ".lake/packages/lib").write_bytes(b"y" * 4096)
            (p / "source.lean").write_text("example : True := trivial")
        self.worker = cache.Worker(self.registry, self.reports, self.root)
        self.tick()

    def tick(self):
        self.worker.poll([self.ident, self.other])
        self.live(self.worker.heartbeat())

    def live(self, epoch):
        cache._write(self.reports / "verifier-memory.json", dict(timestamp=int(time.time()), cache_epoch=epoch))

    def api(self, action, ident=None, key=b"session", **data):
        return cache.dashboard(dict(id=ident or self.ident, action=action, **data),
                               self.registry, self.reports, key)

    def task(self, action="scan", **data):
        job = self.api(action, **data)
        self.assertEqual(job["state"], "pending", job)
        self.assertEqual(self.api("status", request=job["request"])["state"], "pending")
        self.tick()
        return self.api("status", request=job["request"])

    def test_both_scopes_and_shared_data(self):
        ready = self.task()
        self.assertEqual(ready["state"], "ready")
        usage = ready["usage"]
        self.assertEqual(usage["variants"], 2)
        for name in ("build", "dependencies", "other", "toolchains", "free", "capacity"):
            self.assertGreater(usage[name], 0)
        self.assertEqual(usage["total"], usage["build"] + usage["dependencies"] + usage["other"])
        result = self.task("clear", scope="build", token=ready["token"])
        self.assertEqual(result["state"], "done")
        self.assertGreater(result["freed"], 0)
        self.assertEqual(result["usage"]["build"], 0)
        for p in self.paths:
            self.assertFalse((p / ".lake/build").exists())
            self.assertTrue((p / ".lake/packages/lib").is_file())
            self.assertTrue((p / "source.lean").is_file())
        done = self.task("clear", scope="project", token=result["token"])
        self.assertEqual(done["usage"]["total"], 0)
        self.assertEqual(done["usage"]["variants"], 0)
        self.assertEqual(done["usage"]["toolchains"], usage["toolchains"])
        self.assertFalse(any(p.exists() for p in self.paths))
        self.assertTrue(all((p / ".lake/build/output").is_file() for p in self.keep))
        self.assertEqual(self.api("clear", scope="project", token=ready["token"])["state"], "stale")

    def test_fail_closed_against_stale_and_cross_session_previews(self):
        ready = self.task()
        command = dict(scope="project", token=ready["token"])
        self.assertEqual(self.api("clear", self.other, **command)["state"], "stale")
        self.assertEqual(self.api("clear", key=b"another", **command)["state"], "stale")
        self.assertEqual(self.api("clear", scope="project", token="0"*64)["state"], "stale")
        (self.paths[1] / ".lake/build/new").write_bytes(b"fresh output")
        self.assertEqual(self.task("clear", **command)["state"], "stale")
        self.assertTrue(all(p.exists() for p in self.paths))
        ready = self.task()
        with patch("work_cache.time.monotonic", return_value=time.monotonic() + cache.PREVIEW_TTL + 5):
            self.assertEqual(self.task("clear", scope="project", token=ready["token"])["state"], "stale")
        self.assertTrue(all(p.exists() for p in self.paths))

    def test_offline_overlap_busy_restart_and_removed_project(self):
        self.live(None)
        self.assertEqual(self.api("scan")["state"], "busy")
        (self.reports / "verifier-memory.json").unlink()
        self.assertEqual(self.api("scan")["state"], "offline")
        self.tick()
        ready = self.task()
        task = self.api("clear", scope="project", token=ready["token"])
        self.assertEqual(self.api("scan", self.other)["state"], "busy")
        self.worker.invalidate()
        self.tick()
        self.assertEqual(self.api("status", request=task["request"])["state"], "stale")
        ready = self.task()
        task = self.api("clear", scope="project", token=ready["token"])
        self.worker.poll([self.other])
        self.assertEqual(self.api("status", request=task["request"])["state"], "stale")
        self.assertTrue(all(p.exists() for p in self.paths))

    def test_active_scan_outlives_submission_window(self):
        job = self.api("scan")
        self.worker.active = True
        cache._write(self.reports / cache.RESULT, dict(id=self.ident, epoch=self.worker.epoch,
                                                     request=job["request"], state="scanning"))
        with patch("work_cache.time.time", return_value=time.time() + 60):
            self.live(self.worker.heartbeat())
            self.assertEqual(self.api("status", request=job["request"])["state"], "scanning")
            self.assertEqual(self.api("scan", self.other)["state"], "busy")

    def test_no_paths_or_arbitrary_scopes(self):
        for data in [dict(scope="all",token="0"*64),dict(scope="../elan",token="0"*64),
                     dict(scope="project", token="0"*64, path="/data"),dict(scope="build",token=None)]:
            with self.assertRaises(ValueError):
                self.api("clear", **data)
        for bad in ["..", self.ident + "/..", "elan"]:
            with self.assertRaises(ValueError):
                self.api("scan", bad)
        self.assertFalse((self.registry / cache.REQUEST).exists())

    def test_symbolic_links_cannot_redirect_cleanup(self):
        target = self.keep[0] / ".lake/build/output"
        (self.paths[0] / ".lake/build/pointer").symlink_to(target.parent)
        (self.paths[1] / "link").symlink_to(target)
        result = self.task("clear", scope="build", token=self.task()["token"])
        self.assertEqual(result["state"], "done")
        self.assertTrue(target.exists())
        (self.paths[0] / ".lake/build").symlink_to(target.parent)
        self.assertEqual(self.task()["state"], "error")
        (self.paths[0] / ".lake/build").unlink()
        (self.paths[0] / ".lake").rename(self.paths[0] / "renamed")
        (self.paths[0] / ".lake").symlink_to(target.parent.parent)
        self.assertEqual(self.task()["state"], "error")
        self.assertTrue(target.exists())
        (self.paths[0] / ".lake").unlink()
        self.paths[1].rename(self.root / "elsewhere")
        self.paths[1].symlink_to(self.keep[0])
        self.assertEqual(self.task()["state"], "error")
        self.assertTrue(target.exists())

    def test_hardlinks_and_rejected_deletion(self):
        p = self.paths[0] / ".lake/build/output"
        old = self.task()["usage"]
        os.link(p, p.with_name("alias"))
        ready = self.task()
        self.assertLess(ready["usage"]["build"] - old["build"], p.stat().st_blocks * 512)
        with patch("work_cache.shutil.rmtree", side_effect=PermissionError("denied")):
            self.assertEqual(self.task("clear", scope="project", token=ready["token"])["state"], "error")
        self.assertTrue(p.exists())
        self.assertEqual(self.task()["state"], "ready")
