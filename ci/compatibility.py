"""Cross-test a previous release against this checkout, using only loopback.

Run with python3 -I ci/compatibility.py PATH_TO_RELEASE. Two separate interpreters
prevent imports from one server leaking into the other. All data is disposable.
"""
import importlib.util
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
import urllib.request


CURRENT = Path(__file__).resolve().parents[1]


def exercise(previous, store, upgrading):
    base, client_root = (CURRENT, previous) if upgrading else (previous, CURRENT)
    sys.path.insert(0, str(base))
    token = secrets.token_hex(32)
    os.environ.update(API_TOKEN=token, REPO="Example/Proofs", BRANCH="main",
                      JOURNAL_ROOT=str(store), REPORT_ROOT=str(store), LEANHARBOR_API_VERSION="auto")
    import dashboard
    import versions

    dashboard.REGISTRY = store / "projects.json"
    dashboard.MIRROR_ROOT = store
    spec = importlib.util.spec_from_file_location("other_client", client_root / "leanharbor_client.py")
    other = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(other)
    # The 0.5.9 release shipped client 0.5.4, before queue and export support.
    early = (other.CLIENT_VERSION == "0.5.4" if upgrading else versions.VERSION == "0.5.9")
    if not early:
        import sharing
        assert (other.CLIENT_VERSION if upgrading else versions.VERSION) == "0.9.0"
    worker = dashboard.from_project(dashboard.projects(dashboard.REGISTRY)[0])
    journal = worker.journal
    sha = "c"*40
    saved = store / "ids.json"
    if not upgrading:
        journal.publish(worker.ident, sha, "", [(sha, "Previous release")], [])
        rid, _, _ = journal.claim(worker, sha)
        if not early:
            journal.stage(rid, "done", {"reused": [], "stage_seconds": {"build": 1}})
            journal.save_evidence(rid, {"version": versions.VERSION, "toolchain": "leanprover/lean4:v4.37.1"})
        journal.finish(rid, "PASS", 1000, "previous log", None, "")
        link = None if early else sharing.create(journal, dict(run_id=rid, hours=1))
    else:
        rid, link, pending = json.loads(saved.read_text())
        assert journal.ticket(pending)["sha"] == sha
        if early:
            assert journal.detail(rid)["execution"] is None
            assert journal.evidence(rid) is None
        else:
            assert journal.detail(rid)["execution"]["stage_seconds"] == {"build": 1}
            assert journal.evidence(rid)["version"] == "0.9.0"

    with dashboard.ThreadingHTTPServer(("127.0.0.1", 0), dashboard.Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = "http://127.0.0.1:" + str(server.server_port)
            client = other.Client((url, token))
            if not upgrading:
                assert client.capabilities()["api_version"] == "legacy"
            assert client.about()["version"] == versions.VERSION
            assert client.projects()[0]["repo"] == worker.repo
            assert client.history()["runs"][0]["id"] == rid
            assert client.report(rid)["log"] == "previous log"
            if not early:
                result = json.loads(client.export(rid, "json", False)["content"])
                assert result["report"]["environment"]["version"] == "0.9.0"
                with urllib.request.urlopen(url + link["path"], timeout=3) as response:
                    assert response.status == 200 and worker.repo.encode() not in response.read()
            ticket = client.verify(worker.repo, worker.branch, sha)["request"]
            with journal.db() as db:
                count = db.execute("SELECT count(*) FROM jobs WHERE request IS NOT NULL").fetchone()[0]
            assert count == (2 if upgrading else 1)
            if not early:
                assert len(client.queue(worker.ident)["jobs"]) == count
            assert journal.ticket(ticket)["sha"] == sha
            if not upgrading:
                saved.write_text(json.dumps([rid, link, ticket]))
            elif not early:
                assert sharing.revoke(journal, dict(run_id=rid, id=link["id"]))["ok"]
            print(f"Client {other.CLIENT_VERSION} / server {versions.VERSION} OK")
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    previous = Path(sys.argv[1]).resolve()
    if len(sys.argv) == 4:
        exercise(previous, Path(sys.argv[2]), sys.argv[3] == "upgrade")
    else:
        with tempfile.TemporaryDirectory() as root:
            for step in ("seed", "upgrade"):
                subprocess.run([sys.executable, "-I", __file__, previous, root, step], check=True, timeout=45,
                               env={"PATH": os.environ["PATH"], "HOME": root, "NO_PROXY": "*"})
