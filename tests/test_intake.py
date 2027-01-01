"""M1.4 admission boundaries on a real loopback server and disposable registry."""
import hashlib
import http.client
import json
import os
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import baseline_revisions
import dashboard
import harbor
import intake


class StaticIntake(unittest.TestCase):
    def test_bounds_are_on_utf8_bytes_and_expanded_files(self):
        def check(*texts):
            return intake.preview({"source": "archive",
                                   "files": [{"path": str(i), "text": t} for i, t in enumerate(texts)]})

        first = "é" * (intake.MAX_FILE_BYTES // 2)
        second = "a" * (intake.MAX_TOTAL_BYTES - intake.MAX_FILE_BYTES)
        self.assertEqual(check(first, second)["size_bytes"], intake.MAX_TOTAL_BYTES)
        self.assertEqual(len(check(*([""] * intake.MAX_FILES))["files"]), intake.MAX_FILES)
        for bad in [[], [first + "a"], [first, second + "a"], [""] * (intake.MAX_FILES + 1),
                    [None], ["a\x00b"], ["\ud800"], ["\x1b[0m"]]:
            with self.assertRaises(ValueError):
                check(*bad)

    def test_unsafe_paths_aliases_and_links(self):
        def check(*paths):
            return intake.preview({"source": "kit", "files": [{"path": p, "text": ""} for p in paths]})

        for name in ["", "../Main.lean", "a/../b", "/root", "a//b", "a/.", "a/b/",
                     "C:Data", r"..\x", "a\x00b", "\ud800", "\u202eexe", "é" * 129, None]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                check(name)
        for paths in [("A", "a"), ("a", "a/b"), ("B/x", "b"), ("é", "e\u0301"), ("a", "a")]:
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                check(*paths)
        for extra in [{"type": "symlink"}, {"link": "../Other"}, {"url": "https://example.invalid/"}]:
            with self.assertRaises(ValueError):
                intake.preview({"source": "upload", "files": [{"path": "A", "text": ""} | extra]})

    def test_worker_rejects_before_branch_validation(self):
        configured = {"repo": "Example/Proofs", "branch": "test-input"}
        self.assertTrue(intake.trusted_project(configured))  # Existing 1.1.x registry
        self.assertTrue(intake.trusted_project(configured | {"trust": "trusted"}))
        self.assertEqual(intake.project_trust(configured | {"trust": "team"}), "team")
        self.assertFalse(intake.trusted_project({}))
        with patch("subprocess.Popen") as launch, patch("harbor.check_branch") as validate:
            for extra in [{"trust": value} for value in ("unknown", "team", None, True, "other")] + [
                    {"source": "pr", "trust": "trusted"}, {"source": "run"}, {"files": []}]:
                project = configured | extra
                with self.subTest(extra=extra), self.assertRaises(ValueError):
                    harbor.from_project(project)
                for role in ("sync", "verify"):
                    self.assertFalse(harbor.Scheduler(role).tick([project]))
            validate.assert_not_called()
            launch.assert_not_called()


class IntakeRoutes(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.registry = self.root / "projects.json"
        self.enterContext(patch.dict(os.environ, REPO="OWNER/REPO", JOURNAL_ROOT=str(self.root),
                                     REPORT_ROOT=str(self.root)))
        self.enterContext(patch.multiple(dashboard, REGISTRY=self.registry, MIRROR_ROOT=self.root,
                                         API_TOKEN="test-" * 8, PASSWORD="local-test-password", SESSIONS={}))
        server = self.enterContext(dashboard.ThreadingHTTPServer(("127.0.0.1", 0), dashboard.Handler))
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.address = server.server_address
        self.cookie = ""
        self.call("login", {"password": dashboard.PASSWORD})

    def call(self, route, data=None, status=200, *, session=True, csrf=True, token=False):
        headers = {"Content-Type": "application/json"}
        if csrf:
            headers["X-LeanHarbor"] = "1"
        if session and self.cookie:
            headers["Cookie"] = self.cookie
        if token:
            headers["Authorization"] = "Bearer " + dashboard.API_TOKEN
        conn = http.client.HTTPConnection(*self.address, timeout=3)
        try:
            body = json.dumps(data) if isinstance(data, dict) else data
            conn.request("POST" if data is not None else "GET", "/api/" + route, body, headers)
            response = conn.getresponse()
            body = json.loads(response.read())
            self.assertEqual(response.status, status, body)
            if response.getheader("Set-Cookie"):
                self.cookie = response.getheader("Set-Cookie").split(";")[0]
            return body
        finally:
            conn.close()

    def test_preview_is_local_data_only(self):
        marker = self.root / "ran"
        code = f'#eval IO.FS.writeFile "{marker}" "ran"\n-- {dashboard.API_TOKEN}'
        files = [{"path": "<script>.lean", "text": code}, {"path": "verify.sh", "text": f"touch {marker}"}]
        route = "intake/preview"
        data = {"source": "upload", "files": files}
        self.call(route, data, 401, session=False)
        self.call(route, data, 403, csrf=False)
        self.call(route, data, 403, token=True)
        self.call("v1/" + route, data, 404, token=True)
        connect = socket.socket.connect
        remote = []

        def local_only(sock, address):
            if address != self.address:
                remote.append(address)
                raise AssertionError("Unexpected outgoing connection")
            return connect(sock, address)

        with patch("subprocess.Popen") as launch, patch("os.system") as shell, \
                patch.object(socket.socket, "connect", local_only):
            for source in ("pr", "fork", "upload", "download", "archive", "kit", "paste", "github", "project", "run"):
                draft = self.call(route, data | {"source": source})
                self.assertEqual((draft["state"], draft["trust"], draft["execution_allowed"]),
                                 ("draft", "unknown", False))
                self.assertEqual(draft["files"][0]["sha256"], hashlib.sha256(code.encode()).hexdigest())
                for secret in (dashboard.API_TOKEN, "<script>", "touch", str(marker)):
                    self.assertNotIn(secret, json.dumps(draft))
            for extra in [{"trust": "trusted"}, {"execute": True}, {"source": "trusted"},
                          {"url": "https://example.invalid"}, {"files": [{"path": str(marker)}]}]:
                self.call(route, data | extra, 400)
            self.call(route, b'{"source":"pr","source":"run","files":[]}', 400)
            self.call(route, b'{"source":"\xff"}', 400)
            self.call(route, b"x" * 65537, 413)
            launch.assert_not_called()
            shell.assert_not_called()
        self.assertEqual(remote, [])
        self.assertFalse(marker.exists())
        self.assertEqual(list(self.root.iterdir()), [])

    def test_registry_cannot_promote_a_draft_or_team(self):
        branch = {"repo": "Example/Preview", "branch": "preview"}
        with patch("subprocess.Popen") as launch:
            for extra in ({"trust": "team"}, {"trust": "unknown"}, {"source": "pr", "trust": "trusted"}):
                self.call("add", branch | extra, 400)
            self.assertFalse(self.registry.exists())
            project = branch | {"id": "0" * 20, "trust": "unknown", "paused": False}
            dashboard.save([project])
            before = self.registry.read_bytes()
            self.call("edit", project | {"trust": "trusted"}, 400)
            self.call("run", {"id": project["id"]}, 400)
            self.call("baseline", {"id": project["id"], "run_id": "0" * 32, "action": "lock"}, 400)
            for route in ("verify", "v1/verify"):
                self.call(route, branch | {"sha": "b" * 40}, 400, token=True, session=False)
            self.assertEqual(dashboard.dashboard("")["projects"], [])
            self.assertEqual(self.registry.read_bytes(), before)
            launch.assert_not_called()

    def test_denied_admin_writes_leave_active_revision_and_history_intact(self):
        branch = {"repo": "Example/Proofs", "branch": "main"}
        entry = self.call("add", branch | {"main_theorems": "Demo.main"})
        worker = harbor.from_project(harbor.projects(self.registry)[0])
        journal, sha = worker.journal, "a" * 40
        journal.publish(worker.ident, sha, "", [(sha, "first")], [])
        rid = journal.claim(worker, sha)[0]
        audit = {"ok": True, "statements": [{"name": "Demo.main", "kind": "theorem", "type": "True",
                                            "fingerprint": "b" * 64}]}
        journal.finish(rid, "PASS", 30, "", audit, "")
        lock = {"id": worker.ident, "action": "lock", "run_id": rid}
        self.call("baseline", lock, 401, session=False, token=True)
        self.call("baseline", lock, 403, token=True)
        self.assertFalse((self.root / "baselines").exists())
        self.call("baseline", lock)
        before = self.registry.read_bytes()
        revision = baseline_revisions.read(harbor.projects(self.registry)[0], self.registry)["revision_id"]
        route = f"baseline?id={worker.ident}"
        self.assertEqual(self.call(route)["active"]["revision_id"], revision)
        self.call(route, status=401, session=False)
        self.call(route, status=403, session=False, token=True)
        self.call(route, status=403, token=True)
        self.call("v1/" + route, status=404, token=True)
        change = {"id": worker.ident, "expected_parent": revision, "reason": "Review"}
        for action in ({"action": "replace", "run_id": rid}, {"action": "restore", "revision_id": revision}):
            self.call("baseline", change | action, 403, token=True)
            self.call("baseline", change | action, 403, csrf=False)
        unlock = lock | {"action": "unlock"}
        self.call("baseline", unlock, 401, session=False)
        self.call("baseline", unlock, 403, csrf=False)
        self.call("baseline", unlock, 401, session=False, token=True)
        self.call("baseline", unlock, 403, token=True)
        self.call("v1/baseline", unlock, 404, token=True)
        for route, body in [("edit", entry | branch | {"strict": "no"}), ("remove", entry),
                            ("history/clear", {}), ("queue", entry | {"action": "clear"})]:
            self.call(route, body, 403, token=True)
        for route in ("verify", "v1/verify"):
            self.call(route, branch | {"sha": sha, "trust": "trusted", "proof_baseline": None},
                      400, session=False, token=True)
        self.assertEqual(journal.queue(worker.ident), [])
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertEqual(baseline_revisions.read(harbor.projects(self.registry)[0], self.registry)["revision_id"],
                         revision)
        self.assertEqual(journal.detail(rid)["state"], "PASS")
