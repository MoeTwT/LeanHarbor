"""Run the integration case with TEST_LEAN=1 and the repository's test toolchain."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from audit import compile_inspector, run_audit


class TestAudit(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def check_mcp_browser(self, report, fixed):
        """Take actual compiled metadata through the journal, HTTP and stdio MCP."""
        import dashboard
        import sys
        import threading
        from unittest.mock import patch

        server = dashboard.ThreadingHTTPServer(("127.0.0.1", 0), dashboard.Handler)
        token = "loopback-test-" * 3
        self.enterContext(patch.object(dashboard, "API_TOKEN", token))
        self.enterContext(patch.dict(os.environ, dict(
            JOURNAL_ROOT=str(self.work), REPORT_ROOT=str(self.work), LEANHARBOR_TOKEN=token,
            LEANHARBOR_URL=f"http://127.0.0.1:{server.server_port}")))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        worker = dashboard.from_project({"repo": "Example/Demo"})
        sha = "d"*40
        worker.journal.publish(worker.ident, sha, "", [(sha, "Fixture")], [])
        rid, _, _ = worker.journal.claim(worker, sha)
        worker.journal.finish(rid, "FAIL", 100, "", report, "")
        script = Path(__file__).resolve().parents[1] / "leanharbor_client.py"
        message = dict(jsonrpc="2.0", id=1, method="tools/call", params=dict(
            name="leanharbor_theorems", arguments=dict(id=rid, name="downstream", q="True")))
        output = subprocess.check_output([sys.executable, "-I", str(script), "mcp"],
                                         input=json.dumps(message)+"\n", text=True, timeout=15)
        result = json.loads(output)["result"]
        self.assertFalse(result["isError"], result)
        data = json.loads(result["content"][0]["text"])
        self.assertEqual(data["sha"], sha)
        self.assertEqual(data["total"], 4)
        self.assertEqual(data["selected"]["source_url"],
                         f"https://github.com/Example/Demo/blob/{sha}/Demo.lean#L3")
        self.assertEqual(data["blockers"][0]["path"], ["downstream", "gap"])
        self.assertEqual(data["selected"]["axiom_paths"][0]["path"], ["downstream", "gap", "sorryAx"])

        other = "e"*40
        worker.journal.publish(worker.ident, other, "", [(other, "Fixed")], [])
        head, _, _ = worker.journal.claim(worker, other)
        worker.journal.finish(head, "PASS", 120, "", fixed, "")
        message["params"] = dict(name="leanharbor_compare", arguments=dict(base=rid, head=head))
        output = subprocess.check_output([sys.executable, "-I", str(script), "mcp"],
                                         input=json.dumps(message)+"\n", text=True, timeout=15)
        result = json.loads(output)["result"]
        self.assertFalse(result["isError"], result)
        diff = json.loads(result["content"][0]["text"])
        self.assertEqual(diff["counts"]["closed"], 2)
        self.assertEqual(diff["declared_axioms"]["removed"], ["customProof"])
        items = {item["name"]: item for item in diff["items"]}
        self.assertIs(items["gap"]["type_changed"], False)
        self.assertIs(items["gap"]["proof_changed"], True)
        self.assertIs(items["downstream"]["proof_changed"], False)
        self.assertIn("closed", items["downstream"]["changes"])

    def test_rejects_missing_objects(self):
        result = run_audit(self.work, self.fail)
        self.assertFalse(result["ok"])
        self.assertIn("compiled project modules", result["errors"][0])

    def test_toolchain_modes_and_module_roots(self):
        lib = self.work / ".lake/build/lib/lean"
        for mod in ("A", "A/B", "A/C", "Other", "Orphan"):
            output = lib / (mod + ".olean")
            output.parent.mkdir(parents=True, exist_ok=True)
            output.touch()
            if mod != "Orphan":
                source = self.work / "src" / (mod + ".lean")
                source.parent.mkdir(parents=True, exist_ok=True)
                source.touch()
        calls = []

        def fake_check(*cmd, replay_modules=()):
            calls.append(cmd)
            if cmd[:4] == ("lake", "env", "lean", "--run"):
                Path(cmd[-1]).write_text(json.dumps({
                    "checker_available": available,
                    "declarations": {"theorems": []},
                }))
            elif fail:
                raise subprocess.CalledProcessError(fail, cmd)

        available, fail = False, False
        report = run_audit(self.work, fake_check)
        self.assertEqual(report["modules"], ["A", "A.B", "A.C", "Other"])
        self.assertTrue(report["ok"])
        self.assertEqual(report["leanchecker"], "unavailable")
        self.assertFalse(run_audit(self.work, fake_check, "yes")["ok"])
        available = True
        self.assertEqual(run_audit(self.work, fake_check, "no")["leanchecker"], "disabled")
        self.assertEqual(len(calls), 3)
        self.assertEqual(run_audit(self.work, fake_check)["leanchecker"], "passed")
        self.assertEqual(calls[-1], ("lake", "env", "leanchecker", "--verbose", "A", "Other"))
        fail = 139
        report = run_audit(self.work, fake_check)
        self.assertFalse(report["ok"])
        self.assertEqual(report["leanchecker"], "failed")
        self.assertTrue(report["errors"])
        self.assertEqual(report["leanchecker_exit_code"], 139)

    @unittest.skipUnless(os.getenv("TEST_LEAN") == "1", "set TEST_LEAN=1 for real Lean")
    def test_compiled_theorems_across_modules(self):
        def check(*cmd, replay_modules=()):
            subprocess.run(cmd, cwd=self.work, check=True, timeout=120)

        toolchain = os.getenv("TEST_AUDIT_TOOLCHAIN", "leanprover/lean4:v4.19.0")
        (self.work / "lean-toolchain").write_text(toolchain + "\n")
        (self.work / "lakefile.toml").write_text(
            'name = "Demo"\ndefaultTargets = ["Demo"]\n[[lean_lib]]\nname = "Demo"\n')
        (self.work / "Demo").mkdir()
        base = self.work / "Demo/Base.lean"
        base.write_text("axiom customProof : True\n"
                        "theorem localFact : True := customProof\n"
                        "theorem gap : True := by sorry\n"
                        "def placeholder : Nat := by sorry\n")
        (self.work / "Demo.lean").write_text("import Demo.Base\n"
                                             "theorem usesFact : True := localFact\n"
                                             "theorem downstream : True := gap\n")
        check("lake", "build")
        report = run_audit(self.work, check)
        self.assertFalse(report["errors"], report)
        self.assertFalse(report["ok"])
        self.assertEqual(report["declared_axioms"], ["customProof"])
        self.assertIn("placeholder", report["unfinished_definitions"])
        self.assertEqual(report["unfinished_count"], 2)
        self.assertEqual(report["theorem_count"], 4)
        rows = {t["name"]: t for t in report["theorems"]}
        self.assertEqual(rows["usesFact"]["dependencies"], ["localFact"])
        self.assertEqual(rows["usesFact"]["axioms"], ["customProof"])
        self.assertEqual(rows["downstream"]["axioms"], ["sorryAx"])
        self.assertEqual(rows["downstream"]["module"], "Demo")
        self.assertEqual(rows["gap"]["module"], "Demo.Base")
        self.assertEqual(rows["gap"]["source"], "Demo/Base.lean")
        self.assertEqual(rows["gap"].get("type"), "True", rows["gap"])
        self.assertEqual(rows["gap"].get("line"), 3, rows["gap"])

        def native(helper, source, result, count):
            self.assertEqual(count, 2)
            check(*compile_inspector(check, helper), str(source), str(result))

        watch = {"theorems": ["usesFact"], "definitions": ["placeholder"]}
        interpreted = run_audit(self.work, check, watch=watch)
        compiled = run_audit(self.work, check, watch=watch, inspector=native)
        self.assertTrue(interpreted["declarations_complete"])
        self.assertEqual(compiled, interpreted)
        batched = run_audit(self.work, check, watch=watch, batch_size=1)
        self.assertEqual(batched.pop("batches"), dict(completed=2, total=2, modules_completed=2,
                                                     modules_total=2, retries=0))
        self.assertEqual(batched, interpreted)
        original = report

        base.write_text("theorem localFact : True := True.intro\n"
                        "theorem gap : True := True.intro\n")
        check("lake", "build")
        report = run_audit(self.work, check)
        self.assertTrue(report["ok"], report)
        self.check_mcp_browser(original, report)
        self.assertEqual(report["unfinished_count"], 0)
        self.assertEqual(report["axioms"], [])
        prefix = subprocess.check_output(["lake", "env", "lean", "--print-prefix"],
                                         cwd=self.work, text=True, timeout=60).strip()
        available = (Path(prefix) / "bin" / "leanchecker").is_file()
        self.assertEqual(report["leanchecker"], "passed" if available else "unavailable")

    @unittest.skipUnless(os.getenv("TEST_LEAN") == "1" and
                         os.getenv("TEST_AUDIT_TOOLCHAIN", "").endswith(":v4.37.1"), "Lean 4.37.1")
    def test_compact_private_imports(self):
        def check(*cmd, replay_modules=()):
            subprocess.run(cmd, cwd=self.work, check=True, timeout=120)

        (self.work / "lean-toolchain").write_text(os.environ["TEST_AUDIT_TOOLCHAIN"] + "\n")
        (self.work / "lakefile.toml").write_text(
            'name = "Demo"\ndefaultTargets = ["Demo"]\n[[lean_lib]]\nname = "Demo"\n')
        (self.work / "Demo").mkdir()
        (self.work / "Demo/Base.lean").write_text(
            "module\npublic axiom custom : True\npublic theorem fact : True := custom\n"
            "private theorem hidden : True := by sorry\n")
        (self.work / "Demo.lean").write_text(
            "module\npublic import Demo.Base\npublic theorem usesFact : True := fact\n")
        check("lake", "build")
        watch = {"theorems": ["usesFact"]}
        full = run_audit(self.work, check, watch=watch)
        self.assertTrue(full["declarations_complete"], full)
        self.assertEqual(full["unfinished_count"], 1)
        compact = run_audit(self.work, check, watch=watch, compact=True, batch_size=1)
        self.assertTrue(compact["declarations_complete"], compact)
        self.assertEqual(compact.pop("batches")["completed"], 2)
        self.assertEqual(compact, full)
