"""End-to-end stdio and CLI tests against a loopback API, with no GitHub or NAS."""
from contextlib import redirect_stdout
from io import StringIO
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from leanharbor_client import Client, ClientError, execute, settings_path, setup


SCRIPT = Path(__file__).resolve().parents[1] / "leanharbor_client.py"
SHA = "1a" * 20
TOKEN = "abc12345" * 5


class LocalAPI(BaseHTTPRequestHandler):
    def handle_call(self):
        body = None
        if self.command == "POST":
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        url = urlsplit(self.path)
        self.server.calls.append((self.command, url.path, parse_qs(url.query), body))
        if self.headers.get("Authorization") != "Bearer " + TOKEN:
            code, result = 401, {"error": "Invalid token"}
        elif self.server.redirect:
            self.send_response(302)
            self.send_header("Location", "/api/other")
            self.end_headers()
            return
        else:
            code, result = 200, self.server.replies[url.path]
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps(result).encode())

    do_GET = handle_call
    do_POST = handle_call

    def log_message(self, *args):
        pass


class TestClient(unittest.TestCase):
    def setUp(self):
        self.api = ThreadingHTTPServer(("127.0.0.1", 0), LocalAPI)
        self.api.calls = []
        self.api.redirect = False
        self.ticket = {"sha": SHA, "run_id": "run1", "state": "PASS"}
        self.report = {"sha": SHA, "id": "run1", "request": "job1", "state": "PASS",
                       "repo": "example/lean", "branch": "feature/proof",
                       "log": "x" * 9000 + "final", "diagnostics": [{"line": 7}],
                       "audit": {"unfinished_count": 0, "theorems": ["demo"]}}
        self.api.replies = {
            "/api/state": {"projects": [{"repo": "example/lean"}]},
            "/api/history": {"runs": [], "total": 0},
            "/api/verify": {"request": "job1", "sha": SHA},
            "/api/requests/job1": self.ticket,
            "/api/history/run1": self.report,
        }
        self.enterContext(patch.dict(os.environ, {
            "LEANHARBOR_URL": f"http://127.0.0.1:{self.api.server_port}",
            "LEANHARBOR_TOKEN": TOKEN,
        }))
        self.addCleanup(self.api.server_close)
        self.addCleanup(self.api.shutdown)
        threading.Thread(target=self.api.serve_forever, args=(0.02,), daemon=True).start()

    def cli(self, *args, code=0, payload=""):
        result = subprocess.run([sys.executable, str(SCRIPT), *args], input=payload,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertNotIn(TOKEN, result.stdout + result.stderr)
        return result

    def test_setup_and_credentials(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=home))
        address = os.environ["LEANHARBOR_URL"]
        self.enterContext(patch.dict(os.environ, {"LEANHARBOR_URL": "", "LEANHARBOR_TOKEN": ""}))
        self.enterContext(patch("builtins.input", return_value=address.removeprefix("http://")))
        self.enterContext(patch("getpass.getpass", return_value=TOKEN))
        self.enterContext(patch("shutil.which", return_value="/fake/codex"))
        cmd = self.enterContext(patch("subprocess.run"))
        cmd.return_value.returncode = 0
        cmd.return_value.stdout = b"[]"
        output = StringIO()
        with redirect_stdout(output):
            setup()
        self.assertNotIn(TOKEN, output.getvalue())
        self.assertEqual(cmd.call_count, 2)
        self.assertEqual(cmd.call_args.args[0][1:5], ["mcp", "add", "leanharbor", "--"])
        self.assertNotIn(TOKEN, cmd.call_args.args[0])
        self.assertNotIn("LEANHARBOR_TOKEN", cmd.call_args.kwargs["env"])
        self.assertTrue(all(Path(x).is_absolute() for x in cmd.call_args.args[0][5:7]))
        path = settings_path()
        self.assertEqual(json.loads(path.read_text()), {"url": address, "token": TOKEN})
        self.assertEqual(Client().projects()[0]["repo"], "example/lean")
        with patch.dict(os.environ, {"LEANHARBOR_URL": "http://another.invalid"}):
            with self.assertRaises(ClientError):
                Client()
        with patch.dict(os.environ, {"LEANHARBOR_TOKEN": "z" * 32}):
            self.assertEqual(Client().token, "z" * 32)
        if os.name != "nt":
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            path.chmod(0o644)
            with self.assertRaises(ClientError):
                Client()

    def test_setup_does_not_replace_or_save_without_consent_and_authentication(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=home))
        cmd = self.enterContext(patch("leanharbor_client.codex", return_value='[{"name":"leanharbor"}]'))
        with patch("builtins.input", return_value=""), redirect_stdout(StringIO()):
            setup()
        self.assertEqual(cmd.call_count, 1)
        with patch("builtins.input", side_effect=["REPLACE", os.environ["LEANHARBOR_URL"]]), \
                patch("getpass.getpass", return_value="z" * 32), redirect_stdout(StringIO()):
            with self.assertRaises(ClientError):
                setup()
        self.assertEqual(cmd.call_count, 2)
        self.assertFalse(settings_path().exists())

    def test_cli_history_and_report(self):
        self.cli("history", "--repo", "example/lean", "--branch", "feature/proof",
                 "--limit", "7", "--offset", "20", "--sha", "1a1a", "--state", "FAIL")
        self.assertEqual(self.api.calls[0][2], {
            "repo": ["example/lean"], "branch": ["feature/proof"], "limit": ["7"],
            "offset": ["20"], "sha": ["1a1a"], "state": ["FAIL"]})
        self.assertEqual(json.loads(self.cli("report", "run1", "--full").stdout), self.report)
        trimmed = json.loads(self.cli("report", "run1").stdout)
        self.assertEqual(len(trimmed["log"]), 8192)
        self.assertNotIn("theorems", trimmed["audit"])

    def test_exact_sha_and_exit_codes(self):
        args = ("verify", "example/lean", "feature/proof", SHA.upper(), "--wait", "5")
        result = json.loads(self.cli(*args).stdout)
        self.assertEqual(result["state"], "PASS")
        self.assertEqual(self.api.calls[0], ("POST", "/api/verify", {},
                         {"repo": "example/lean", "branch": "feature/proof", "sha": SHA}))
        self.report["state"] = self.ticket["state"] = "FAIL"
        failed = json.loads(self.cli(*args, code=1).stdout)
        self.assertEqual(failed["report"]["diagnostics"][0]["line"], 7)
        self.report["request"] = "other"
        self.cli("request", "job1", code=2)
        self.ticket["sha"] = "a" * 40
        self.cli(*args, code=2)
        self.cli("request", "job1", "--sha", SHA, code=2)

    def test_timed_out_poll_does_not_resubmit(self):
        self.ticket["state"] = "RUNNING"
        submitted = json.loads(self.cli("verify", "example/lean", "feature/proof", SHA).stdout)
        self.assertEqual(submitted["request"], "job1")
        timed_out = json.loads(self.cli("request", "job1", "--wait", "1", code=3).stdout)
        self.assertTrue(timed_out["timed_out"])
        self.assertEqual(timed_out["request"], "job1")
        self.assertEqual(sum(item[0] == "POST" for item in self.api.calls), 1)

    def test_auth_and_validation(self):
        for bad in ("file:///etc", "http://user:test@localhost", "https://host/path"):
            with patch.dict(os.environ, {"LEANHARBOR_URL": bad}), self.assertRaises(ClientError):
                Client()
        self.cli("verify", "example/lean", "main", SHA[:7], code=2)
        self.cli("report", "../state", code=2)
        self.assertFalse(self.api.calls)
        with patch.dict(os.environ, {"LEANHARBOR_TOKEN": "x" * 32}):
            self.assertIn("401", self.cli("projects", code=2).stderr)
        self.api.redirect = True
        with self.assertRaisesRegex(ClientError, "Redirect refused"):
            Client().projects()
        self.assertEqual(len(self.api.calls), 2)

    def test_mcp_stdio(self):
        messages = [
            {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"method": "notifications/initialized"},
            {"id": 2, "method": "tools/list"},
            {"id": 3, "method": "tools/call", "params": {"name": "leanharbor_projects"}},
            {"id": 4, "method": "tools/call", "params": {"name": "leanharbor_verify",
             "arguments": {"repo": "example/lean", "branch": "feature/proof", "sha": SHA, "wait": 1}}},
            {"id": 5, "method": "tools/call", "params": {"name": "leanharbor_unknown"}},
        ]
        wire = "".join(json.dumps(item | {"jsonrpc": "2.0"}) + "\n" for item in messages)
        replies = [json.loads(line) for line in self.cli("mcp", payload=wire).stdout.splitlines()]
        self.assertEqual([x["id"] for x in replies], [1, 2, 3, 4, 5])
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(len(replies[1]["result"]["tools"]), 5)
        self.assertIn("example/lean", replies[2]["result"]["content"][0]["text"])
        self.assertEqual(json.loads(replies[3]["result"]["content"][0]["text"])["state"], "PASS")
        self.assertTrue(replies[4]["result"]["isError"])
        with self.assertRaises(ClientError):
            execute("request", {"request": "job1", "wait": 46}, mcp=True)


class TestClientDashboard(unittest.TestCase):
    def test_request_tracks_exact_historical_commit(self):
        """A later branch tip must not replace the SHA requested through MCP."""
        import dashboard
        from harbor import Harbor, run

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        repo = root / "repo"
        repo.mkdir()
        run("git", "init", "-q", "-b", "main", cwd=repo)
        for key, value in (("user.name", "Fixture"), ("user.email", "fixture@example.invalid")):
            run("git", "config", key, value, cwd=repo)
        run("git", "commit", "-q", "--allow-empty", "-m", "first", cwd=repo)
        earlier = run("git", "rev-parse", "HEAD", capture=True, cwd=repo)
        run("git", "commit", "-q", "--allow-empty", "-m", "second", cwd=repo)

        server = dashboard.ThreadingHTTPServer(("127.0.0.1", 0), dashboard.Handler)
        self.enterContext(patch.object(dashboard, "REGISTRY", root / "projects.json"))
        self.enterContext(patch.object(dashboard, "API_TOKEN", TOKEN))
        env = {"REPO": "Test/Proofs", "BRANCH": "main", "REPORT_ROOT": str(root),
               "JOURNAL_ROOT": str(root), "LEANHARBOR_TOKEN": TOKEN,
               "LEANHARBOR_URL": f"http://127.0.0.1:{server.server_port}",
               "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"url.{repo.as_uri()}.insteadOf",
               "GIT_CONFIG_VALUE_0": "https://github.com/Test/Proofs.git",
               "GIT_ALLOW_PROTOCOL": "file"}
        self.enterContext(patch.dict(os.environ, env))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        project = dashboard.normalize({"repo": env["REPO"]})
        dashboard.save([project])
        worker = Harbor(env | {"REQUEST": project["request"]}, root, root)
        client = Client()
        self.assertEqual(client.projects()[0]["repo"], env["REPO"])
        ticket = client.verify(env["REPO"], env["BRANCH"], earlier)["request"]
        self.assertEqual(client.request(ticket)["state"], "QUEUED")
        worker.sync_once()

        def check(commit):
            self.assertEqual(commit, earlier)
            worker.append("error: Test.lean:3:8: invalid proof\n")
            raise RuntimeError("example failure")

        worker.build = check
        worker.verify_once()
        result = client.request(ticket, sha=earlier)
        self.assertEqual(result["state"], "FAIL")
        self.assertEqual(result["report"]["diagnostics"][0]["line"], 3)
        history = client.history(repo=env["REPO"], branch="main", sha=earlier)
        self.assertEqual(history["runs"][0]["id"], result["run_id"])
