from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import baseline_revisions as revisions
import dashboard
from journal import Journal


class BaselineRevisions(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.registry = root / "projects.json"
        self.archive = root / "baselines"
        self.enterContext(patch.object(dashboard, "REGISTRY", self.registry))
        self.enterContext(patch.dict(os.environ, JOURNAL_ROOT=str(root)))
        self.journal = Journal()
        self.project = dict(id="a" * 20, repo="Example/Proofs", branch="main",
                            main_theorems="Demo.target", protected_definitions="Demo.bound")
        dashboard.save([self.project])
        self.worker = SimpleNamespace(ident=self.project["id"], repo=self.project["repo"],
                                      branch="main", limits={})
        self.runs = []
        for digit in "123":
            sha = digit * 40
            self.journal.publish(self.worker.ident, sha, "", [(sha, "review")], [])
            rid, _, _ = self.journal.claim(self.worker, sha)
            audit = dict(ok=True, statements=[
                dict(name="Demo.target", kind="theorem", type="Demo.bound > 0", fingerprint="a" * 64),
                dict(name="Demo.bound", kind="definition", type="Nat", value=digit, fingerprint=digit * 64)])
            self.journal.finish(rid, "PASS", 30, "", audit, "")
            self.journal.save_evidence(rid, {"toolchain": "lean-4", "manifest_sha256": "b" * 64,
                                             "manifest": "private", "proof_settings": {
                                                 "axiom_policy": "main", "_credential": "private-key"}})
            self.runs.append(rid)

    def change(self, index=0, action="lock", **fields):
        key = {} if action == "restore" else dict(run_id=self.runs[index])
        return dashboard.change_baseline(dict(id=self.project["id"], action=action, **key, **fields))

    def entry(self):
        return json.loads(self.registry.read_bytes())[0]

    def active(self):
        return revisions.read(self.entry(), self.registry)

    def test_atomic_replacement_and_restore_survive_real_history_clear(self):
        a = self.change(expected_parent=None)["baseline_parent"]
        first = self.active()
        first_bytes = (self.archive / (a + ".json")).read_bytes()
        self.assertEqual(first["revision_id"], a)
        self.assertEqual(first["protection"], "explicit")
        self.assertEqual(revisions.read({"proof_baseline": first}), first)
        b = self.change(1, "replace", expected_parent=a, reason="Correct bound")["baseline_parent"]
        self.assertNotEqual(a, b)
        self.assertEqual(self.active()["revision_id"], b)
        token = self.journal.clear_history({}, b"key")["token"]
        self.journal.clear_history({}, b"key", token)
        self.assertIsNone(self.journal.detail(self.runs[0]))
        self.assertIsNone(self.journal.detail(self.runs[1]))
        details = revisions.history(self.registry, self.entry(), a)
        self.assertEqual(details["active"]["revision_id"], b)
        old = details["revision"]
        self.assertEqual(old["snapshot"]["statements"], first["statements"])
        self.assertEqual(old["environment"]["toolchain"], "lean-4")
        self.assertNotIn("private", json.dumps(details))
        self.assertEqual(old["policy"], {"axiom_policy": "main"})
        self.assertIsNone(old["recursive_graph"])
        self.assertIsNone(old["semantic_review"])
        second = revisions.revision(self.registry, self.entry(), b)
        self.assertEqual(second["parent_id"], a)
        event = details["history"][-1]
        self.assertEqual((event["parent_id"], event["revision_id"], event["actor"], event["reason"]),
                         (a, b, "dashboard-admin", "Correct bound"))
        self.assertEqual(event["changes"], [dict(name="Demo.bound", kind="definition",
                                                 before="1" * 64, after="2" * 64)])
        c = self.change(action="restore", revision_id=a, expected_parent=b,
                        reason="Revert the bound")["baseline_parent"]
        self.assertNotIn(c, (a, b))
        self.assertEqual(self.active()["run_id"], self.runs[0])
        restored = revisions.revision(self.registry, self.entry(), c)
        self.assertEqual((restored["restored_from"], restored["parent_id"]), (a, b))
        self.assertEqual((self.archive / (a + ".json")).read_bytes(), first_bytes)
        with self.assertRaisesRegex(ValueError, "Baseline changed"):
            self.change(action="restore", revision_id=b, expected_parent=a, reason="Stale editor")
        self.assertEqual(len(self.entry()["_baseline_history"]), 3)

    def test_two_approvers_of_one_parent_only_commit_once(self):
        a = self.change()["baseline_parent"]
        start = threading.Barrier(2)

        def approve(i):
            start.wait(timeout=5)
            try:
                return self.change(i, "replace", expected_parent=a, reason="Review")["baseline_parent"]
            except ValueError as exc:
                self.assertIn("Baseline changed", str(exc))
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(approve, [1, 2]))
        self.assertEqual(results.count(None), 1)
        self.assertIn(self.active()["revision_id"], results)
        self.assertEqual(len(self.entry()["_baseline_history"]), 2)
        self.assertEqual(len(list(self.archive.glob("*.json"))), 2)

    def test_admission_cannot_observe_a_partially_activated_revision(self):
        a = self.change()["baseline_parent"]
        prepared, release, started = threading.Event(), threading.Event(), threading.Event()
        save = dashboard.save

        def delay_commit(entries):
            prepared.set()
            self.assertTrue(release.wait(timeout=5))
            save(entries)

        def admit():
            started.set()
            with revisions.registry_lock(self.registry, exclusive=False):
                return self.active()

        with patch.object(dashboard, "save", side_effect=delay_commit), ThreadPoolExecutor(max_workers=2) as pool:
            activation = pool.submit(self.change, 1, "replace", expected_parent=a, reason="Review")
            try:
                self.assertTrue(prepared.wait(timeout=5))
                self.assertEqual(self.active()["revision_id"], a)
                ticket = pool.submit(admit)
                self.assertTrue(started.wait(timeout=5))
                self.assertFalse(ticket.done())
            finally:
                release.set()
            b = activation.result(timeout=5)["baseline_parent"]
            self.assertEqual(ticket.result(timeout=5)["revision_id"], b)

    def test_interrupted_before_or_after_registry_publication(self):
        a = self.change()["baseline_parent"]
        registry = self.registry.read_bytes()
        for operation in ("link", "replace"):
            with patch.object(os, operation, side_effect=OSError("interrupted")):
                with self.assertRaisesRegex(OSError, "interrupted"):
                    self.change(1, "replace", expected_parent=a, reason="Review")
            self.assertEqual(self.registry.read_bytes(), registry)
            self.assertEqual(self.active()["revision_id"], a)
            self.assertFalse(list(self.registry.parent.rglob(".baseline-*")))
        orphan, = [path.stem for path in self.archive.glob("*.json") if path.stem != a]
        with self.assertRaisesRegex(ValueError, "Unknown baseline revision"):
            self.change(action="restore", revision_id=orphan, expected_parent=a, reason="Orphan")
        sync = revisions._sync

        def interrupt_after_rename(directory):
            if directory == self.registry.parent and self.registry.read_bytes() != registry:
                raise OSError("lost acknowledgement")
            sync(directory)

        with patch.object(revisions, "_sync", side_effect=interrupt_after_rename):
            with self.assertRaises(revisions.RegistryPublishedError):
                self.change(1, "replace", expected_parent=a, reason="Review")
        self.assertEqual(self.active()["run_id"], self.runs[1])
        self.assertEqual(self.entry()["_baseline_history"][-1]["revision_id"], self.active()["revision_id"])
        self.assertNotEqual(self.active()["revision_id"], orphan)
        self.assertEqual(revisions.revision(self.registry, self.entry(), a)["snapshot"]["run_id"], self.runs[0])

    def test_legacy_lock_is_read_only_explicit_and_archived_without_invented_evidence(self):
        run = self.journal.detail(self.runs[0])
        raw = dict(sha=run["sha"], run_id=run["id"], statements=run["audit"]["statements"])
        dashboard.save([self.project | dict(proof_baseline=raw)])
        original = self.registry.read_bytes()
        for _ in range(2):
            lock = self.active()
            self.assertIsNone(lock["revision_id"])
            self.assertEqual(lock["protection"], "legacy_explicit")
            self.assertEqual(lock, revisions.read({"proof_baseline": lock}))
            self.assertEqual(self.registry.read_bytes(), original)
        self.assertFalse(self.archive.exists())
        self.assertEqual(self.journal.pending(self.worker.ident), 0)
        self.assertEqual(self.journal.detail(run["id"])["state"], "PASS")
        b = self.change(1, "replace", expected_parent=lock["digest"], reason="Review")["baseline_parent"]
        a = self.entry()["_baseline_history"][0]["parent_id"]
        legacy = revisions.revision(self.registry, self.entry(), a)
        self.assertIsNone(legacy["activation_id"])
        self.assertIsNone(legacy["policy"])
        self.assertTrue(all(value is None for value in legacy["environment"].values()))
        self.assertEqual(legacy["snapshot"], raw | {"protection": "legacy_explicit"})
        self.change(action="restore", expected_parent=b, revision_id=a, reason="Return to legacy")
        self.assertEqual(self.active()["protection"], "legacy_explicit")

    def test_no_stale_or_incomplete_approval(self):
        a = self.change()["baseline_parent"]
        for edit in ({}, dict(reason="explain"), dict(expected_parent=a),
                     dict(expected_parent=a, reason=" "), dict(expected_parent=a, reason="x" * 513),
                     dict(expected_parent=a, reason="review", actor="fake"),
                     dict(expected_parent=None, reason="review")):
            with self.assertRaises(ValueError):
                self.change(1, "replace", **edit)
        self.assertEqual(self.active()["revision_id"], a)
        generation = self.change(action="unlock", expected_parent=a)["baseline_parent"]
        with self.assertRaisesRegex(ValueError, "Baseline changed"):
            self.change(expected_parent=None)
        with self.assertRaisesRegex(ValueError, "Baseline changed"):
            self.change()  # Replay of the very first, pre-upgrade client request.
        self.change(expected_parent=generation)
        with self.assertRaisesRegex(ValueError, "Baseline changed"):
            self.change(action="unlock", expected_parent=a)
        with self.assertRaisesRegex(ValueError, "Baseline changed"):
            self.change(action="unlock")  # Same run ID, different activation.

    def test_incomplete_or_malformed_audits_cannot_be_approved(self):
        run = self.journal.detail(self.runs[0])
        audit = run["audit"]
        for changes in [dict(sha=None), dict(id="b" * 32), dict(options=["quick"]),
                        dict(audit=audit | {"declarations_complete": False}),
                        dict(audit=audit | {"ok": "yes"}), dict(audit=["missing"])]:
            with patch.object(Journal, "detail", return_value=run | changes), self.assertRaises(ValueError):
                self.change()
        self.assertFalse(self.archive.exists())
        self.assertIsNone(self.active())

    def test_damaged_inline_or_archived_data_fails_closed(self):
        a = self.change()["baseline_parent"]
        frozen = self.active()
        for override in (dict(digest="a" * 64), dict(statements=[]), dict(protection="recursive"),
                         dict(revision_id="0" * 64), dict(sha="b" * 40)):
            with self.assertRaises(ValueError):
                revisions.read({"proof_baseline": frozen | override})
        with self.assertRaises(ValueError):
            revisions.read(self.entry() | {"proof_baseline": None})
        broken = self.entry()
        broken["_baseline_history"][-1]["activation_id"] = "1" * 32
        with self.assertRaises(ValueError):
            revisions.read(broken, self.registry)
        with self.assertRaises(ValueError):
            revisions.revision(self.registry, self.entry(), "../projects")
        with self.assertRaises(ValueError):
            revisions.revision(self.registry, self.entry() | {"branch": "other"}, a)
        path = self.archive / (a + ".json")
        self.assertEqual(path.stat().st_mode & 0o777, 0o400)
        path.unlink()
        with self.assertRaises(ValueError):
            self.active()
        path.write_bytes(b"{}")
        with self.assertRaises(ValueError):
            self.change(1, "replace", expected_parent=a, reason="Review")
        self.assertEqual(self.entry()["proof_baseline"]["revision_id"], a)
