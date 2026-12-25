import http.client
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import dashboard
from harbor import Scheduler, run


class TestDashboard(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(tmp) / "projects.json"
        self.enterContext(patch.object(dashboard, "REGISTRY", self.path))
        self.enterContext(patch.object(dashboard, "PASSWORD", "temporary-test-pass"))
        self.enterContext(patch.dict(os.environ, {"REPO": "OWNER/REPO", "REPORT_ROOT": tmp}))
        self.server = dashboard.ThreadingHTTPServer(("127.0.0.1", 0), dashboard.Handler)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.cookie = ""

    def request(self, action, data=None, code=200, csrf=True):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=3)
        headers = {"Cookie": self.cookie, "Content-Type": "application/json"}
        if getattr(self, "token", None):
            headers["Authorization"] = "Bearer " + self.token
        if csrf:
            headers["X-LeanHarbor"] = "1"
        conn.request("GET" if data is None else "POST", "/api/" + action,
                     json.dumps(data) if data is not None else None, headers)
        response = conn.getresponse()
        body = json.loads(response.read())
        conn.close()
        self.assertEqual(response.status, code, body)
        if response.getheader("Set-Cookie"):
            self.cookie = response.getheader("Set-Cookie").split(";")[0]
        return body

    def login(self):
        self.request("login", {"password": dashboard.PASSWORD})

    def test_about_and_version_policy(self):
        self.request("check-updates", {}, code=401)
        self.login()
        with patch.object(dashboard, "MIRROR_ROOT", self.path.parent):
            self.assertEqual(self.request("state")["about"]["version"], "0.5.4")
            self.request("check-updates", {}, code=403, csrf=False)
            self.request("check-updates", {}, code=202)
            self.assertTrue(self.request("state")["about"]["checking"])
            from harbor import record
            stamp = self.path.with_name("check-updates").stat().st_mtime_ns
            record(self.path.with_name("updates.json"), "DONE", requested=stamp)
            self.assertFalse(self.request("state")["about"]["checking"])
        data = {"repo": "test/demo"}
        item = self.request("add", data)
        row = self.request("state")["projects"][0]
        self.assertEqual(row["version_policy"], "pinned")
        self.request("edit", data | item | {"version_policy": "stable"})
        self.request("edit", data | item)
        updated = self.request("state")["projects"][0]
        self.assertEqual(updated["request"], row["request"])
        self.assertEqual(updated["version_policy"], "stable")
        self.request("edit", data | item | {"version_policy": "invalid"}, code=400)

    def test_access(self):
        self.request("state", code=401)
        self.request("add", {"repo": "Test/A"}, code=401)
        self.request("login", {"password": "incorrect"}, code=401)
        self.login()
        self.request("add", {"repo": "Test/A"}, code=403, csrf=False)
        token = self.cookie
        self.request("logout", {})
        self.cookie = token
        self.request("state", code=401)
        with patch.object(dashboard, "PASSWORD", ""):
            self.request("state", code=503)

    def test_management(self):
        self.login()
        first = self.request("add", {"repo": "Test/One"})
        second = self.request("add", {"repo": "Test/Two", "branch": "feature/foo"})
        self.request("add", {"repo": "test/one"}, code=400)
        for invalid in ({"repo": "/etc/passwd"}, {"repo": "Test/B", "branch": ".."},
                        {"repo": "Test/B", "targets": "--help"}):
            self.request("add", invalid, code=400)
        rows = self.request("state")["projects"]
        self.assertEqual(len(rows), 2)
        self.request("pause", first)
        self.assertEqual(self.request("state")["projects"][0]["state"], "PAUSED")
        self.request("resume", first)
        self.request("run", first)
        changed = self.request("state")["projects"][0]
        self.assertNotEqual(changed["request"], rows[0]["request"])
        self.assertEqual(changed["state"], "WAIT")
        self.request("edit", second | {"repo": "Test/Two", "targets": "Foo"})
        self.request("remove", first)
        self.assertEqual(self.request("state")["projects"][0]["targets"], "Foo")
        self.assertEqual(len(json.loads(self.path.read_text())), 1)

    def test_checker_overrides(self):
        self.login()
        first = self.request("add", {"repo": "Test/A", "leanchecker": "no"})
        self.request("add", {"repo": "Test/A", "branch": "dev", "leanchecker": "yes"})
        self.request("add", {"repo": "Test/B", "leanchecker": "invalid"}, code=400)
        self.request("edit", first | {"repo": "Test/A", "targets": "Lib"})
        rows = self.request("state")["projects"]
        self.assertEqual([r["leanchecker"] for r in rows], ["no", "yes"])
        entries = json.loads(self.path.read_text())
        with patch.dict(os.environ, LEANCHECKER="yes"):
            self.assertEqual(dashboard.from_project(entries[0]).checker, "no")
            self.assertEqual(dashboard.from_project(entries[0] | {"leanchecker": "auto"}).checker, "auto")
            del entries[0]["leanchecker"]
            self.path.write_text(json.dumps(entries))
            self.assertEqual(self.request("state")["projects"][0]["leanchecker"], "inherit")
            self.assertEqual(dashboard.from_project(entries[0]).checker, "yes")

    def test_log_scope_and_limits(self):
        self.login()
        first = self.request("add", {"repo": "Test/One"})["id"]
        second = self.request("add", {"repo": "Test/Two"})["id"]
        log = self.path.parent / (first + ".log")
        log.write_text("x" * dashboard.MAX_LOG + "end")
        self.assertEqual(self.request("state?id=" + second)["log"], "")
        data = self.request("state?id=" + first)["log"]
        self.assertTrue(data.endswith("end"))
        self.assertEqual(len(data), dashboard.MAX_LOG)
        log.unlink()
        log.symlink_to(self.path)
        self.assertEqual(self.request("state?id=" + first)["log"], "")

    def test_token_is_scoped_to_history_and_exact_verification(self):
        token = "temporary-test-token-" * 2
        self.enterContext(patch.object(dashboard, "API_TOKEN", token))
        self.login()
        project = self.request("add", {"repo": "Test/One"})
        self.request("logout", {})
        self.request("history", code=401)
        self.token = token
        self.request("add", {"repo": "Test/Other"}, code=401)
        self.assertEqual(self.request("history")["total"], 0)
        self.request("history?sha=invalid", code=400)
        self.request("history/unknown", code=404)
        data = {"repo": "Test/One", "branch": "main", "sha": "b" * 40}
        self.request("verify", data | {"branch": "other"}, code=400)
        self.request("verify", data | {"sha": "bad"}, code=400)
        ticket = self.request("verify", data, code=202, csrf=False)
        lookup = "requests/" + ticket["request"]
        self.assertEqual(self.request(lookup)["state"], "QUEUED")
        self.login()
        self.request("pause", project)
        self.assertEqual(self.request(lookup)["state"], "ERROR")

    def test_write_only_credentials_and_checks(self):
        import credentials
        import secrets
        keydir = self.path.parent / "keys"
        keydir.mkdir()
        self.enterContext(patch.object(credentials, "ROOT", keydir))
        private = "github_pat_" + secrets.token_hex(32)
        self.login()
        data = {"repo": "Test/Private", "checks": "scripts/verify.sh", "github_token": private}
        item = self.request("add", data)
        row = self.request("state")["projects"][0]
        self.assertTrue(row["has_token"])
        self.assertNotIn(private, json.dumps(row))
        self.assertEqual(row["checks"], "bash scripts/verify.sh")
        self.request("edit", item | {"repo": data["repo"]})
        self.assertEqual(self.request("state")["projects"][0]["checks"], row["checks"])
        self.request("edit", item | data | {"checks": "test.sh " + private}, code=400)
        self.request("edit", item | data | {"checks": "bash -c nope"}, code=400)
        self.request("logout", {})
        self.token = "a" * 48
        self.enterContext(patch.object(dashboard, "API_TOKEN", self.token))
        self.request("edit", item | data, code=401)
        self.assertNotIn(private, json.dumps(self.request("state")))

    def test_queue(self):
        queue = Scheduler("sync")
        first, second = (Mock(interval=300), Mock(interval=300))
        first.journal.requested.return_value = second.journal.requested.return_value = []
        a = {"repo": "Test/One", "branch": "main"}
        b = {"repo": "Test/Two", "branch": "main"}
        with patch("harbor.from_project", side_effect=[first, second]):
            queue.tick([a, b])
            queue.tick([a, b])
            self.assertFalse(queue.tick([a, b]))
            self.assertFalse(queue.tick([a | {"paused": True}]))
        first.sync_once.assert_called_once()
        second.sync_once.assert_called_once()
        self.assertFalse(queue.active)

    def test_streaming_timeout(self):
        output = []
        with self.assertRaises(subprocess.TimeoutExpired):
            run("sh", "-c", "printf progress; printf error >&2; sleep 4",
                timeout=0.5, output=output.append)
        self.assertEqual("".join(output), "progresserror")
