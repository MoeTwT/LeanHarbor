"""Admission, recovery and provenance in a disposable SQLite journal."""
import hashlib
import json
import secrets
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest

from journal import Journal, SCHEMA
import reports


class JobSnapshotsTest(unittest.TestCase):
    project = "a" * 20
    sha = "b" * 40

    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.db = Journal(self.root)
        self.worker = SimpleNamespace(ident=self.project, repo="Example/Private", branch="main",
                                      limits={"memory": 8})
        self.worker.resolve_options = lambda options: self.fail("Re-resolved a frozen job")

    def freeze(self, commit, options, revision="A"):
        resolved = dict(mode="full", targets="Demo", strict=True, fail_fast=False, leanchecker="yes")
        resolved.update(options)
        if resolved["mode"] == "quick":
            resolved.update(strict=False, leanchecker="no")
        data = dict(schema="leanharbor.job/v1", project=self.project, sha=commit, options=resolved,
                    baseline={"revision_id": revision, "statement": "private-original"},
                    checks=[["python3", "private-script.py"]], limits={"memory": 8})
        digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        return dict(data, scope_digest=digest, job_id=secrets.token_hex(16))

    def sync(self):
        requests = [("manual", row["seq"]) for row in self.db.requested(self.project)]
        self.db.publish(self.project, self.sha, "g", [], requests, snapshot=self.freeze)

    def claim(self):
        return self.db.claim(self.worker, self.sha)[0]

    def clear(self, state):
        filters = {"state": state}
        token = self.db.clear_history(filters, b"test")["token"]
        return self.db.clear_history(filters, b"test", token)["deleted"]

    def retained(self):
        with self.db.db() as db:
            return {row[0] for row in db.execute("SELECT job_id FROM job_snapshots")}

    def test_manual_ticket_is_frozen_before_sync_and_raw_inputs_stay_private(self):
        first = self.freeze(self.sha, {})
        ticket = self.db.enqueue(self.project, self.sha, {"mode": "inherit"}, snapshot=first)
        first["options"]["targets"] = "Changed"
        first["baseline"]["revision_id"] = "Changed"
        self.db = Journal(self.root)
        row, = self.db.requested(self.project)
        self.assertEqual(json.loads(row["options"])["targets"], "Demo")
        self.assertEqual(row["scope_digest"], first["scope_digest"])
        self.assertNotIn("payload", row.keys())
        latest = self.freeze(self.sha, {"mode": "quick"}, "B")
        self.db.enqueue(self.project, self.sha, snapshot=latest)
        self.sync()
        queue = self.db.queue(self.project)
        self.assertEqual([r["job_id"] for r in queue], [first["job_id"], latest["job_id"]])
        self.assertEqual([r["options"]["mode"] for r in queue], ["full", "quick"])
        rid = self.claim()
        self.worker.job_snapshot["baseline"]["revision_id"] = "Mutated after claim"
        stored = self.db.job_snapshot(rid)
        self.assertEqual(stored["baseline"]["revision_id"], "A")
        self.assertEqual(stored["options"]["targets"], "Demo")
        self.assertEqual(self.db.ticket(ticket["request"])["run_id"], rid)
        self.db.finish(rid, "PASS", 1, "", None, "")
        detail = self.db.detail(rid)
        self.assertEqual(detail["job_id"], first["job_id"])
        self.assertEqual(detail["scope_digest"], first["scope_digest"])
        self.assertIsNone(detail["retry_from"])
        for payload in (queue, detail, self.db.history({}), self.db.ticket(ticket["request"])):
            self.assertNotIn("private-", json.dumps(payload))
        for fmt in ("html", "md", "json", "svg"):
            output = reports.render(detail, fmt, redacted=True)
            for marker in ("private-", first["job_id"], first["scope_digest"], self.worker.repo):
                self.assertNotIn(marker.encode(), output)
        self.assertEqual(self.db.job_snapshot(self.claim()), latest)

    def test_auto_hybrid_overrides_freeze_and_latest_deduplicates_by_scope(self):
        old = "c" * 40
        self.db.publish(self.project, self.sha, "g", [(old, "old"), (self.sha, "tip")], [],
                        policy="hybrid", snapshot=self.freeze)
        self.sync()
        queue = self.db.queue(self.project)
        self.assertEqual([j["options"]["mode"] for j in queue], ["quick", "full"])
        for revision in ("A", "B", "B"):
            self.db.publish(self.project, self.sha, revision, [(self.sha, "tip")], [], policy="latest",
                            snapshot=lambda sha, opts: self.freeze(sha, opts, revision))
        first, second = self.db.queue(self.project)
        self.assertEqual(first["job_id"], queue[1]["job_id"])
        self.assertNotEqual(first["job_id"], second["job_id"])
        # The superseded non-tip never ran. Only the two distinct pending scopes need storage.
        self.assertEqual(self.retained(), {first["job_id"], second["job_id"]})
        for expected in ("A", "B"):
            rid = self.claim()
            self.assertEqual(self.db.job_snapshot(rid)["baseline"]["revision_id"], expected)
            self.db.finish(rid, "PASS", 1, "", None, "")

    def test_only_an_accepted_identical_request_can_replace_an_automatic_check(self):
        for digit, cancel, different, count in [("1", False, False, 1), ("2", True, False, 1),
                                                ("3", False, True, 2)]:
            commit = digit * 40
            job = self.freeze(commit, {}, "B" if different else "A")
            self.db.enqueue(self.project, commit, snapshot=job)
            seq = self.db.requested(self.project)[0]["seq"]
            if cancel:
                self.db.control(self.project, "cancel", seq)
            self.db.publish(self.project, commit, "g", [(commit, "tip")], [("request", seq)],
                            snapshot=self.freeze)
            rows = [r for r in self.db.queue(self.project) if r["sha"] == commit]
            self.assertEqual(len(rows), count)
            self.assertEqual(bool(rows[0]["request"]), not cancel)

    def test_recovery_and_automatic_retry_keep_snapshot_and_actual_limits(self):
        self.db.publish(self.project, self.sha, "g", [(self.sha, "tip")], [], snapshot=self.freeze)
        first = self.claim()
        original = self.db.job_snapshot(first)
        self.db = Journal(self.root)
        self.db.recover()
        self.assertEqual(self.db.detail(first)["state"], "INTERRUPTED")

        def tighten(snapshot):
            self.assertEqual(snapshot["limits"]["memory"], 8)
            self.worker.limits = {"memory": 4}

        self.worker.apply_job_snapshot = tighten
        second = self.claim()
        self.assertEqual(self.worker.recovered_from, first)
        self.assertEqual(self.db.detail(second)["retry_from"], first)
        self.db.finish(second, "FAIL", 1, "", None, "")
        with self.db.db(True) as db:
            db.execute("UPDATE jobs SET due=0 WHERE run_id=?", (second,))
        third = self.claim()
        self.assertIsNone(self.worker.recovered_from)
        self.assertEqual(self.worker.retry_from, second)
        self.assertEqual(self.db.detail(third)["retry_from"], second)
        for attempt, rid in enumerate((first, second, third), start=1):
            self.assertEqual(self.db.job_snapshot(rid), original)
            self.assertEqual(self.db.detail(rid)["attempt"], attempt)
            self.assertEqual(self.db.detail(rid)["limits"]["memory"], 8 if attempt == 1 else 4)

    def test_manual_retry_links_only_a_completed_run_of_the_same_project_and_sha(self):
        self.db.publish(self.project, self.sha, "g", [(self.sha, "tip")], [], snapshot=self.freeze)
        first = self.claim()
        updated = self.freeze(self.sha, {}, "B")
        with self.assertRaises(ValueError):
            self.db.enqueue(self.project, self.sha, snapshot=updated, retry_from=first)
        self.db.finish(first, "FAIL", 1, "", None, "")
        for project, sha, parent in (("other", self.sha, first), (self.project, "a" * 40, first),
                                     (self.project, self.sha, "f" * 32), (self.project, self.sha, [])):
            with self.assertRaises(ValueError):
                self.db.enqueue(project, sha, retry_from=parent)
        self.db.enqueue(self.project, self.sha, snapshot=updated, retry_from=first)
        self.sync()
        second = self.claim()
        self.assertEqual(self.db.detail(second)["retry_from"], first)
        self.assertEqual(self.db.detail(second)["attempt"], 1)
        self.assertNotEqual(self.db.detail(first)["job_id"], self.db.detail(second)["job_id"])
        self.assertEqual(self.db.job_snapshot(second), updated)

    def test_failed_admission_rolls_back_snapshots_tickets_and_tip(self):
        first = self.freeze(self.sha, {})
        with self.db.db(True) as db:
            db.execute("""CREATE TRIGGER fail_ticket BEFORE INSERT ON jobs
                          BEGIN SELECT RAISE(ABORT, 'interrupted'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.enqueue(self.project, self.sha, snapshot=first)
        with self.db.db(True) as db:
            db.execute("DROP TRIGGER fail_ticket")
            self.assertEqual(db.execute("SELECT count(*) FROM job_snapshots").fetchone()[0], 0)
        self.db.enqueue(self.project, self.sha, snapshot=first)
        row, = self.db.requested(self.project)
        with self.assertRaises(ValueError):
            self.db.publish(self.project, self.sha, "g", [(self.sha, "valid"), ("bad", "invalid")],
                            [("manual", row["seq"])], snapshot=self.freeze)
        self.assertIsNone(self.db.tip(self.project))
        self.assertEqual(len(self.db.requested(self.project)), 1)
        with self.db.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM job_snapshots").fetchone()[0], 1)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE job_snapshots SET scope_digest='different'")

    def test_corrupt_missing_and_rejected_inputs_do_not_block_other_tickets(self):
        jobs = [self.freeze(self.sha, {}, revision) for revision in ("A", "B", "C", "D")]
        tickets = [self.db.enqueue(self.project, self.sha, snapshot=job)["request"] for job in jobs]
        self.sync()
        with self.db.db(True) as db:
            db.execute("DROP TRIGGER immutable_job_snapshot")
            db.execute("UPDATE job_snapshots SET payload=x'00' WHERE job_id=?", (jobs[0]["job_id"],))
            db.execute("DELETE FROM job_snapshots WHERE job_id=?", (jobs[1]["job_id"],))

        def validate(snapshot):
            if snapshot["baseline"]["revision_id"] == "C":
                raise ValueError("private-invalid-input")

        self.worker.apply_job_snapshot = validate
        rid = self.claim()
        self.assertEqual(self.db.job_snapshot(rid), jobs[3])
        self.assertEqual(self.db.history({})["total"], 1)
        for ticket in tickets[:3]:
            row = self.db.ticket(ticket)
            self.assertEqual(row["state"], "ERROR")
            self.assertNotIn("private-", row["error"])

    def test_cleanup_preserves_recovery_and_retry_then_drops_terminal_payload(self):
        self.db.publish(self.project, self.sha, "g", [(self.sha, "tip")], [], snapshot=self.freeze)
        original = self.db.job_snapshot(self.claim())
        self.db.recover()
        self.assertEqual(self.clear("INTERRUPTED"), 1)
        second = self.claim()
        self.assertEqual(self.db.job_snapshot(second), original)
        self.db.finish(second, "FAIL", 1, "", None, "")
        self.assertEqual(self.clear("FAIL"), 1)
        with self.db.db(True) as db:
            db.execute("UPDATE jobs SET due=0 WHERE state='FAIL'")
        third = self.claim()
        self.assertEqual(self.db.job_snapshot(third), original)
        self.db.finish(third, "FAIL", 1, "", None, "")
        self.assertEqual(self.clear("FAIL"), 1)
        self.assertEqual(self.retained(), set())
        with self.db.db() as db:
            self.assertEqual(db.execute("SELECT job_id FROM jobs").fetchone()[0], original["job_id"])

    def test_cancelled_and_rejected_unstarted_jobs_leave_no_private_payload(self):
        self.db.enqueue(self.project, self.sha, snapshot=self.freeze(self.sha, {}))
        row, = self.db.requested(self.project)
        self.db.reject([row["seq"]], "not reachable")
        self.assertEqual(self.retained(), set())
        self.db.publish(self.project, self.sha, "g", [(self.sha, "tip")], [], snapshot=self.freeze)
        self.db.control(self.project, "clear")
        self.assertEqual(self.retained(), set())

    def test_cleanup_keeps_unselected_attempts_and_unrelated_pending_jobs(self):
        self.db.publish(self.project, self.sha, "g", [(self.sha, "tip")], [], snapshot=self.freeze)
        first = self.claim()
        original = self.db.job_snapshot(first)
        self.db.recover()
        second = self.claim()
        self.db.finish(second, "PASS", 1, "", None, "")
        pending = self.freeze(self.sha, {}, "B")
        self.db.enqueue(self.project, self.sha, snapshot=pending)
        self.assertEqual(self.clear("PASS"), 1)
        self.assertIsNone(self.db.job_snapshot(second))
        self.assertEqual(self.db.job_snapshot(first), original)
        self.assertEqual(self.clear("INTERRUPTED"), 1)
        self.assertEqual(self.retained(), {pending["job_id"]})
        self.sync()
        self.assertEqual(self.db.job_snapshot(self.claim()), pending)

    def test_upgrade_preserves_unknown_legacy_inputs_and_runs_pending_once(self):
        db = sqlite3.connect(self.db.path)
        self.addCleanup(db.close)
        with db:
            db.executescript(SCHEMA + """
                DROP TABLE job_snapshots;
                ALTER TABLE jobs ADD COLUMN options TEXT;
                ALTER TABLE jobs ADD COLUMN position INTEGER;
                ALTER TABLE jobs ADD COLUMN cancel_requested INTEGER NOT NULL DEFAULT 0;
                ALTER TABLE runs ADD COLUMN options TEXT;
                ALTER TABLE runs ADD COLUMN execution TEXT;
                ALTER TABLE runs ADD COLUMN failure TEXT;
                ALTER TABLE runs ADD COLUMN log_truncated INTEGER DEFAULT 0;
                PRAGMA user_version=7;
            """)
            db.execute("INSERT INTO jobs(project,sha,state,request) VALUES(?,?,'REQUESTED','old-ticket')",
                       (self.project, self.sha))
            db.execute("""INSERT INTO runs(id,project,repo,branch,sha,subject,attempt,state,started,stage)
                          VALUES('old',?,'Example/Private','main',?,'old',1,'PASS',1,'done')""",
                       (self.project, self.sha))
        self.assertEqual(self.db.detail("old")["state"], "PASS")
        self.assertIsNone(self.db.requested(self.project)[0]["scope_digest"])
        self.sync()
        self.db = Journal(self.root)
        self.worker.resolve_options = lambda opts: {"mode": "daily"}
        rid = self.claim()
        self.assertIsNone(self.worker.job_snapshot)
        self.db.finish(rid, "PASS", 1, "", None, "")
        self.assertIsNone(self.db.claim(self.worker, self.sha))
        for run in ("old", rid):
            self.assertIsNone(self.db.job_snapshot(run))
            for key in ("job_id", "scope_digest", "retry_from"):
                self.assertIsNone(self.db.detail(run)[key])
