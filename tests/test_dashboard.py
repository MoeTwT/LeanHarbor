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

    def test_queue(self):
        queue = Scheduler("sync")
        first, second = (Mock(interval=300), Mock(interval=300))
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
