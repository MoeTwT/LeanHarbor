"""Local Git fixtures, no network or credentials required for the default suite."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from harbor import Harbor, fetch_mathlib, run


class TestHarbor(unittest.TestCase):
    def test_capture_while_streaming(self):
        chunks = []
        result = run("printf", "first\nsecond\n", capture=True, output=chunks.append)
        self.assertEqual(result, "first\nsecond")
        self.assertEqual("".join(chunks), "first\nsecond\n")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.remote = self.root / "repo"
        self.remote.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.env = {"REPO": "example/proofs"}
        self.h = Harbor(self.env, self.root, self.root / "data")
        self.h.result.parent.mkdir()
        self.enterContext(patch.dict(os.environ, {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"url.{self.remote.as_uri()}.insteadOf",
            "GIT_CONFIG_VALUE_0": "https://github.com/example/proofs.git",
            "GIT_ALLOW_PROTOCOL": "file",
        }))
        (self.remote / "lean-toolchain").write_text("leanprover/lean4:v4.19.0\n")
        (self.remote / "lakefile.toml").write_text(
            'name = "Mini"\ndefaultTargets = ["Mini"]\n[[lean_lib]]\nname = "Mini"\n'
        )

    def git(self, *args):
        return run("git", *args, cwd=self.remote, capture=True)

    def push(self, proof="rfl"):
        (self.remote / "Mini.lean").write_text(f"theorem demo : 1 + 1 = 2 := {proof}\n")
        self.git("add", ".")
        self.git("commit", "-qm", "proof")
        sha = self.git("rev-parse", "HEAD")
        self.h.sync_once()
        self.assertEqual(self.h.status()["source"]["sha"], sha)
        return sha

    def test_admission_before_claim(self):
        sha = self.push()
        self.h.schedule_settings.update(min_memory_mib="20")
        with patch("scheduling._HOST.available", return_value=0):
            self.assertFalse(self.h.verify_once())
            self.assertEqual(self.h.status()["pending"], 1)
            self.assertIsNone(self.h.run_id)
        self.h.schedule_settings.update(day_build_threads="3", night_build_threads="3",
                                        day_replay_threads="1", night_replay_threads="1")
        with patch("scheduling._HOST.available", return_value=21 * 1024**2), patch.object(self.h, "build"):
            self.assertTrue(self.h.verify_once())
        run_info = self.h.journal.detail(self.h.run_id)
        self.assertEqual(run_info["sha"], sha)
        plan = run_info["execution"]["resource_plan"]
        self.assertEqual(plan["configured_build_threads"], 3)
        self.assertTrue(1 <= plan["build_threads"] <= 3)
        self.assertEqual(run_info["limits"]["lean_num_threads"], plan["build_threads"])
        self.assertEqual(run_info["limits"]["replay_threads"], 1)
        self.assertIsNone(self.h.default_limits["lean_num_threads"])
        self.assertIn("checkout", run_info["execution"]["stage_seconds"])

    @unittest.skipUnless(os.getenv("TEST_AUDIT_TOOLCHAIN"), "requires Lean with leanchecker")
    def test_restart_after_scan_and_reuse(self):
        class Interrupted(BaseException):
            pass

        def crash(*args, **kwargs):
            if args[:3] == ("lake", "env", "leanchecker"):
                raise Interrupted()
            return run(*args, **kwargs)

        (self.remote / "lean-toolchain").write_text(os.environ["TEST_AUDIT_TOOLCHAIN"] + "\n")
        self.h.checkpoint_mode = "reuse"
        sha = self.push()
        with patch("harbor.run", side_effect=crash), self.assertRaises(Interrupted):
            self.h.verify_once()
        scan = self.h.run_id
        self.h.journal.recover(self.h.result.parent)
        interrupted = self.h.journal.detail(scan)
        self.assertEqual(interrupted["state"], "INTERRUPTED")
        self.assertEqual(interrupted["execution"]["checkpoints"], ["audit"])
        self.assertTrue(self.h.verify_once())
        replay = self.h.run_id
        resumed = self.h.journal.detail(replay)
        self.assertEqual(resumed["state"], "PASS")
        self.assertEqual(resumed["execution"]["recovered_from"], scan)
        self.assertEqual(resumed["execution"]["reused"], ["audit"])
        self.assertIn("$ lake env leanchecker", resumed["log"])
        self.assertNotIn("Inspect.lean", resumed["log"])

        def rerun(mode):
            self.h.journal.enqueue(self.h.ident, sha, {"mode": mode})
            self.h.sync_once()
            self.assertTrue(self.h.verify_once())
            info = self.h.journal.detail(self.h.run_id)
            self.assertEqual(info["state"], "PASS")
            return info

        hit = rerun("inherit")
        self.assertEqual(hit["execution"]["reused"], ["audit", "replay"])
        self.assertEqual(hit["execution"]["resumed_from"], scan)
        self.assertEqual(hit["execution"]["replay_from"], replay)
        self.assertNotIn("$ lake env leanchecker", hit["log"])
        self.assertIn("$ lake --wfail", hit["log"])
        self.assertEqual(hit["audit"]["leanchecker"], "passed")
        fresh = rerun("paper")
        self.assertEqual(fresh["execution"]["reused"], [])
        self.assertIn("Inspect.lean", fresh["log"])
        self.assertIn("$ lake env leanchecker", fresh["log"])

    @unittest.skipUnless(os.getenv("TEST_AUDIT_TOOLCHAIN"), "requires Lean with leanchecker")
    def test_report_rebuild_in_clean_directory(self):
        import proof_guard
        import reports
        from harbor import run as run_git
        pin = os.environ["TEST_AUDIT_TOOLCHAIN"]
        (self.remote / "lean-toolchain").write_text(pin+"\n")
        self.h.verify_mode = "paper"
        self.h.proof_settings = proof_guard.settings(dict(main_theorems="demo", coverage_policy="all"))
        sha = self.push()
        self.assertTrue(self.h.verify_once())
        run = self.h.journal.detail(self.h.run_id)
        self.assertEqual(run["state"], "PASS", run["log"])
        run["evidence"] = self.h.journal.evidence(run["id"])
        body = reports.render(run, "json")
        private = json.loads(body)["report"]
        self.assertEqual(private["environment"]["manifest_status"], "complete")
        self.assertEqual(private["environment"]["toolchain"], pin)
        self.assertEqual(private["statements"][0]["name"], "demo")
        self.assertIn("2", private["statements"][0]["type"])
        self.assertEqual(private["summary"]["kernel_replay"], "passed")
        self.assertEqual(private["run"]["sha"], sha)
        # GIT_ALLOW_PROTOCOL=file and the local Git rewrite keep this test offline.
        review = self.root / "review"
        review.mkdir()
        (review / "report.json").write_bytes(body)
        script = "\n".join(private["commands"])
        self.assertIn("lake env leanchecker", script)
        result = subprocess.run(["bash", "-c", script], cwd=review, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(run_git("git", "rev-parse", "HEAD", cwd=review / "leanharbor-review", capture=True), sha)

    def add_pair(self):
        (self.remote / "lean-toolchain").write_text("leanprover/lean4:v4.18.0\n")
        with (self.remote / "lakefile.toml").open("a") as out:
            out.write('[[require]]\nname = "mathlib"\ngit = "https://github.com/leanprover-community/mathlib4"\nrev = "v4.18.0"\n')
        return self.push()

    def test_trial_failure_dedup_and_interruption(self):
        from harbor import read, record, recover_trials
        sha = self.add_pair()
        self.h.work.mkdir()
        marker = self.h.work / "marker"
        marker.touch()
        self.assertFalse(self.h.upgrade_once())
        self.h.version_policy = "stable"
        self.assertFalse(self.h.upgrade_once())  # missing remote versions
        def fail(trial, commit):
            self.assertEqual(sha, commit)
            self.assertNotEqual(self.h.work, trial.work)
            trial.stage("update")
            raise ValueError("update failed")
        with patch("harbor.versions.describe", return_value=dict(status="available", target="v4.19.0")), \
                patch.object(Harbor, "build", fail):
            self.assertTrue(self.h.upgrade_once())
            self.assertFalse(self.h.upgrade_once())
        self.assertTrue(marker.exists())
        self.assertFalse(self.h.result.exists())
        self.assertEqual(self.h.status()["pending"], 1)
        self.assertEqual(read(self.h.upgrade_path)["stage"], "update")
        self.assertEqual(read(self.h.upgrade_path)["state"], "FAIL")
        record(self.h.upgrade_path, "RUNNING", sha, target="v4.19.0", stage="prepare")
        recover_trials(self.h.result.parent)
        self.assertEqual(read(self.h.upgrade_path)["state"], "INTERRUPTED")
        self.assertFalse(list(self.h.work.parent.glob("leanharbor-upgrade-*")))

    def test_dependencies_in_failed_history_and_crash_hint(self):
        (self.remote / "lean-toolchain").write_text("leanprover/lean4:v4.36.0\n")
        sha = self.push()
        def command(*cmd, **opts):
            if cmd[0] == "git":
                return run(*cmd, **opts)
        report = dict(leanchecker="failed", leanchecker_exit_code=139, theorem_count=1,
                      unfinished_count=0, errors=["Exit 139"])
        with patch("harbor.audit.run_audit", return_value=report), patch("harbor.run", side_effect=command):
            self.assertTrue(self.h.verify_once())
        self.assertEqual(self.h.status()["state"], "FAIL")
        detail = self.h.journal.detail(self.h.run_id)
        self.assertEqual(detail["dependencies_info"]["sha"], sha)
        self.assertEqual(detail["dependencies_info"]["lean"], "v4.36.0")
        self.assertIn("findOLean", detail["log"])
        self.assertEqual(detail["audit"]["toolchain"], "v4.36.0")

    @unittest.skipUnless(os.getenv("TEST_LEAN") == "1", "requires local Lean 4.19")
    def test_real_lake_trial_local_dependency(self):
        from harbor import read
        sha = self.add_pair()
        fixture = self.root / "mathlib"
        fixture.mkdir()
        (fixture / "lakefile.toml").write_text('name = "mathlib"\n')
        (fixture / "lean-toolchain").write_text("leanprover/lean4:v4.19.0\n")
        run("git", "init", "-q", cwd=fixture)
        run("git", "add", ".", cwd=fixture)
        run("git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "commit", "-qm", "fixture", cwd=fixture)
        run("git", "tag", "v4.19.0", cwd=fixture)
        self.h.version_policy = "stable"
        self.h.cache = "no"
        with patch.dict(os.environ, {
                "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_1": f"url.{fixture.as_uri()}.insteadOf",
                "GIT_CONFIG_VALUE_1": "https://github.com/leanprover-community/mathlib4",
        }), patch("harbor.versions.describe", return_value=dict(status="available", target="v4.19.0")):
            self.assertTrue(self.h.upgrade_once())
        trial = read(self.h.upgrade_path)
        self.assertEqual(trial["state"], "PASS", trial)
        self.assertEqual(trial["sha"], sha)
        self.assertEqual(trial["dependencies_info"]["mathlib"], "v4.19.0")
        self.assertEqual(self.h.status()["versions"]["mathlib"], "v4.18.0")
        self.assertFalse(self.h.result.exists())
        self.assertEqual(self.h.status()["pending"], 1)

    def test_configuration(self):
        for bad in ({"REPO": "OWNER/REPO"}, {"REPO": "https://github.com/a/b"},
                    {"STRICT": "false"}, {"POLL_SECONDS": "0"}, {"TARGETS": "--help"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                Harbor(self.env | bad)
        other = Harbor(self.env | {"BRANCH": "other"}, self.root, self.root / "data")
        self.assertNotEqual(other.mirror, self.h.mirror)
        self.assertNotEqual(other.work, self.h.work)

    def test_checkout_preserves_only_unchanged_local_builds(self):
        dep = self.remote / "vendor/Vend"
        dep.mkdir(parents=True)
        (dep / "Vend.lean").write_text("def test := 1")
        (self.remote / "lake-manifest.json").write_text(json.dumps({
            "packages": [{"type": "path", "dir": "vendor/Vend"}]}))
        self.h.checkout(self.push())
        obj = self.h.work / "vendor/Vend/.lake/build/lib/lean/Vend.olean"
        obj.parent.mkdir(parents=True)
        obj.touch()
        junk = self.h.work / "other/.lake/build/junk"
        junk.parent.mkdir(parents=True)
        junk.touch()
        self.h.checkout(self.push("by rfl"))
        self.assertTrue(obj.exists())
        self.assertFalse(junk.exists())
        (dep / "Vend.lean").write_text("def test := 2")
        sha = self.push()
        self.h.checkout(sha)
        self.assertFalse(obj.exists())
        obj.parent.mkdir(parents=True, exist_ok=True)
        obj.touch()
        self.h.proof_settings["coverage_policy"] = "all"
        self.h.checkout(sha)
        self.assertFalse(obj.exists())

    def test_checkout_and_branch_selection(self):
        sha = self.push()
        self.h.checkout(sha)
        self.git("checkout", "-qb", "topic")
        self.git("commit", "-qm", "topic", "--allow-empty")
        self.h.sync_once()
        self.assertEqual(self.h.snapshot()["sha"], sha)
        self.git("checkout", "-q", "main")
        (self.h.work / "old.lean").touch()
        (self.h.work / ".lake").mkdir()
        (self.h.work / ".lake" / "cached").touch()
        latest = self.push("by rfl")
        self.h.checkout(sha)
        self.assertEqual(run("git", "rev-parse", "HEAD", cwd=self.h.work, capture=True), sha)
        self.h.checkout(latest)
        self.assertFalse((self.h.work / "old.lean").exists())
        self.assertTrue((self.h.work / ".lake" / "cached").exists())

    def test_dedup_and_status(self):
        self.assertEqual(self.h.status()["state"], "WAIT")
        sha = self.push()
        self.h.build = Mock()
        self.h.verify_once()
        self.h.verify_once()
        self.h.build.assert_called_once_with(sha)
        self.assertEqual(self.h.status()["state"], "PASS")
        self.push("by rfl")
        self.assertEqual(self.h.status()["state"], "PENDING")
        self.h.verify_once()
        with patch("harbor.time.time", return_value=self.h.snapshot()["timestamp"] + 601):
            self.assertEqual(self.h.status()["state"], "STALE")
        with patch("harbor.run", side_effect=OSError), self.assertRaises(OSError):
            self.h.sync_once()
        self.assertEqual(self.h.status()["state"], "ERROR")

    def test_failure_retries_and_new_commit(self):
        self.push()
        self.h.build = Mock(side_effect=RuntimeError("fixture"))
        self.h.verify_once()
        self.h.verify_once()
        self.assertEqual(self.h.build.call_count, 1)
        for _ in range(3):
            with self.h.journal.db(True) as db:
                db.execute("UPDATE jobs SET due=0")
            self.h.verify_once()
        self.assertEqual(self.h.build.call_count, 3)
        self.assertEqual(self.h.status()["state"], "FAIL")
        self.push("by rfl")
        self.h.build.side_effect = None
        self.h.verify_once()
        self.assertEqual(self.h.status()["result"]["attempt"], 1)
        self.assertEqual(self.h.status()["state"], "PASS")

    def test_checker_crash_requires_manual_retry(self):
        sha = self.push()

        def crash(_):
            self.h.audit = {"leanchecker": "failed", "leanchecker_exit_code": 139}
            raise RuntimeError("checker crashed")

        self.h.build = crash
        self.assertTrue(self.h.verify_once())
        self.assertEqual(self.h.status()["state"], "FAIL")
        with patch("journal.time.time", return_value=self.h.snapshot()["timestamp"] + 301):
            self.assertFalse(self.h.verify_once())
        self.h.request = "manual"
        self.h.sync_once()
        self.h.build = Mock()
        self.assertTrue(self.h.verify_once())
        self.h.build.assert_called_once_with(sha)
        self.assertEqual(self.h.status()["state"], "PASS")

    def test_mathlib_cache(self):
        check = Mock()
        fetch_mathlib(self.remote, "auto", check)
        check.assert_not_called()
        manifest = self.remote / "lake-manifest.json"
        manifest.write_text(json.dumps({"packages": [{"name": "mathlib"}]}))
        fetch_mathlib(self.remote, "auto", check)
        fetch_mathlib(self.remote, "auto", check)
        check.assert_called_once_with("lake", "exe", "cache", "get")
        (self.remote / "lean-toolchain").write_text("changed")
        fetch_mathlib(self.remote, "no", check)
        self.assertEqual(check.call_count, 1)
        fetch_mathlib(self.remote, "auto", check)
        self.assertEqual(check.call_count, 2)

    def test_multiple_pushes_and_recovery(self):
        self.h.build = Mock()
        initial = self.push()
        self.h.verify_once()
        revisions = []
        for subject in ("first", "second", "third"):
            self.git("commit", "--allow-empty", "-qm", subject)
            revisions.append(self.git("rev-parse", "HEAD"))
        self.h.sync_once()
        self.h.sync_once()
        self.assertEqual(self.h.status()["pending"], 3)
        # A new worker gets the same queue after a restart.
        fresh = Harbor(self.env, self.root, self.root / "data")
        fresh.build = fresh.checkout
        for expected in revisions:
            self.assertTrue(fresh.verify_once())
            self.assertEqual(run("git", "rev-parse", "HEAD", cwd=fresh.work, capture=True), expected)
        self.assertFalse(fresh.verify_once())
        db = fresh.journal
        history = db.history({"repo": self.env["REPO"], "branch": "main"})
        self.assertEqual(history["total"], 4)
        self.assertEqual([r["sha"] for r in history["runs"]], revisions[::-1] + [initial])
        self.assertEqual(db.history({"branch": "unrelated"})["total"], 0)
        self.assertEqual(db.history({"sha": initial[:10]})["total"], 1)
        self.assertEqual(db.history({"state": "PASS", "offset": 1, "limit": 1})["runs"][0]["subject"], "second")
        for row in history["runs"]:
            detail = db.detail(row["id"])
            self.assertIn(row["sha"], detail["log"])
            self.assertGreaterEqual(detail["duration_ms"], 0)

    def test_reject_commit_outside_branch(self):
        sha = self.push()
        self.git("checkout", "-qb", "untracked")
        self.git("commit", "-qm", "not on main", "--allow-empty")
        ticket = self.h.journal.enqueue(self.h.ident, self.git("rev-parse", "HEAD"))
        self.h.sync_once()
        self.assertEqual(self.h.journal.ticket(ticket["request"])["state"], "ERROR")
        self.h.build = Mock()
        self.h.verify_once()
        self.h.build.assert_called_once_with(sha)

    def test_interrupted_and_retried(self):
        sha = self.push()
        db = self.h.journal
        interrupted, _, _ = db.claim(self.h, sha)
        self.h.result.write_text(json.dumps({"run_id": interrupted}))
        self.h.logfile.write_text("error: Mini.lean:5:3: interrupted test")
        db.recover(self.h.result.parent)
        self.assertEqual(db.detail(interrupted)["diagnostics"][0]["line"], 5)
        self.assertEqual(db.detail(interrupted)["state"], "INTERRUPTED")
        self.h.build = Mock()
        self.h.verify_once()
        self.assertEqual(db.history({})["runs"][0]["attempt"], 2)
        self.assertEqual(db.history({"state": "INTERRUPTED"})["total"], 1)

    def test_timeout(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            run("sleep", "5", timeout=0.05)

    @unittest.skipUnless(os.getenv("TEST_LEAN") == "1", "set TEST_LEAN=1 to run Lean 4.19")
    def test_lean_with_project_scripts(self):
        self.h = Harbor(self.env | {"CHECKS": "check.sh\npython3 -I -B extra.py Mini"},
                        self.root, self.root / "data")
        (self.remote / "check.sh").write_text("set -eu\nlake build\necho ok > checked\n")
        (self.remote / "extra.py").write_text(
            "import sys\nassert sys.argv[1]=='Mini' and open('checked').read().strip()=='ok'\n")
        self.push()
        self.h.verify_once()
        detail = self.h.journal.detail(self.h.run_id)
        self.assertEqual(detail["state"], "PASS", detail["log"])
        self.assertEqual([c["state"] for c in detail["audit"]["checks"]], ["PASS", "PASS"])
        (self.remote / "extra.py").write_text("raise SystemExit(1)\n")
        self.push()
        self.h.verify_once()
        detail = self.h.journal.detail(self.h.run_id)
        self.assertEqual(detail["state"], "FAIL")
        self.assertEqual(detail["stage"], "checks:2/2")
        self.assertEqual(detail["audit"]["checks"][1]["state"], "FAIL")

    @unittest.skipUnless(os.getenv("TEST_LEAN") == "1", "set TEST_LEAN=1 to run Lean 4.19")
    def test_lean(self):
        for proof, state in [("rfl", "PASS"), ("by sorry", "FAIL"),
                             ("by exact Nat.zero_ne_one", "FAIL"), ("by rfl", "PASS")]:
            with self.subTest(proof=proof):
                self.push(proof)
                self.h.verify_once()
                self.assertEqual(self.h.status()["state"], state)

    @unittest.skipUnless(os.getenv("TEST_LEAN") == "1", "requires local Lean and Lake")
    def test_real_failure_report_at_original_commit(self):
        sha = self.push("by\n  have h : 0 < 1 := by decide\n  skip")
        self.h.verify_once()
        run_id = self.h.run_id
        self.push("rfl")
        report = self.h.journal.detail(run_id)
        self.assertEqual(report["failure"]["kind"], "lean_error", report["log"])
        item = next(d for d in report["diagnostics"] if d["level"] == "error")
        self.assertIn("h : 0 < 1", item["context"])
        self.assertEqual(item["goals"], ["1 + 1 = 2"])
        self.assertEqual(item["source_url"],
                         f"https://github.com/example/proofs/blob/{sha}/Mini.lean#L{item['line']}")

    @unittest.skipUnless(os.getenv("TEST_LEAN") == "1", "requires local Lean and Lake")
    def test_protection_across_commits(self):
        import proof_guard
        worker = self.h
        worker.verify_mode = "daily"
        worker.strict = False
        worker.proof_settings = proof_guard.settings(dict(main_theorems="result", protected_definitions="P",
                                                          axiom_policy="main", coverage_policy="all"))
        (self.remote / "lean-toolchain").write_text(os.getenv("TEST_AUDIT_TOOLCHAIN", "leanprover/lean4:v4.37.1"))
        (self.remote / "Mini").mkdir()
        (self.remote / "Mini/Extra.lean").write_text("theorem extra : True := True.intro\n")

        def verify(statement="(n : Nat) : P n := rfl", pred="n = n", extra="import Mini.Extra", helper=""):
            (self.remote / "Mini.lean").write_text(
                f"{extra}\ndef P (n : Nat) : Prop := {pred}\n{helper}\ntheorem result {statement}\n")
            self.git("add", ".")
            self.git("commit", "-qm", "change")
            worker.sync_once()
            self.assertTrue(worker.verify_once())
            run = worker.journal.detail(worker.run_id)
            self.assertIn("policy", run["audit"] or {}, run["log"])
            return run

        base = verify()
        self.assertEqual(base["state"], "PASS", base["log"])
        worker.proof_baseline = proof_guard.pin(worker.proof_settings | dict(repo=worker.repo, branch=worker.branch), base)
        changed = verify("(n : Nat) (_h : n ≤ 100) : P n := rfl")
        self.assertEqual(changed["failure"]["kind"], "policy")
        self.assertEqual(changed["audit"]["policy"]["guard"]["changes"][0]["status"], "changed")
        drift = verify("(n : Nat) : P n := True.intro", pred="True")
        self.assertEqual(drift["audit"]["policy"]["guard"]["changes"][1]["status"], "changed")
        untrusted = verify("(n : Nat) : P n := assumeP n", helper="axiom assumeP : ∀ n, P n")
        self.assertEqual(untrusted["audit"]["policy"]["axioms"]["blocked"], ["assumeP"])
        omitted = verify(extra="")
        self.assertEqual(omitted["audit"]["policy"]["coverage"]["missing"], ["Mini/Extra.lean"])
        for run in (changed, drift, untrusted, omitted):
            self.assertEqual(run["state"], "FAIL")
            self.assertEqual(run["audit"]["policy"]["guard"]["baseline_sha"], base["sha"])
            self.assertEqual(run["failure"]["kind"], "policy")
            self.assertFalse(run["audit"]["ok"])
        fixed = verify("(k : Nat) : P k := by rfl")
        self.assertEqual(fixed["state"], "PASS", fixed["log"])
