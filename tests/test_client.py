"""End-to-end stdio and CLI tests against a loopback API, with no GitHub or NAS."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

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
        elif url.path not in self.server.replies:
            code, result = 404, {"error": "Record not found"}
        else:
            code, result = 200, self.server.replies[url.path]
        if isinstance(result, tuple):
            status, data, headers = result
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)
            return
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
            # Existing fixtures assert exact unversioned calls and ordering.
            "LEANHARBOR_API_VERSION": "legacy",
        }))
        self.addCleanup(self.api.server_close)
        self.addCleanup(self.api.shutdown)
        threading.Thread(target=self.api.serve_forever, args=(0.02,), daemon=True).start()

    def cli(self, *args, code=0, payload=""):
        result = subprocess.run([sys.executable, str(SCRIPT), *args], check=False, input=payload,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertNotIn(TOKEN, result.stdout + result.stderr)
        return result

    def test_discovery_and_v1_routing(self):
        os.environ.pop("LEANHARBOR_API_VERSION")
        info = dict(api_version="1", version="1.1.1", features=["history", "verify"])
        self.api.replies["/api/v1/capabilities"] = info
        self.api.replies.update({name.replace("/api/", "/api/v1/"): reply
                                 for name, reply in self.api.replies.items() if not name.startswith("/api/v1/")})
        client = Client()
        self.assertEqual(client.capabilities(), info | {"client_version": "1.1.2"})
        self.assertEqual(client.verify("example/lean", "main", SHA, wait=3)["state"], "PASS")
        self.assertEqual([call[:2] for call in self.api.calls], [
            ("GET", "/api/v1/capabilities"), ("POST", "/api/v1/verify"),
            ("GET", "/api/v1/requests/job1"), ("GET", "/api/v1/history/run1")])
        msg = dict(jsonrpc="2.0", id=1, method="tools/call", params=dict(name="leanharbor_capabilities"))
        result = json.loads(self.cli("mcp", payload=json.dumps(msg)).stdout)["result"]
        self.assertFalse(result["isError"])
        self.assertEqual(json.loads(result["content"][0]["text"]), client.capabilities())
        self.assertEqual(json.loads(self.cli("capabilities").stdout), client.capabilities())

    def test_missing_capabilities_is_a_client_error(self):
        with patch.dict(os.environ, {"LEANHARBOR_API_VERSION": "1"}):
            client = Client()
            with patch.object(client, "_discover", return_value=None):
                with self.assertRaisesRegex(ClientError, "capabilities"):
                    client.capabilities()

    def test_malformed_report_does_not_stop_mcp(self):
        msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": "leanharbor_report", "arguments": {"id": "run1"}}}
        ping = {"jsonrpc": "2.0", "id": 2, "method": "ping"}
        payload = json.dumps(msg) + "\n" + json.dumps(ping) + "\n"
        for fields in ({"audit": "bad"}, {"diagnostics": [None] * 41},
                       {"audit": {"policy": {"guard": {"changes": [{"after": "bad"}]}}}},
                       {"audit": {"policy": {"coverage": {"missing": "not a list"}}}}):
            with self.subTest(fields=fields):
                self.api.replies["/api/history/run1"] = self.report | fields
                first, second = map(json.loads, self.cli("mcp", payload=payload).stdout.splitlines())
                self.assertTrue(first["result"]["isError"])
                self.assertEqual(second, {"jsonrpc": "2.0", "id": 2, "result": {}})

    def test_auto_legacy_fallback_and_prefix_pins(self):
        os.environ["LEANHARBOR_API_VERSION"] = "auto"
        self.api.replies["/api/state"]["about"] = {"version": "0.9.0"}
        client = Client()
        self.assertEqual(client.capabilities(), dict(client_version="1.1.2", api_version="legacy",
                                                     version="0.9.0", features=None))
        client.verify("example/lean", "main", SHA)
        self.assertEqual([call[:2] for call in self.api.calls], [
            ("GET", "/api/v1/capabilities"), ("GET", "/api/state"), ("POST", "/api/verify")])
        self.api.calls.clear()
        os.environ["LEANHARBOR_API_VERSION"] = "1"
        with self.assertRaisesRegex(ClientError, "404"):
            Client().verify("example/lean", "main", SHA)
        self.assertEqual([call[:2] for call in self.api.calls], [("POST", "/api/v1/verify")])
        with self.assertRaisesRegex(ClientError, "404"):
            Client().capabilities()
        os.environ["LEANHARBOR_API_VERSION"] = "unknown"
        with self.assertRaisesRegex(ClientError, "LEANHARBOR_API_VERSION"):
            Client()

    def test_discovery_failures_do_not_submit_or_downgrade(self):
        os.environ["LEANHARBOR_API_VERSION"] = "auto"
        route = "/api/v1/capabilities"
        for reply in ((401, b'{}', {}), (500, b'{}', {}), (200, b'not json', {}),
                      dict(api_version="2", version="2.0.0", features=[]),
                      dict(api_version="1", version="1.1.1", features="malformed")):
            self.api.replies[route] = reply
            with self.assertRaises(ClientError):
                Client().verify("example/lean", "main", SHA)
        self.assertEqual([call[:2] for call in self.api.calls], [("GET", route)] * 5)
        self.api.calls.clear()
        self.api.replies[route] = dict(api_version="1", version="1.1.1", features=[])
        with self.assertRaisesRegex(ClientError, "404"):
            Client().verify("example/lean", "main", SHA)
        self.assertEqual([call[:2] for call in self.api.calls], [("GET", route), ("POST", "/api/v1/verify")])

    def test_page_bounds_match_the_v1_api(self):
        for tool, fields in (("history", {}), ("theorems", {"id": "a"*32}),
                             ("compare", {"base": "a"*32, "head": "b"*32})):
            for offset in (-1, 2**31, True):
                with self.subTest(tool=tool, offset=offset), self.assertRaisesRegex(ClientError, "offset"):
                    execute(tool, dict(fields, offset=offset), mcp=True)
        self.assertEqual(self.api.calls, [])

    def test_desktop_python_migration(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=home))
        self.enterContext(patch.dict(os.environ, {"CODEX_HOME": str(home)}))
        config = home / "config.toml"
        old = json.dumps(str(home / "old" / "python3.12"))
        args = json.dumps(["-I", str(SCRIPT), "mcp"])
        prefix = f'[mcp_servers.other]\r\ncommand = {old}\r\n[mcp_servers.leanharbor]\r\n'
        suffix = f'  # keep\r\nargs = {args}\r\n'
        original = (prefix + 'command = ' + old + suffix).encode()
        config.write_bytes(original)
        url = os.environ["LEANHARBOR_URL"]
        with patch("builtins.input", return_value="") as ask, redirect_stdout(StringIO()):
            setup(desktop=True)
            self.assertIn("REPLACE", ask.call_args.args[0])
        self.assertEqual(config.read_bytes(), original)
        with patch("builtins.input", side_effect=["REPLACE", url]), \
                patch("getpass.getpass", return_value="z"*32), redirect_stdout(StringIO()), \
                self.assertRaises(ClientError):
            setup(desktop=True)
        self.assertFalse(settings_path().exists())
        self.assertEqual(config.read_bytes(), original)
        with patch("builtins.input", side_effect=["REPLACE", url]), \
                patch("getpass.getpass", return_value=TOKEN), redirect_stdout(StringIO()):
            setup(desktop=True)
        new = json.dumps(str(Path(sys.executable).absolute()), ensure_ascii=False)
        self.assertEqual(config.read_bytes(), (prefix + 'command = ' + new + suffix).encode())

    def test_desktop_rejects_custom_migration(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=home))
        self.enterContext(patch.dict(os.environ, {"CODEX_HOME": str(home)}))
        config = home / "config.toml"
        base = {"command": str(home / "python3.12"), "args": ["-I", str(SCRIPT), "mcp"]}
        for changes in ({"command": str(home / "wrapper")}, {"command": "python3"},
                        {"args": ["-I", "other.py", "mcp"]}, {"enabled": False},
                        {"args": [str(SCRIPT), "mcp"]}, {"env": {"TEST": "1"}}):
            entry = base | changes
            original = '[mcp_servers.leanharbor]\n' + ''.join(
                f'{key} = {json.dumps(value)}\n' for key, value in entry.items() if key != "env")
            if "env" in entry:
                original += 'env = { TEST = "1" }\n'
            config.write_text(original)
            with self.subTest(changes=changes), patch("builtins.input", side_effect=AssertionError), \
                    self.assertRaises(ClientError):
                setup(desktop=True)
            self.assertEqual(config.read_text(), original)
            self.assertFalse(settings_path().exists())

    def test_desktop_without_cli(self):
        from leanharbor_client import main
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = home / ".codex" / "config.toml"
        config.parent.mkdir()
        original = b'# keep me\n[mcp_servers.other]\ncommand = "other"'
        config.write_bytes(original)
        url = os.environ["LEANHARBOR_URL"]
        self.enterContext(patch.dict(os.environ, {
            "HOME": str(home), "USERPROFILE": str(home), "CODEX_HOME": "",
            "LEANHARBOR_URL": "", "LEANHARBOR_TOKEN": "", "PATH": "",
        }))
        self.enterContext(patch("leanharbor_client.codex", side_effect=AssertionError))
        with patch("sys.argv", ["bridge", "setup"]), patch("builtins.input", return_value=url), \
                patch("getpass.getpass", return_value=TOKEN), redirect_stdout(StringIO()):
            self.assertEqual(main(), 0)
        self.assertTrue(config.read_bytes().startswith(original))
        self.assertNotIn(TOKEN, config.read_text())
        entry = tomllib.loads(config.read_text())["mcp_servers"]["leanharbor"]
        req = {"jsonrpc":"2.0", "id":1, "method":"tools/call", "params":{"name":"leanharbor_projects"}}
        result = subprocess.run([entry["command"], *entry["args"]], check=True, capture_output=True,
                                text=True, input=json.dumps(req)+"\n", timeout=10)
        self.assertIn("example/lean", result.stdout)
        self.assertNotIn(TOKEN, result.stdout + result.stderr)
        with patch("builtins.input", side_effect=["REPLACE", url]), \
                patch("getpass.getpass", return_value=TOKEN), redirect_stdout(StringIO()):
            setup(desktop=True)
        self.assertEqual(config.read_text().count("[mcp_servers.leanharbor]"), 1)

    def test_desktop_preserves_conflicts_and_rejects_failed_auth(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=home))
        self.enterContext(patch.dict(os.environ, {"CODEX_HOME": str(home)}))
        config = home / "config.toml"
        for old in ('[mcp_servers.leanharbor]\ncommand="existing"', "invalid toml"):
            config.write_text(old)
            with self.assertRaises(ClientError):
                setup(desktop=True)
            self.assertEqual(config.read_text(), old)
        config.unlink()
        with patch("builtins.input", return_value=os.environ["LEANHARBOR_URL"]), \
                patch("getpass.getpass", return_value="z"*32), redirect_stdout(StringIO()), \
                self.assertRaises(ClientError):
            setup(desktop=True)
        self.assertFalse(config.exists())
        self.assertFalse(settings_path().exists())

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
        with patch.dict(os.environ, {"LEANHARBOR_URL": "http://another.invalid"}), self.assertRaises(ClientError):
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
                patch("getpass.getpass", return_value="z" * 32), redirect_stdout(StringIO()), \
                self.assertRaises(ClientError):
            setup()
        self.assertEqual(cmd.call_count, 2)
        self.assertFalse(settings_path().exists())

    def test_cli_history_and_report(self):
        self.cli("history", "--repo", "example/lean", "--branch", "feature/proof",
                 "--limit", "7", "--offset", "20", "--sha", "1a1a", "--state", "FAIL")
        self.assertEqual(self.api.calls[0][2], {
            "repo": ["example/lean"], "branch": ["feature/proof"], "limit": ["7"],
            "offset": ["20"], "sha": ["1a1a"], "state": ["FAIL"]})
        snapshot = dict(type="True", fingerprint="a"*64)
        self.report["audit"].update(statements=[snapshot], policy=dict(
            guard=dict(changes=[dict(name="Demo.main", before=None, after=snapshot)]),
            coverage=dict(missing=[f"Test{i}.lean" for i in range(48)])))
        self.assertEqual(json.loads(self.cli("report", "run1", "--full").stdout), self.report)
        trimmed = json.loads(self.cli("report", "run1").stdout)
        self.assertEqual(len(trimmed["log"]), 8192)
        self.assertNotIn("theorems", trimmed["audit"])
        self.assertNotIn("statements", trimmed["audit"])
        policy = trimmed["audit"]["policy"]
        self.assertEqual(policy["guard"]["changes"][0]["after"], {"fingerprint": "a"*64})
        self.assertEqual(policy["coverage"]["missing_count"], 48)
        self.assertEqual(len(policy["coverage"]["missing"]), 40)

    def test_warning_origins_survive_summary_and_mcp(self):
        counts = dict(policy="project", project=1, dependency=45, unknown=1, blocking=2)
        self.report["audit"]["warnings"] = counts
        dependency = dict(level="warning", origin="dependency")
        important = [dict(level="error", origin="dependency"),
                     dict(level="warning", origin="unknown"), dict(level="warning", origin="project")]
        self.report["diagnostics"] = [dict(level="info")] + [dependency] * 45 + important[1:] + important[:1]
        message = dict(jsonrpc="2.0", id=1, method="tools/call",
                       params=dict(name="leanharbor_report", arguments={"id": "run1"}))
        reply = json.loads(self.cli("mcp", payload=json.dumps(message)).stdout)["result"]
        self.assertFalse(reply["isError"])
        summary = json.loads(reply["content"][0]["text"])
        self.assertEqual(summary, json.loads(self.cli("report", "run1").stdout))
        self.assertTrue(summary["diagnostics_truncated"])
        self.assertEqual(summary["diagnostics"], important + [dependency] * 3 + [dict(level="info")])
        self.assertEqual(summary["diagnostics_omitted"], 42)
        self.assertEqual(summary["audit"]["warnings"], counts)
        self.assertEqual(Client().report("run1", full=True), self.report)
        self.assertIn("audit.warnings", self.cli("report", "--help").stdout)

    def test_mcp_batch_failure_and_live_resources(self):
        batches = {"completed": 1, "total": 4, "modules_completed": 32,
                   "modules_total": 96, "retries": 1}
        counts = {"policy": "project", "project": 0, "dependency": 1229,
                  "unknown": 0, "blocking": 0}
        execution = {"warnings": counts, "dependency_warning_files": ["OAI/Test.lean"]}
        progress = {"phase": "loading", "batches": batches,
                    "resources": {"map_count": 52867, "max_map_count": 65530}}
        result = {"run_id": "run1", "state": "RUNNING", "stage": "audit",
                  "audit_progress": progress, "execution": execution}
        self.api.replies["/api/state"]["projects"][0]["result"] = result
        live, = json.loads(self.cli("resources").stdout)
        self.assertEqual(live["batches"], batches)
        self.assertEqual(live["warnings"], counts)
        self.assertFalse(live["map_warning"])
        project, = Client().projects()
        self.assertEqual(project["result"]["execution"], {"warnings": counts})
        self.assertEqual(project["result"]["audit_progress"], progress)
        failure = {"kind": "memory_mapping", "oom_kill_delta": 0, "requested_bytes": 74465896,
                   "peak_map_count": 52867, "max_map_count": 65530}
        result.update(state="FAIL", failure=failure)
        self.report.update(state="FAIL", failure=failure, execution=execution,
                           audit={"batches": batches, "declarations_complete": False,
                                  "leanchecker": "not_run"})
        wire = "".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": "tools/call",
                                   "params": {"name": "leanharbor_" + name, "arguments": args}})
                       + "\n" for i, (name, args) in enumerate([
                           ("resources", {}), ("report", {"id": "run1"}),
                           ("report", {"id": "run1", "full": True})]))
        rows, report, full = [json.loads(json.loads(line)["result"]["content"][0]["text"])
                              for line in self.cli("mcp", payload=wire).stdout.splitlines()]
        self.assertIsNone(rows[0]["batches"])
        self.assertIsNone(rows[0]["sample"])
        self.assertEqual(rows[0]["failure"], failure)
        self.assertEqual(report["failure"], failure)
        self.assertEqual(report["audit"], self.report["audit"])
        self.assertEqual(report["execution"], {"warnings": counts})
        self.assertEqual(full, self.report)

    def test_dependency_examples_never_displace_proof_warnings(self):
        ordinary = {"level": "warning", "origin": "dependency", "message": "deprecated"}
        proof = ordinary | {"proof_sensitive": True, "message": "placeholder"}
        legacy = ordinary | {"message": "declaration uses ‘sorry’"}
        error = {"level": "error", "origin": "dependency"}
        self.report.update(audit=None, execution={"warnings": {"policy": "project"}},
                           diagnostics=[ordinary] * 15 + [proof, legacy, error])
        client = Client()
        sample = client.report("run1")
        self.assertEqual(sample["diagnostics"], [error, proof, legacy] + [ordinary] * 3)
        self.assertEqual(sample["diagnostics_omitted"], 12)
        self.assertTrue(sample["diagnostics_truncated"])
        self.assertEqual(client.report("run1", full=True), self.report)
        self.report["execution"]["warnings"]["policy"] = "all"
        strict = client.report("run1")
        self.assertEqual(strict["diagnostics"], [error, proof, legacy] + [ordinary] * 15)
        self.assertNotIn("diagnostics_omitted", strict)

    def test_legacy_warning_origin_is_not_inferred(self):
        warning = dict(level="warning", file="vendor/Demo.lean")
        self.report["diagnostics"] = [dict(level="info")] * 40 + [warning]
        summary = Client().report("run1")
        self.assertNotIn("warnings", summary["audit"])
        self.assertEqual(summary["diagnostics"][0], warning)

    def test_theorem_browser_cli_and_mcp(self):
        run = "c" * 32
        row = {"name": "Demo.lemma₁", "type": "∀ n : ℕ, n ≤ n", "unfinished": True}
        result = {"id": run, "sha": SHA, "items": [row], "selected": row,
                  "tree": {"name": row["name"], "children": []},
                  "blockers": [{"name": row["name"], "affected_count": 2}]}
        self.api.replies["/api/theorems"] = result
        filters = dict(q="ℕ & ≤ + #", module="Test.A", status="main", limit=7, offset=3,
                       name=row["name"], direction="dependents", depth=6)
        flags = [v for k, arg in filters.items() for v in ("--" + k, str(arg))]
        self.assertEqual(json.loads(self.cli("theorems", run, *flags).stdout), result)
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "leanharbor_theorems", "arguments": {"id": run, **filters}}}
        response = json.loads(self.cli("mcp", payload=json.dumps(message)).stdout)["result"]
        self.assertFalse(response["isError"])
        self.assertEqual(json.loads(response["content"][0]["text"]), result)
        params = {"id": [run], **{k: [str(v)] for k, v in filters.items()}}
        self.assertEqual(self.api.calls, [("GET", "/api/theorems", params, None)] * 2)

    def test_theorem_browser_rejects_invalid_queries_and_mismatched_runs(self):
        run = "c" * 32
        for bad in (dict(id="c"*20), dict(id="ticket"), dict(id="../state"), dict(depth=7),
                    dict(depth=0), dict(offset=-1), dict(limit=101), dict(limit=True),
                    dict(status="PASS"), dict(direction="bad"), dict(name="a"*4097),
                    dict(q="a"*257), dict(module="a"*4097), dict(wait=5)):
            with self.subTest(bad=bad), self.assertRaises(ClientError):
                execute("theorems", {"id": run} | bad, mcp=True)
        self.assertFalse(self.api.calls)
        self.assertIn("0.6.3", self.cli("theorems", run, code=2).stderr)
        self.assertEqual(self.api.calls, [("GET", "/api/theorems", {"id": [run]}, None)])
        self.api.replies["/api/theorems"] = {"id": "a"*32, "sha": SHA}
        with self.assertRaisesRegex(ClientError, "run ID mismatch"):
            Client().theorems(run)
        self.api.replies["/api/theorems"] = {"id": run, "sha": "abc"}
        with self.assertRaisesRegex(ClientError, "SHA"):
            Client().theorems(run)

    def test_compare_cli_and_mcp_preserve_direction_and_evidence(self):
        base, head = "a"*32, "b"*32
        result = dict(base=dict(id=base, sha=SHA), head=dict(id=head, sha="b"*40),
                      items=[dict(name="Demo.lemma₁", type_changed=None, proof_changed=True)],
                      counts={"proof": 1}, warnings=["partial"])
        self.api.replies["/api/compare"] = result
        filters = dict(status="proof", q="lemma₁ & ≤ + #", offset=20, limit=7)
        flags = [value for key, arg in filters.items() for value in ("--" + key, str(arg))]
        self.assertEqual(json.loads(self.cli("compare", base, head, *flags).stdout), result)
        args = dict(base=base, head=head, **filters)
        message = dict(jsonrpc="2.0", id=1, method="tools/call",
                       params=dict(name="leanharbor_compare", arguments=args))
        response = json.loads(self.cli("mcp", payload=json.dumps(message)).stdout)["result"]
        self.assertFalse(response["isError"])
        self.assertEqual(json.loads(response["content"][0]["text"]), result)
        params = {key: [str(value)] for key, value in args.items()}
        self.assertEqual(self.api.calls, [("GET", "/api/compare", params, None)] * 2)

    def test_compare_rejects_invalid_ids_filters_and_mismatched_responses(self):
        base, head = "a"*32, "b"*32
        for bad in (dict(base=head), dict(base="a"*20), dict(head=SHA), dict(head="A"*32),
                    dict(base="../state"), dict(head="run1"), dict(offset=-1), dict(offset=2**31),
                    dict(limit=True), dict(limit=0), dict(limit=101), dict(status="PASS"),
                    dict(q="x"*257), dict(wait=1)):
            with self.subTest(bad=bad), self.assertRaises(ClientError):
                execute("compare", dict(base=base, head=head) | bad, mcp=True)
        self.assertFalse(self.api.calls)
        self.assertIn("0.7.1", self.cli("compare", base, head, code=2).stderr)
        self.assertEqual(self.api.calls, [("GET", "/api/compare", {"base": [base], "head": [head]}, None)])
        valid = dict(base=dict(id=base, sha=SHA), head=dict(id=head, sha=SHA))
        for side in ("base", "head"):
            for bad in (None, {"id": "c"*32, "sha": SHA}, {"id": valid[side]["id"], "sha": "bad"}):
                self.api.replies["/api/compare"] = valid | {side: bad}
                with self.subTest(side=side, bad=bad), self.assertRaises(ClientError):
                    Client().compare(base, head)
        # Different attempts of the same commit are legitimate.
        self.api.replies["/api/compare"] = valid
        self.assertEqual(Client().compare(base, head), valid)

    def test_export_cli_and_read_only_mcp(self):
        rid = "fa" * 16
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root / "proof.html"
        route = "/api/export/" + rid
        data = "<html>证明</html>".encode() * 10000
        checksum = hashlib.sha256(data).hexdigest()
        headers = {"Content-Type": "text/html; charset=utf-8", "X-Content-SHA256": checksum,
                   "X-LeanHarbor-Redacted": "0"}
        self.api.replies[route] = 200, data, headers
        result = self.cli("export", rid, "--format", "html", "--output", str(path))
        self.assertEqual(path.read_bytes(), data)
        if os.name != "nt":
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(result.stdout)["sha256"], checksum)
        self.assertEqual(self.api.calls[-1], ("GET", route, {"format": ["html"], "redacted": ["0"]}, None))
        with self.assertRaisesRegex(ClientError, "--format html --output report.html"):
            execute("export", {"id": rid, "format": "html", "redacted": False}, mcp=True)
        data = b'{"count":4}'
        headers.update({"Content-Type": "application/json", "X-Content-SHA256": hashlib.sha256(data).hexdigest(),
                        "X-LeanHarbor-Redacted": "1"})
        self.api.replies[route] = 200, data, headers
        wire = {"id": 1, "jsonrpc": "2.0", "method": "tools/call",
                "params": {"name": "leanharbor_export", "arguments": {"id": rid}}}
        reply = json.loads(self.cli("mcp", payload=json.dumps(wire)).stdout)["result"]
        self.assertFalse(reply["isError"])
        value = json.loads(reply["content"][0]["text"])
        self.assertTrue(value["redacted"])
        self.assertEqual(value["content"], data.decode())
        self.assertEqual(self.api.calls[-1][2], {"format": ["json"], "redacted": ["1"]})
        self.assertIn("already exists", self.cli("export", rid, "--redacted", "-o", str(path), code=2).stderr)
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), checksum)
        if os.name != "nt":
            link = root / "link"
            link.symlink_to(root / "missing")
            self.cli("export", rid, "--redacted", "-o", str(link), code=2)
            self.assertTrue(link.is_symlink())
            self.assertFalse(link.exists())

    def test_export_refuses_invalid_or_unverified_results(self):
        rid = "be" * 16
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root / "result.md"
        for args in ({"id": "../state"}, {"id": rid, "format": "pdf"},
                     {"id": rid, "redacted": 1}, {"id": rid, "output": str(path)}):
            with self.assertRaises(ClientError):
                execute("export", args, mcp=True)
        self.assertFalse(self.api.calls)
        with self.assertRaisesRegex(ClientError, "0.9.0"):
            Client().export(rid)
        route = "/api/export/" + rid
        data = b"confidential"
        headers = {"Content-Type": "text/markdown", "X-Content-SHA256": hashlib.sha256(data).hexdigest(),
                   "X-LeanHarbor-Redacted": "1"}
        for status, fields, cause in ((409, {}, "completed"), (302, {}, "Redirect refused"),
                                      (200, {"X-Content-SHA256": "a"*64}, "SHA-256 mismatch"),
                                      (200, {"X-Content-SHA256": ""}, "invalid export SHA"),
                                      (200, {"X-LeanHarbor-Redacted": "0"}, "redaction"),
                                      (200, {"Content-Type": "text/html"}, "type")):
            self.api.replies[route] = status, data, headers | fields
            with self.subTest(cause=cause), self.assertRaisesRegex(ClientError, cause):
                Client().export(rid, "md", output=path)
            self.assertEqual(list(root.iterdir()), [])

    def test_target_cannot_repeat_sha(self):
        with self.assertRaisesRegex(ClientError, "Lake target"):
            Client().verify("example/lean", "main", SHA, targets=SHA[:8].upper())
        self.assertFalse(any(call[0] == "POST" for call in self.api.calls))

    def test_queue_modes_and_cancelled_ticket(self):
        self.api.replies["/api/queue"] = {"jobs": []}
        self.assertEqual(json.loads(self.cli("queue", "a"*20).stdout), {"jobs": []})
        self.cli("verify", "example/lean", "main", SHA, "--mode", "quick", "--targets", "Mini", "--no-fail-fast")
        self.assertEqual(self.api.calls[-1][3], dict(repo="example/lean", branch="main", sha=SHA,
                                                    mode="quick", targets="Mini", fail_fast=False))
        self.ticket.update(state="CANCELLED", run_id=None)
        self.cli("request", "job1", code=1)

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

    def test_automatic_run_id_over_mcp(self):
        self.report.update(request=None, state="FAIL")
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "leanharbor_request", "arguments": {"request": "run1", "sha": SHA}}}
        response = json.loads(self.cli("mcp", payload=json.dumps(message)).stdout)["result"]
        self.assertFalse(response["isError"])
        data = json.loads(response["content"][0]["text"])
        self.assertIsNone(data["request"])
        self.assertEqual(data["run_id"], "run1")
        self.assertEqual(data["state"], "FAIL")
        self.assertEqual(data["report"]["id"], data["run_id"])
        self.assertEqual(len(data["report"]["log"]), 8192)
        self.assertEqual([item[:2] for item in self.api.calls],
                         [("GET", "/api/requests/run1"), ("GET", "/api/history/run1")])
        with self.assertRaisesRegex(ClientError, "SHA mismatch"):
            Client().request("run1", sha="e" * 40)
        self.report["id"] = "other"
        with self.assertRaisesRegex(ClientError, "ID mismatch"):
            Client().request("run1")

    def test_live_audit_progress_and_project_ids_over_mcp(self):
        marker, run_id = "af" * 10, "b1" * 16
        progress = {"phase": "theorems", "current": 100, "total": 301, "eta": 8}
        execution = {"reused": ["audit"], "resumed_from": "ce"*16, "stage_seconds": {"build": 5}}
        schedule = {"allowed": False, "reason": "memory"}
        self.api.replies["/api/state"]["projects"] = [
            {"repo": "example/lean", "id": "c5" * 10, "request": marker,
             "source": {"request": marker, "sha": SHA},
             "result": {"request": marker, "run_id": run_id, "audit_progress": progress, "execution": execution}},
            {"repo": "example/waiting", "result": None, "schedule": schedule},
        ]
        self.api.replies["/api/history/" + run_id] = self.report | {
            "id": run_id, "state": "RUNNING", "audit": None, "audit_progress": progress, "execution": execution,
        }
        calls = [("projects", {}), ("report", {"id": run_id}), ("request", {"request": marker})]
        wire = "".join(json.dumps({
            "jsonrpc": "2.0", "id": i, "method": "tools/call",
            "params": {"name": "leanharbor_" + name, "arguments": args},
        }) + "\n" for i, (name, args) in enumerate(calls))
        replies = [json.loads(line)["result"] for line in self.cli("mcp", payload=wire).stdout.splitlines()]
        self.assertEqual([r["isError"] for r in replies], [False, False, True])
        projects, report, error = (r["content"][0]["text"] for r in replies)
        self.assertNotIn("request", projects)
        first, waiting = json.loads(projects)
        self.assertEqual(first["result"], {"run_id": run_id, "audit_progress": progress, "execution": execution})
        self.assertEqual(waiting["schedule"], schedule)
        self.assertEqual(json.loads(report)["execution"], execution)
        self.assertEqual(first["source"], {"sha": SHA})
        self.assertIsNone(waiting["result"])
        self.assertEqual(json.loads(report)["audit_progress"], progress)
        self.assertEqual(json.loads(report)["request"], "job1")
        self.assertIn("result.run_id", error)
        self.assertIn("configuration marker", self.cli("report", first["id"], code=2).stderr)
        self.assertEqual([item[:2] for item in self.api.calls],
                         [("GET", "/api/state"), ("GET", "/api/history/" + run_id)])

    def test_about_mcp_and_older_server(self):
        old = json.loads(self.cli("about").stdout)
        self.assertEqual(old["client_version"], "1.1.2")
        self.assertIsNone(old["version"])
        self.assertIsNone(old["update_available"])
        about = {"version": "0.5.4", "latest": "0.5.3", "update_available": False,
                 "checked_at": 100, "stale": False, "checking": True}
        self.api.replies["/api/state"]["about"] = about | {"internal": "hidden"}
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "leanharbor_about"}}
        response = json.loads(self.cli("mcp", payload=json.dumps(message) + "\n").stdout)["result"]
        self.assertFalse(response["isError"])
        self.assertEqual(json.loads(response["content"][0]["text"]), about | {"client_version": "1.1.2"})
        self.assertEqual(self.api.calls, [("GET", "/api/state", {}, None)] * 2)

    def test_resources_cli_and_read_only_mcp(self):
        ident = "c5" * 10
        plan = dict(configured_build_threads=4, configured_replay_threads=2, build_threads=2,
                    replay_threads=1, cpu_count=4, memory_limit_bytes=12 << 30, available_memory_bytes=6 << 30,
                    max_map_count=65530, reasons=["memory"])
        sample = dict(map_count=850, peak_map_count=990, max_map_count=1000, sampled_at=999)
        memory = dict(memory_bytes=8 << 30, memory_limit_bytes=12 << 30)
        result = dict(state="RUNNING", run_id="ab" * 16, sha=SHA, stage="audit",
                      execution=dict(resource_plan=plan), audit_progress=dict(phase="loading", resources=sample))
        project = dict(id=ident, repo="example/lean", branch="main", verifier_memory=memory, result=result)
        self.api.replies["/api/state"]["projects"] = [project, project | {"branch": "dev", "id": "bb" * 10}]
        row, = json.loads(self.cli("resources", "--repo", "example/lean", "--branch", "main").stdout)
        self.assertEqual(row["resource_plan"], plan)
        self.assertEqual(row["sample"], sample)
        self.assertEqual(row["verifier_memory"], memory)
        self.assertEqual(row["map_pressure_percent"], 85)
        self.assertIs(row["map_warning"], True)
        result.update(stage="replay", audit_progress=dict(phase="replay", replay=sample | {"map_count": 840}))
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "leanharbor_resources", "arguments": {"id": ident.upper()}}}
        response = json.loads(self.cli("mcp", payload=json.dumps(message) + "\n").stdout)["result"]
        self.assertFalse(response["isError"])
        detail, = json.loads(response["content"][0]["text"])
        self.assertEqual(detail["map_pressure_percent"], 84)
        self.assertIs(detail["map_warning"], False)
        result.update(state="FAIL", failure=dict(kind="memory_mapping"))
        done, = Client().resources(id=ident)
        self.assertEqual(done["failure"], result["failure"])
        self.assertIsNone(done["sample"])
        self.assertIsNone(done["map_warning"])
        self.assertEqual(self.api.calls, [("GET", "/api/state", {}, None)] * 3)

    def test_resources_missing_and_invalid_evidence(self):
        client = Client()
        with self.assertRaises(ClientError):
            client.resources(id="ab" * 16)
        self.assertEqual(self.api.calls, [])
        project = self.api.replies["/api/state"]["projects"][0]
        for result in (None, [], {"execution": "bad"}, {"state": "RUNNING", "audit_progress": []},
                       {"state": "RUNNING", "audit_progress": {"resources": {"map_count": 1, "max_map_count": 0}}},
                       {"state": "RUNNING", "audit_progress": {"resources": {"peak_map_count": 9, "max_map_count": 10}}}):
            project["result"] = result
            row, = client.resources()
            for key in ("resource_plan", "map_warning", "map_pressure_percent", "failure", "verifier_memory"):
                self.assertIsNone(row[key])

    def test_versions_filters_and_selected_trial_over_mcp(self):
        project_id = "c5" * 10
        trial = {"sha": SHA, "target": "v4.37.1", "state": "FAIL", "stage": "build",
                 "started": 100, "finished": 120, "summary": "error",
                 "log": "x" * 9000 + "final", "diagnostics": [{"line": 7, "message": "y" * 1500}] * 42,
                 "extra": "internal"}
        trial["diagnostics"].append(dict(level="warning", origin="project", message="w" * 1500))
        versions = {"lean": "v4.36.0", "mathlib": "v4.36.0", "status": "available",
                    "latest_lean": "v4.37.1", "latest_mathlib": "v4.37.1", "target": "v4.37.1",
                    "warning": True, "checked_at": 110, "stale": False, "sha": SHA}
        project = {"id": project_id, "repo": "example/lean", "branch": "main",
                   "version_policy": "stable", "versions": versions, "upgrade": trial}
        self.api.replies["/api/state"] = {
            "projects": [project, project | {"id": "aa" * 10, "branch": "dev"},
                         project | {"id": "bb" * 10, "repo": "example/other"}],
            "log": "regular verification",
        }
        projects = json.loads(self.cli("projects").stdout)
        self.assertNotIn("versions", projects[0])
        self.assertNotIn("upgrade", projects[0])
        summary, = json.loads(self.cli("versions", "--repo", "example/lean", "--branch", "main").stdout)
        self.assertEqual(summary["versions"], versions)
        self.assertEqual(summary["version_policy"], "stable")
        self.assertEqual(summary["upgrade"]["state"], "FAIL")
        self.assertNotIn("log", summary["upgrade"])
        self.assertNotIn("diagnostics", summary["upgrade"])
        self.assertNotIn("extra", summary["upgrade"])
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "leanharbor_versions", "arguments": {"id": project_id.upper()}}}
        response = json.loads(self.cli("mcp", payload=json.dumps(message) + "\n").stdout)["result"]
        self.assertFalse(response["isError"])
        detail, = json.loads(response["content"][0]["text"])
        self.assertEqual(detail["id"], project_id)
        self.assertEqual(detail["upgrade"]["log"], trial["log"][-8192:])
        self.assertEqual(len(detail["upgrade"]["diagnostics"]), 40)
        self.assertEqual(len(detail["upgrade"]["diagnostics"][0]["message"]), 1024)
        self.assertEqual(detail["upgrade"]["diagnostics"][0]["origin"], "project")
        self.assertEqual(self.api.calls, [("GET", "/api/state", {}, None)] * 2 +
                         [("GET", "/api/state", {"id": [project_id]}, None)])
        self.assertEqual(Client().versions(id=project_id, branch="dev"), [])

    def test_distinct_branch_and_run_dependency_snapshots(self):
        dep = {"name": "mathlib", "version": "v4.37.1", "rev": "aa" * 20}
        branch = {"sha": "bc" * 20, "lean": "v4.37.1", "mathlib": "v4.37.1",
                  "dependencies": [dep | {"url": "internal"}]}
        run = {"sha": SHA, "lean": "v4.36.0", "mathlib": "v4.36.0",
               "dependencies": [{"name": "mathlib", "version": "v4.36.0", "rev": "bb" * 20},
                                {"name": "local", "version": None, "rev": None}]}
        self.report["dependencies_info"] = run
        self.api.replies["/api/state"]["projects"][0].update(
            versions=branch, result={"run_id": "run1", "dependencies_info": run, "request": "hidden"})
        row, = Client().versions()
        self.assertEqual(row["versions"]["dependencies"], [dep])
        self.assertEqual(row["versions"]["sha"], branch["sha"])
        self.assertEqual(row["result"], {"run_id": "run1", "dependencies_info": run})
        self.assertEqual(Client().projects()[0]["result"], {"run_id": "run1"})
        self.assertEqual(Client().report("run1")["dependencies_info"], run)

    def test_versions_old_server_and_invalid_project_id(self):
        self.cli("versions", "--id", "../state", code=2)
        self.cli("versions", "--id", SHA, code=2)
        self.assertFalse(self.api.calls)
        row, = Client().versions()
        self.assertEqual(row["repo"], "example/lean")
        self.assertIsNone(row["versions"])
        self.assertIsNone(row["upgrade"])
        self.assertIsNone(row["version_policy"])

    def test_poll_running_automatic_run_to_completion(self):
        self.report.update(request=None, state="RUNNING")
        with patch("leanharbor_client.time", wraps=time) as clock:
            clock.sleep.side_effect = lambda n: self.report.update(state="PASS")
            data = Client().request("run1", sha=SHA, wait=5)
        self.assertEqual(data["state"], "PASS")
        self.assertEqual(data["report"]["sha"], SHA)
        self.assertEqual([c[1] for c in self.api.calls],
                         ["/api/requests/run1", "/api/history/run1", "/api/history/run1"])
        self.report["state"] = "RUNNING"
        timed_out = json.loads(self.cli("request", "run1", "--wait", "1", code=3).stdout)
        self.assertEqual(timed_out, {"timed_out": True, "request": None, "run_id": "run1", "sha": SHA})
        self.assertTrue(all(call[0] == "GET" for call in self.api.calls))

    def test_run_id_resolves_explicit_ticket_and_requires_consistent_report(self):
        data = Client().request("run1", sha=SHA)
        self.assertEqual(data["request"], "job1")
        self.assertEqual(data["state"], "PASS")
        self.ticket["run_id"] = "other"
        with self.assertRaisesRegex(ClientError, "ID mismatch"):
            Client().request("run1")
        self.ticket.update(run_id="run1", sha="e"*40)
        with self.assertRaisesRegex(ClientError, "SHA mismatch"):
            Client().request("run1")
        self.ticket.update(sha=SHA, state="FAIL")
        with self.assertRaisesRegex(ClientError, "does not match"):
            Client().request("run1")

    def test_fallback_only_for_unknown_ticket(self):
        with self.assertRaisesRegex(ClientError, "HTTP 404"):
            Client().request("unknown")
        self.assertEqual([c[1] for c in self.api.calls], ["/api/requests/unknown", "/api/history/unknown"])
        self.api.calls.clear()
        with patch.dict(os.environ, {"LEANHARBOR_TOKEN": "x"*32}), self.assertRaisesRegex(ClientError, "401"):
            Client().request("run1")
        self.assertEqual(len(self.api.calls), 1)
        with patch.object(Client, "api", side_effect=ClientError("network")) as call:
            with self.assertRaisesRegex(ClientError, "network"):
                Client().request("run1")
            call.assert_called_once()
        self.api.calls.clear()
        del self.api.replies["/api/requests/job1"]
        with self.assertRaisesRegex(ClientError, "HTTP 404"):
            Client().verify("example/lean", "main", SHA, wait=1)
        self.assertEqual([c[1] for c in self.api.calls], ["/api/verify", "/api/requests/job1"])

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
        self.assertEqual(replies[0]["result"]["serverInfo"]["version"], "1.1.2")
        tools = {t["name"]: t for t in replies[1]["result"]["tools"]}
        self.assertEqual(len(tools), 13)
        resources = tools["leanharbor_resources"]
        self.assertTrue(resources["annotations"]["readOnlyHint"])
        self.assertFalse(resources["annotations"]["openWorldHint"])
        self.assertEqual(set(resources["inputSchema"]["properties"]), {"id", "repo", "branch"})
        self.assertTrue(tools["leanharbor_capabilities"]["annotations"]["readOnlyHint"])
        export = tools["leanharbor_export"]
        self.assertTrue(export["annotations"]["readOnlyHint"])
        self.assertFalse(export["annotations"]["openWorldHint"])
        self.assertEqual(export["inputSchema"]["required"], ["id"])
        self.assertNotIn("output", export["inputSchema"]["properties"])
        compare = tools["leanharbor_compare"]
        self.assertTrue(compare["annotations"]["readOnlyHint"])
        self.assertFalse(compare["annotations"]["openWorldHint"])
        self.assertEqual(compare["inputSchema"]["required"], ["base", "head"])
        self.assertIn("proof", compare["inputSchema"]["properties"]["status"]["enum"])
        browse = tools["leanharbor_theorems"]
        self.assertTrue(browse["annotations"]["readOnlyHint"])
        self.assertFalse(browse["annotations"]["openWorldHint"])
        self.assertEqual(browse["inputSchema"]["required"], ["id"])
        self.assertIn("main", browse["inputSchema"]["properties"]["status"]["enum"])
        self.assertTrue(tools["leanharbor_about"]["annotations"]["readOnlyHint"])
        self.assertTrue(tools["leanharbor_versions"]["annotations"]["readOnlyHint"])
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
               "JOURNAL_ROOT": str(root), "LEANHARBOR_TOKEN": TOKEN, "LEANHARBOR_API_VERSION": "auto",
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
        worker = Harbor(env | {"REQUEST": project["request"]}, root / "mirror", root)
        client = Client()
        self.assertEqual(client.capabilities()["api_version"], "1")
        self.assertIn("export", client.capabilities()["features"])
        self.assertEqual(client.projects()[0]["repo"], env["REPO"])
        self.assertEqual(client.history(offset=2**31-1)["runs"], [])
        self.assertEqual(client.queue(worker.ident), {"jobs": []})
        with patch.dict(os.environ, {"LEANHARBOR_API_VERSION": "legacy"}):
            self.assertEqual(Client().projects()[0]["repo"], env["REPO"])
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
        self.assertEqual(client.request(result["run_id"], sha=earlier)["request"], ticket)
        worker.build = lambda sha: None
        self.assertTrue(worker.verify_once())
        automatic = client.history(limit=1)["runs"][0]
        self.assertIsNone(automatic["request"])
        alias = client.api("requests/" + automatic["id"], resolve_run=True)
        self.assertEqual(alias["kind"], "run")
        self.assertEqual(alias["run_id"], automatic["id"])
        result = client.request(automatic["id"], sha=automatic["sha"])
        self.assertEqual(result["state"], "PASS")
        self.assertEqual(result["report"]["id"], automatic["id"])
        self.assertIsNone(result["request"])

        # The export must describe the exact historical run, not the latest tip.
        full = client.export(history["runs"][0]["id"], redacted=False)
        self.assertEqual(json.loads(full["content"])["report"]["run"]["sha"], earlier)
        for fmt in ("html", "md", "json", "svg"):
            with self.subTest(format=fmt):
                doc = client.export(automatic["id"], fmt)
                self.assertNotIn(env["REPO"], doc["content"])
                self.assertNotIn(automatic["sha"], doc["content"])
                self.assertTrue(doc["content"])
                self.assertEqual(hashlib.sha256(doc["content"].encode()).hexdigest(), doc["sha256"])
