"""Durable queue policy, run scope and cancellation races."""
import concurrent.futures
import json
from pathlib import Path
from types import SimpleNamespace
import sqlite3
import tempfile
import unittest

from journal import Journal, SCHEMA


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.journal = Journal(self.root)
        self.project = "a" * 20
        self.worker = SimpleNamespace(ident=self.project, repo="Test/One", branch="main", limits={})

    def publish(self, commits, policy="all", tip=None):
        tip = tip or commits[-1]
        self.journal.publish(self.project, tip, "g", [(c, "commit " + c) for c in commits],
                             [("ticket", r["seq"]) for r in self.journal.requested(self.project)], policy)

    def shas(self):
        return [j["sha"] for j in self.journal.queue(self.project)]

    def test_migrate_shared_v3_journal(self):
        with sqlite3.connect(self.journal.path) as db:
            db.executescript(SCHEMA + "PRAGMA user_version=3;")
            db.execute("INSERT INTO jobs(project,sha,state) VALUES(?, 'B', 'QUEUED')", (self.project,))
            db.execute("""INSERT INTO runs(id,project,repo,branch,sha,subject,attempt,state,started,stage)
                          VALUES('old',?,'Test/One','main','A','Before upgrade',1,'PASS',1,'done')""",
                       (self.project,))
        db.close()
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            self.assertEqual(list(pool.map(lambda _: self.shas(), range(3))), [["B"]] * 3)
        self.assertIsNone(self.journal.detail("old")["options"])
        self.assertEqual(self.journal.claim(self.worker, "B")[1], "B")
        with self.journal.db() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 7)

    def test_request_priority_moves_before_sync_and_restart(self):
        self.publish("AB")
        ticket = self.journal.enqueue(self.project, "C", {"mode": "quick", "targets": "M"})
        c, a, b = self.journal.queue(self.project)
        self.assertEqual(c["request"], ticket["request"])
        self.journal.control(self.project, "top", b["seq"])
        self.assertEqual(self.shas(), list("BCA"))
        self.journal.control(self.project, "down", c["seq"])
        self.assertEqual(self.shas(), list("BAC"))
        self.journal.control(self.project, "up", a["seq"])
        self.publish("D")
        self.journal = Journal(self.root)
        self.assertEqual(self.shas(), list("ABCD"))
        for name in "ABCD":
            rid, sha, _ = self.journal.claim(self.worker, "D")
            self.assertEqual(sha, name)
            self.assertEqual(self.worker.job_options["mode"], "quick" if name == "C" else "inherit")
            self.assertEqual(self.journal.queue(self.project)[0]["options"], self.worker.job_options)
            self.journal.finish(rid, "PASS", 42, "", None, "")
        self.assertEqual(self.journal.ticket(ticket["request"])["state"], "PASS")

    def test_policy_changes_do_not_modify_requested_or_running_jobs(self):
        self.publish("ABC")
        rid = self.journal.claim(self.worker, "C")[0]
        self.journal.enqueue(self.project, "A", {"mode": "full"})
        self.publish("DE", "hybrid")
        modes = lambda: [j["options"].get("mode") for j in self.journal.queue(self.project)]
        self.assertEqual(modes(), ["inherit", "full", "quick", "quick", "quick", None])
        self.publish("", "all", "E")
        self.assertEqual(modes(), ["inherit", "full", None, None, None, None])
        self.publish("FG", "latest")
        self.publish("G", "latest")
        self.assertEqual(self.shas(), list("AAG"))
        self.publish("HI", "manual")
        self.assertEqual(self.shas(), list("AA"))
        self.assertFalse(self.journal.cancelled(rid))
        self.assertEqual(self.journal.tip(self.project)["sha"], "I")
        self.worker.queue_policy = "manual"
        self.journal.finish(rid, "PASS", 2, "", None, "")
        self.assertEqual(self.journal.claim(self.worker, "I")[1], "A")
        self.assertEqual(self.worker.job_options["mode"], "full")

    def test_clear_waiting_and_guard_against_stale_sync(self):
        self.publish("AB")
        rid = self.journal.claim(self.worker, "B")[0]
        ticket = self.journal.enqueue(self.project, "C")
        self.journal.enqueue("other", "C")
        seq = self.journal.requested(self.project)[0]["seq"]
        self.assertEqual(self.journal.control(self.project, "clear")["affected"], 2)
        self.journal.publish(self.project, "C", "g", [], [("late sync", seq)])
        self.assertEqual(self.shas(), ["A"])
        self.assertFalse(self.journal.cancelled(rid))
        self.assertEqual(self.journal.ticket(ticket["request"])["state"], "CANCELLED")
        self.assertEqual(self.journal.pending("other"), 1)
        self.assertEqual(self.journal.pending(self.project), 1)
        self.assertIsNone(self.journal.claim(self.worker, "C"))

    def test_cancel_waiting_and_refuse_wrong_run_or_wrong_project(self):
        self.publish("AB")
        a, b = self.journal.queue(self.project)
        self.journal.control(self.project, "cancel", b["seq"])
        rid = self.journal.claim(self.worker, "B")[0]
        for args in [("other", "cancel", a["seq"], rid), (self.project, "cancel", b["seq"], rid),
                     (self.project, "cancel", a["seq"]), (self.project, "cancel", a["seq"], "stale"),
                     (self.project, "top", a["seq"]), (self.project, "cancel", True, rid),
                     (self.project, "unknown", a["seq"]), (self.project, "clear", a["seq"])]:
            with self.assertRaises(ValueError):
                self.journal.control(*args)
        self.assertFalse(self.journal.cancelled(rid))
        self.journal.finish(rid, "PASS", 5, "", None, "")
        with self.assertRaises(ValueError):
            self.journal.control(self.project, "cancel", run_id=rid)
        self.assertIsNone(self.journal.claim(self.worker, "B"))

    def test_accepted_cancellation_wins_late_finish_and_is_clearable(self):
        self.publish("A")
        rid = self.journal.claim(self.worker, "A")[0]
        self.journal.control(self.project, "cancel", run_id=rid)
        self.assertTrue(self.journal.cancelled(rid))
        self.assertTrue(self.journal.queue(self.project)[0]["cancel_requested"])
        self.assertEqual(self.journal.finish(rid, "PASS", 11, "tail", {}, ""), "CANCELLED")
        self.assertEqual(self.journal.detail(rid)["state"], "CANCELLED")
        self.assertEqual(self.journal.detail(rid)["log"], "tail\nCANCELLED  Cancelled by user\n")
        self.assertIsNone(self.journal.claim(self.worker, "A"))
        filters = {"state": "CANCELLED"}
        self.assertEqual(self.journal.history(filters)["total"], 1)
        token = self.journal.clear_history(filters, b"key")["token"]
        self.assertEqual(self.journal.clear_history(filters, b"key", token)["deleted"], 1)

    def test_cancel_then_restart_does_not_requeue(self):
        self.publish("A")
        rid = self.journal.claim(self.worker, "A")[0]
        report = self.root / (self.project + ".json")
        report.write_text(json.dumps({"state": "RUNNING", "run_id": rid}))
        self.journal.control(self.project, "cancel", run_id=rid)
        self.journal.recover(self.root)
        self.assertEqual(self.journal.detail(rid)["state"], "CANCELLED")
        self.assertEqual(json.loads(report.read_text())["state"], "CANCELLED")
        self.assertEqual(self.shas(), [])
        self.assertIsNone(self.journal.claim(self.worker, "A"))

    def test_stale_cancel_cannot_target_retried_run(self):
        self.publish("A")
        first = self.journal.claim(self.worker, "A")[0]
        seq = self.journal.queue(self.project)[0]["seq"]
        self.journal.recover()
        second = self.journal.claim(self.worker, "A")[0]
        self.assertNotEqual(first, second)
        with self.assertRaises(ValueError):
            self.journal.control(self.project, "cancel", seq, first)
        self.assertFalse(self.journal.cancelled(second))
        self.assertEqual(self.journal.detail(first)["state"], "INTERRUPTED")

    def test_effective_run_options_keep_full_result_distinct(self):
        self.worker.resolve_options = lambda options: dict(mode="full", targets="", fail_fast=False) | options
        for options in [{}, {"mode": "quick"}, {"mode": "paper", "targets": "Only.One"}]:
            self.journal.enqueue(self.project, "A", options)
            self.publish("", "manual", "A")
            rid = self.journal.claim(self.worker, "A")[0]
            self.journal.finish(rid, "PASS", 11, "", None, "")
            self.assertEqual(self.journal.detail(rid)["options"], self.worker.job_options)
            if not options:
                full = rid
        self.assertEqual(self.journal.latest_full(self.project, "A")["id"], full)
        self.assertIsNone(self.journal.latest_full(self.project, "B"))
        self.assertFalse(self.journal.history({})["runs"][0]["options"]["fail_fast"])
