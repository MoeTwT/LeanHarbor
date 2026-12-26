"""Protocol boundaries and compatibility invariants for API v1."""
import http.client
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

import dashboard
import api_v1


class MachineAPI(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, REPORT_ROOT=str(root), JOURNAL_ROOT=str(root), REPO="OWNER/REPO"))
        self.enterContext(patch.multiple(dashboard, REGISTRY=root / "projects.json", MIRROR_ROOT=root,
                                         API_TOKEN="k"*40, PASSWORD="local-test-password", SESSIONS={}))
        dashboard.update("add", dict(repo="Example/Proofs"))
        self.worker = dashboard.from_project(dashboard.projects(dashboard.REGISTRY)[0])
        self.server = self.enterContext(dashboard.ThreadingHTTPServer(("127.0.0.1", 0), dashboard.Handler))
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.job = dict(repo="Example/Proofs", branch="main", sha="a"*40)

    def call(self, path, status=200, *, body=None, method=None, token=True, headers=None, legacy=False):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=4)
        try:
            fields = {"Content-Type": "application/json"}
            if token:
                fields["Authorization"] = "Bearer " + "k"*40
            fields.update(headers or {})
            if isinstance(body, dict):
                body = json.dumps(body)
            conn.request(method or ("GET" if body is None else "POST"),
                         ("/api/" if legacy else api_v1.PREFIX) + path, body, fields)
            response = conn.getresponse()
            payload = json.loads(response.read())
            self.assertEqual(response.status, status, payload)
            if not legacy:
                self.assertEqual(response.getheader("X-LeanHarbor-API-Version"), "1")
                if status >= 400:
                    self.assertEqual(payload["code"], api_v1.ERRORS[status])
                    self.assertTrue(payload["error"])
            return payload, response
        finally:
            conn.close()

    def test_auth_scope(self):
        _, reply = self.call("login", body={"password": dashboard.PASSWORD}, legacy=True, token=False,
                             headers={"X-LeanHarbor": "1"})
        session = {"Cookie": reply.getheader("Set-Cookie").split(";")[0], "X-LeanHarbor": "1"}
        self.call("state", legacy=True, token=False, headers=session)
        self.call("state", 401, token=False, headers=session)
        self.call("verify", 401, body=self.job, token=False, headers=session)
        for action in ("edit", "share", "revoke", "login", "check-updates"):
            self.call(action, 404, body={}, headers=session)
        # The history path only admits run IDs. A management verb is invalid.
        self.call("history/clear", 400, body={}, headers=session)
        for method in ("DELETE", "PUT", "PATCH", "OPTIONS", "POST"):
            _, response = self.call("queue", 405, method=method, headers=session)
            self.assertEqual(response.getheader("Allow"), "GET")
        self.call("verify", 405)
        with patch.object(dashboard, "API_TOKEN", ""):
            self.call("capabilities", 503)
        self.assertEqual(self.worker.journal.queue(self.worker.ident), [])

    def test_validation_precedes_submission(self):
        for data in [self.job | {"branch": None}, self.job | {"sha": "a"*7}, self.job | {"extra": 1},
                     self.job | {"fail_fast": 1}, self.job | {"mode": "other"}, self.job | {"targets": []},
                     self.job | {"targets": "\ud800"}, b"\xff", "[]", "{", json.dumps(self.job)[:-1]+',"mode":"full","mode":"quick"}']:
            self.call("verify", 400, body=data)
        self.call("verify", 415, body=self.job, headers={"Content-Type": "text/plain"})
        self.call("verify", 413, body="x"*65537)
        self.call("verify?sha=a", 400, body=self.job)
        self.assertEqual(self.worker.journal.queue(self.worker.ident), [])
        result, _ = self.call("verify", 202, body=self.job | {"mode": "full"})
        path = "requests/" + result["request"]
        self.assertEqual(self.call(path)[0], self.call(path, legacy=True)[0])
        self.assertEqual(len(self.worker.journal.queue(self.worker.ident)), 1)

    def test_queries_and_errors(self):
        for path in ("history?limit=0", "history?offset=2147483648", "history?limit=2&limit=3",
                     "history?sha=", "history?state=NONE", "state?unexpected=1", "queue",
                     "state?id=bogus", "history?branch=%xx", "history?repo=%fd", "history/not-an-id",
                     "history/" + "a"*32 + "?summary=2", "theorems?id=" + "b"*32 + "&offset=2147483648"):
            self.call(path, 400)
        self.call("requests/" + "a"*32, 404)
        self.call("missing", 404)
        with patch.object(dashboard, "dashboard", side_effect=sqlite3.OperationalError("secret")):
            msg, _ = self.call("state", 500)
            self.assertNotIn("secret", str(msg))
        self.assertEqual(self.call("history")[0], self.call("history", legacy=True)[0])
        self.assertEqual(self.call("openapi.json")[0], self.call("openapi.json", legacy=True)[0])
