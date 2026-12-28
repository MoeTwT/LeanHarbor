"""Run the dashboard against an isolated journal. Invoke with python -m ci.browser."""
import hashlib
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import threading
import time

import dashboard as web
import harbor
import proof_guard
import versions
from theorem_lock import fingerprint_statements


def proof_runs(worker, work):
    """Two historical runs, with a different statement and new axiom in the second."""
    objects = work / ".lake/build/lib/lean"
    objects.mkdir(parents=True)
    (work / "Arithmetic.lean").touch()
    (objects / "Arithmetic.olean").touch()
    baseline = None
    for changed in (False, True):
        sha = ("2" if changed else "1") * 40
        title = "Change the bound" if changed else "Establish the bound"
        worker.journal.publish(worker.ident, sha, worker.request, [(sha, title)], [])
        run, _, _ = worker.journal.claim(worker, sha)
        worker.journal.save_evidence(run, dict(
            version=versions.VERSION, toolchain="leanprover/lean4:v4.37.1",
            manifest_status="complete", manifest='{"packages":[],"name":"Arithmetic"}'))
        worker.journal.stage(run, "audit", dict(
            checkpoint_mode="reuse", resumed_from="abc12345" + "0"*24,
            reused=["audit"], checkpoints=[] if changed else ["replay"],
            stage_seconds=dict(checkout=.3, toolchain=.2, build=7.5 if changed else 2.4, audit=.1),
            schedule=dict(local_time="22:15", timezone="Asia/Taipei", period="night")))
        if changed:
            (work / "Extra.lean").touch()
        goal = "∀ n : ℕ, n ≤ n + " + ("2" if changed else "1")
        name = "Arithmetic.bound"
        statements = fingerprint_statements([
            dict(name=name, kind="theorem", type=goal, type_key=goal),
            dict(name="Arithmetic.next", kind="definition", type="ℕ → ℕ", type_key="Nat → Nat",
                 value="fun n => n + 1", value_key="Nat.succ"),
        ])
        axioms = ["Arithmetic.assumeBound"] if changed else []
        theorem = dict(name=name, module="Arithmetic", dependencies=[], direct_axioms=axioms,
                       axioms=axioms, unfinished=False)
        theorem.update(type=goal, source="Arithmetic.lean", line=42,
                       dependencies=["Arithmetic.step", "Arithmetic.base"])
        rows = [theorem]
        for short in ("base", "step", *(f"lemma{i:02}" for i in range(25))):
            rows.append(dict(name="Arithmetic." + short, module="Arithmetic",
                             type="∀ n : ℕ, n ≤ n", source="Arithmetic.lean", line=5,
                             dependencies=["Arithmetic.base"] if short == "step" else [],
                             axioms=[], direct_axioms=[], unfinished=False))
        if changed:
            for short, dep in (("gap", None), ("induction", "gap"), ("conclusion", "induction")):
                rows.append(dict(name="Aux." + short, module="Aux", type="∀ n : ℕ, 0 < n + 1",
                                 source="Aux.lean", line=12, unfinished=True, axioms=["sorryAx"],
                                 dependencies=["Aux." + dep] if dep else [],
                                 direct_axioms=[] if dep else ["sorryAx"]))
        for row in rows:
            row["type_fingerprint"] = hashlib.sha256(row["type"].encode()).hexdigest()
            proof = row["name"] + (sha if row["name"] != "Arithmetic.base" else "")
            row["proof_fingerprint"] = hashlib.sha256(proof.encode()).hexdigest()
        report = dict(statements=statements, declarations_complete=True, unfinished_definitions=[],
                      modules=["Arithmetic"], theorems=rows,
                      theorem_count=len(rows), unfinished_count=3 if changed else 0,
                      axioms=axioms + (["sorryAx"] if changed else []), declared_axioms=axioms,
                      stopped_early=changed, leanchecker="not_run" if changed else "passed")
        if changed:
            (work / "Aux.lean").touch()
            (objects / "Aux.olean").touch()
            report["modules"].append("Aux")
        if not changed:
            report["replay"] = dict(peak_rss_bytes=512 << 20)
        report["policy"] = proof_guard.evaluate(work, report, worker.proof_settings, baseline)
        report["ok"] = not report["policy"]["violations"]
        assert report["ok"] != changed
        failure = dict(kind="policy", stage="audit") if changed else None
        worker.journal.finish(run, "FAIL" if changed else "PASS", 8100 if changed else 5200, "", report, "", failure=failure)
        baseline = dict(sha=sha, run_id=run, statements=statements)


def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        os.environ.update(REPORT_ROOT=directory, JOURNAL_ROOT=directory, REPO="OWNER/REPO")
        web.REGISTRY = root / "projects.json"
        web.MIRROR_ROOT = root
        web.PASSWORD = secrets.token_urlsafe(24)
        web.API_TOKEN = ""
        web.update("add", dict(repo="Example/Proofs", verify_mode="full", queue_policy="hybrid"))
        worker = web.from_project(web.projects(web.REGISTRY)[0])
        worker.source = root / "source.json"
        commits = [(c*40, title) for c, title in zip("abcdef", (
            "Prove the main theorem", "Add a bound for the exceptional set", "Refactor <Core> & tests",
            "Remove unused imports", "Add a proof of the base case", "Check the induction step"))]
        sha = commits[-1][0]
        harbor.record(worker.source, "SYNC", sha, request=worker.request)
        worker.journal.publish(worker.ident, sha, worker.request, commits, [], policy="hybrid")
        worker.run_id, worker.last, worker.attempts = worker.journal.claim(worker, sha)
        worker.started = int(time.time())
        worker.replay_status = None
        worker.execution = dict(checkpoint_mode="reuse", recovered_from="1234abcd" + "0"*24,
                                reused=[], checkpoints=["audit"], stage_seconds=dict(build=3.1, audit=1.2))
        progress = ("[Run] Mode full | targets default | strict True | replay yes | fast fail True\n"
                    "$ lake exe cache get\n✔ [56/67] Built Cache.Warning:c.o (618ms)\n"
                    "✔ [67/67] Built cache:exe (1.4s)\n")
        worker.logfile.write_text(progress)
        worker.stage("replay")
        worker.progress("replay", audit_progress=dict(phase="replay", updated=worker.started,
                        elapsed=5, replay=dict(memory_bytes=round(9.9*2**30),
                                               memory_limit_bytes=12<<30, sampled_at=worker.started)))
        web.verifier_memory = lambda: dict(timestamp=int(time.time()), limit_status="limited",
                                           memory_bytes=round(9.3*2**30), memory_limit_bytes=12<<30)
        # A separate branch provides a completed failure while the queue remains live.
        web.update("add", dict(repo="Example/Arithmetic", main_theorems="Arithmetic.bound",
                               protected_definitions="Arithmetic.next", axiom_policy="main",
                               coverage_policy="all", required_modules="Arithmetic"))
        failed = web.from_project(web.projects(web.REGISTRY)[1])
        proof_runs(failed, root / "arithmetic")
        failed.source = root / "other.json"
        web.from_project = lambda project: failed if project["repo"] == failed.repo else worker
        commit = "1742a8be" + "1"*32
        harbor.record(failed.source, "SYNC", commit, request=failed.request)
        failed.journal.publish(failed.ident, commit, failed.request, [(commit, "Prove the bound")], [])
        failed.run_id, failed.last, failed.attempts = failed.journal.claim(failed, commit)
        failed.started = int(time.time())
        failed.replay_status = None
        failed.failure = dict(kind="lean_error", stage="build", exit_code=1)
        log = (progress + "$ lake build\nerror: Arithmetic/Bounds.lean:42:8: unsolved goals\n"
               "case step\nn k : ℕ\nhn : 0 < n\nhk : k ≤ n\nh : k + 1 ≤ n\n"
               "a b : ℕ\nha : a ≤ b\nhb : b ≤ k\n⊢ a + 1 ≤ n\n"
               "✔ [3/4] Replayed Arithmetic.Exception (50ms)\n"
               "warning: Arithmetic/Bounds.lean:53:2: unused variable `m`\n"
               "error: build failed\nFAIL  Build failed\n")
        failed.logfile.write_text(log)
        failed.stage("build", "FAIL")
        failed.journal.finish(failed.run_id, "FAIL", 5200, log, None, "", failure=failed.failure)
        with web.ThreadingHTTPServer(("127.0.0.1", 0), web.Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                subprocess.run(["node", "ci/browser.cjs", str(server.server_port)],
                               env=dict(os.environ, TEST_PASSWORD=web.PASSWORD), check=True, timeout=90)
            finally:
                server.shutdown()


if __name__ == "__main__":
    main()
