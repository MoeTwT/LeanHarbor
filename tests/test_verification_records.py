"""M1 scope examples and end-to-end admission with a disposable registry and journal."""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import baseline_revisions
import dashboard
import harbor
from journal import Journal
import proof_guard
import reports
import verification_records as records


class RecordExamples(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.worker = harbor.Harbor({"REPO": "Test/Statements", "BRANCH": "main"}, self.root, self.root)
        self.worker.proof_settings = proof_guard.settings(dict(
            main_theorems="Test.unbounded\nTest.helper", protected_definitions="Test.bound",
            axiom_policy="main", coverage_policy="required", required_modules="Test",
            exclude_paths="Experiments/*"))

    def run_for(self, mode="full"):
        job = self.worker.freeze_job("a" * 40, {"mode": mode})
        return dict(id="d" * 32, job_id=job["job_id"], scope_digest=job["scope_digest"],
                    sha=job["sha"], state="PASS", options=job["options"],
                    admission=records.admission(job), execution={"build_passed": True},
                    audit=dict(declarations_complete=True, ok=True, leanchecker="passed", unfinished_count=0,
                               theorems=[dict(name=t, unfinished=False) for t in job["scope"]["required_theorems"]]))

    def test_modes_scope_and_old_pass(self):
        for mode in harbor.VERIFY_MODES:
            run = self.run_for(mode)
            if mode == "quick":
                run["audit"] = None
            record = json.loads(json.dumps(records.result(run)))
            self.assertEqual(record["scope"]["mode"], mode)
            self.assertEqual(record["scope"]["exclusions"], ["Experiments/*"])
            self.assertEqual(record["scope"]["required_modules"], ["Test"])
            self.assertEqual(record["scope"]["protected_definitions"], ["Test.bound"])
            self.assertEqual(record["state"], "PASS")
            self.assertEqual(record["outcome"], "passed")
            self.assertEqual(record["original_status"], "open")
            self.assertIn("approved_original", record["missing_evidence"])
            self.assertEqual(len(record["target_results"]), 2)
            if mode == "quick":
                self.assertEqual(record["level"], "L1")
                self.assertEqual(record["target_results"][0]["outcome"], "not_run")
        historical = records.result(dict(id="old", state="PASS", audit={"ok": True}))
        self.assertEqual(historical["state"], "PASS")
        for field in ("scope", "level", "outcome"):
            self.assertIsNone(historical[field])
        self.assertEqual(historical["missing_evidence"], ["job_snapshot"])

    def test_empty_missing_partial_and_unrelated_hole(self):
        run = self.run_for()
        run["audit"]["theorems"].pop()
        partial = records.result(run)
        self.assertEqual(partial["outcome"], "policy_violation")
        self.assertEqual([t["declaration"] for t in partial["target_results"]], ["present", "absent"])
        run.update(state="INTERRUPTED")
        run["audit"]["declarations_complete"] = False
        interrupted = records.result(run)
        self.assertEqual(interrupted["outcome"], "verification_incomplete")
        self.assertEqual(interrupted["level"], "L1")
        self.assertEqual(interrupted["target_results"][1]["declaration"], "unknown")
        run = self.run_for("daily")
        run["audit"]["theorems"].append({"name": "Other.hole", "unfinished": True})
        run["audit"].update(ok=False, unfinished_count=1)
        partial = records.result(run)
        self.assertEqual((partial["state"], partial["outcome"]), ("PASS", "proof_incomplete"))
        self.assertTrue(all(t["level"] is None for t in partial["target_results"]))
        self.worker.proof_settings = proof_guard.settings({})
        empty = records.result(self.run_for())
        self.assertEqual(empty["target_results"], [])
        self.assertIn("required_theorems", empty["missing_evidence"])
        self.assertEqual(empty["original_status"], "unknown")

    def test_bounded_result_cannot_close_unbounded_original_and_timeout_is_not_rejection(self):
        run = self.run_for()
        run["state"] = "FAIL"
        run["failure"] = {"kind": "timeout"}
        self.assertEqual(records.result(run)["outcome"], "verification_incomplete")
        run["failure"]["kind"] = "replay_rejected"
        self.assertEqual(records.result(run)["outcome"], "proof_rejected")
        run["audit"]["policy"] = dict(guard=dict(changes=[dict(
            name="Test.unbounded", status="changed", before={"type": "∀ n : Nat, P n"},
            after={"type": "∀ n : Nat, n ≤ 100 → P n"})]))
        result = records.result(run)
        self.assertEqual(result["outcome"], "statement_changed")
        self.assertEqual(result["target_results"][0]["outcome"], "statement_changed")
        self.assertEqual(result["original_status"], "open")

    def test_binding_digest_and_tool_identity(self):
        worker = self.worker
        worker.credential_key = "private-key-reference"
        worker.image_digest = "sha256:" + "b" * 64
        job = worker.freeze_job("e" * 40)
        clone = worker.freeze_job("e" * 40, origin="dashboard")
        self.assertNotIn("private-key-reference", json.dumps(job))
        self.assertNotEqual(job["job_id"], clone["job_id"])
        self.assertEqual(job["scope_digest"], clone["scope_digest"])
        self.assertEqual(records.validate(worker, job), [])
        worker.proof_settings["main_theorems"] = "Other.target"
        self.assertEqual(job["scope"]["required_theorems"], ["Test.unbounded", "Test.helper"])
        for k in ("repo", "branch", "scope", "limits", "policy", "tools", "options", "checks", "sha"):
            broken = deepcopy(job)
            broken[k] = None
            with self.subTest(field=k), self.assertRaises(ValueError):
                records.validate(worker, broken)
        worker.image_digest = None
        with self.assertRaises(ValueError):
            records.validate(worker, job)


class AdmissionIntegration(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.registry = self.root / "projects.json"
        self.enterContext(patch.dict(os.environ, REPORT_ROOT=str(self.root), JOURNAL_ROOT=str(self.root),
                                     REPO="OWNER/REPO", LEAN_NUM_THREADS="6"))
        for module in (dashboard, harbor):
            self.enterContext(patch.object(module, "REGISTRY", self.registry))
        self.config = dict(repo="Example/Proofs", branch="main", main_theorems="Example.original",
                           verify_mode="full", axiom_policy="main", targets="Original",
                           checks="one.sh", timeout_seconds="900", warning_policy="all")
        self.project = dashboard.update("add", self.config)
        self.sha = "a" * 40
        self.db = Journal()
        self.ident = self.project["id"]

    def worker(self):
        entry, = harbor.projects(self.registry)
        worker = harbor.from_project(entry)
        worker.registry_entry = entry
        worker.source = self.root / "mirror.json"
        harbor.record(worker.source, "SYNC", self.sha, request=worker.request)
        return worker

    def seed(self, digit):
        worker = self.worker()
        commit = digit * 40
        self.db.publish(self.ident, commit, "", [(commit, "trusted")], [])
        rid, _, _ = self.db.claim(worker, commit)
        audit = dict(ok=True, statements=[dict(name="Example.original", kind="theorem",
                                              type="∀ n : Nat, n = n", fingerprint=digit * 64)])
        self.db.finish(rid, "PASS", 1, "", audit, "")
        return rid

    def test_restart_keeps_revisions_and_limits_without_policy_bleed(self):
        first, second = self.seed("1"), self.seed("2")
        a = dashboard.change_baseline(dict(self.project, action="lock", run_id=first))["baseline_parent"]
        old = self.worker()
        self.db.publish(self.ident, self.sha, old.request, [(self.sha, "auto A")], [],
                        snapshot=old.freeze_job)
        interruption = self.db.claim(old, self.sha)[0]
        self.db.recover()
        self.assertEqual(self.db.detail(interruption)["state"], "INTERRUPTED")
        ticket = dashboard.verify_request(dict(repo=old.repo, branch=old.branch, sha=self.sha))
        b = dashboard.change_baseline(dict(self.project, action="replace", run_id=second,
                                           expected_parent=a, reason="Recheck original"))["baseline_parent"]
        dashboard.update("edit", self.config | self.project | dict(verify_mode="daily", targets="New",
                         checks="two.py", warning_policy="project", axiom_policy="all",
                         timeout_seconds="120", lean_num_threads="1"))
        with patch("harbor.run") as command:
            old.sync_once()
            self.assertFalse(old.verify_once())
            command.assert_not_called()
        fresh = self.worker()
        dashboard.update("run", dict(self.project, sha=self.sha))
        waiting = dashboard.queue_status(self.ident)["jobs"]
        self.assertEqual([t["options"]["mode"] for t in waiting], ["full", "daily", "full"])
        requests = self.db.requested(self.ident)
        self.db.publish(self.ident, self.sha, fresh.request, [],
                        [("manual", r["seq"]) for r in requests], snapshot=fresh.freeze_job)
        seen = []
        def observe(sha):
            seen.append((fresh.proof_baseline["revision_id"], fresh.job_options["targets"],
                         fresh.proof_settings["axiom_policy"], fresh.warning_policy,
                         fresh.checks[0][-1], fresh.timeout, fresh.limits["lean_num_threads"]))
        plan = dict(build_threads=1, replay_threads=1, reasons=["memory_limit"],
                    memory_limit_bytes=2 << 30, available_memory_bytes=1 << 30, max_map_count=65536)
        with patch.object(fresh, "build", side_effect=observe), patch("resources.plan", return_value=plan):
            runs = []
            for _ in range(3):
                self.assertTrue(fresh.verify_once())
                runs.append(Journal().detail(fresh.run_id))
                self.assertEqual(fresh.proof_baseline["revision_id"], b)
                self.assertEqual(fresh.checks[0][-1], "two.py")
        self.assertEqual(seen, [(a, "Original", "main", "all", "one.sh", 120, 1),
                                (b, "New", "all", "project", "two.py", 120, 1),
                                (a, "Original", "main", "all", "one.sh", 120, 1)])
        self.assertEqual(self.db.ticket(ticket["request"])["run_id"], runs[0]["id"])
        self.assertEqual(runs[2]["retry_from"], interruption)
        self.assertEqual(runs[2]["job_id"], self.db.detail(interruption)["job_id"])
        self.assertNotEqual(runs[0]["scope_digest"], runs[1]["scope_digest"])
        for run, expected in zip(runs, [a, b, a]):
            self.assertEqual(run["limits"]["timeout_seconds"], 120)
            self.assertEqual(run["admission"]["scope"]["baseline_revision"], expected)
            self.assertEqual(run["execution"]["resource_plan"]["memory_limit_bytes"], 2 << 30)
            if expected == a:
                self.assertIn("timeout_seconds", run["execution"]["resource_plan"]["tightened"])
            detail = dashboard.report(run["id"])
            self.assertEqual(detail["verification"]["scope"]["baseline_revision"], expected)
            self.assertNotIn("statements", run["admission"])
            private = json.loads(reports.render(run, "json"))["report"]
            self.assertEqual(private["verification"], detail["verification"])
            self.assertNotIn(a, reports.render(run, "json", redacted=True).decode())
        token = self.db.clear_history({}, b"test")["token"]
        self.db.clear_history({}, b"test", token)
        entry, = harbor.projects(self.registry)
        for rid in (a, b):
            record = baseline_revisions.revision(self.registry, entry, rid)
            self.assertEqual(record["snapshot"]["protection"], "explicit")

    def test_revocation_precedes_fetch_and_claim(self):
        worker = self.worker()
        self.db.publish(self.ident, self.sha, worker.request, [(self.sha, "waiting")], [],
                        snapshot=worker.freeze_job)
        dashboard.save([dict(worker.registry_entry, trust="unknown")])
        with patch("harbor.run") as git, patch.object(worker, "build") as build:
            worker.sync_once()
            self.assertFalse(worker.verify_once())
            git.assert_not_called()
            build.assert_not_called()
        self.assertEqual(self.db.pending(self.ident), 1)
        with self.assertRaises(ValueError):
            dashboard.verify_request(dict(repo=worker.repo, branch=worker.branch, sha=self.sha))
        with self.assertRaises(ValueError):
            dashboard.update("run", dict(self.project, files=[]))

    def test_scope_cannot_be_replaced_by_a_live_progress_file(self):
        worker = self.worker()
        self.db.publish(self.ident, self.sha, worker.request, [(self.sha, "tip")], [],
                        snapshot=worker.freeze_job)
        rid = self.db.claim(worker, self.sha)[0]
        forged = {"scope": {"sha": self.sha, "required_theorems": []}}
        self.db.stage(rid, "audit", {"admission": forged})
        self.db.finish(rid, "INTERRUPTED", 1, "", None, "")
        detail = dashboard.report(rid)
        self.assertEqual(detail["verification"]["scope"]["required_theorems"], ["Example.original"])
        with self.db.db(True) as db:
            db.execute("DELETE FROM job_snapshots WHERE job_id=?", (detail["job_id"],))
        damaged = dashboard.report(rid)
        self.assertIsNone(damaged["admission"])
        self.assertIsNone(damaged["verification"]["scope"])
        self.assertEqual(damaged["state"], "INTERRUPTED")
