"""Run the dashboard against an isolated journal. Invoke with python -m ci.browser."""
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import threading
import time

import dashboard as web
import harbor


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
        worker.stage("build")
        # A separate branch provides a completed failure while the queue remains live.
        web.update("add", dict(repo="Example/Arithmetic"))
        failed = web.from_project(web.projects(web.REGISTRY)[1])
        failed.source = root / "other.json"
        web.from_project = lambda project: failed if project["repo"] == failed.repo else worker
        commit = "1742a8be" + "1"*32
        harbor.record(failed.source, "SYNC", commit, request=failed.request)
        failed.journal.publish(failed.ident, commit, failed.request, [(commit, "Prove the bound")], [])
        failed.run_id, failed.last, failed.attempts = failed.journal.claim(failed, commit)
        failed.started = int(time.time())
        failed.replay_status = None
        failed.failure = dict(kind="lean_error", stage="build", exit_code=1)
        log = ("$ lake build\nerror: Arithmetic/Bounds.lean:42:8: unsolved goals\n"
               "case step\nn k : ℕ\nhn : 0 < n\nhk : k ≤ n\nh : k + 1 ≤ n\n"
               "a b : ℕ\nha : a ≤ b\nhb : b ≤ k\n⊢ a + 1 ≤ n\n"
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
