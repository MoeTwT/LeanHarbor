"""Run the integration case with TEST_LEAN=1 and the repository's test toolchain."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from audit import run_audit


class TestAudit(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))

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

        base.write_text("theorem localFact : True := True.intro\n"
                        "theorem gap : True := True.intro\n")
        check("lake", "build")
        report = run_audit(self.work, check)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["unfinished_count"], 0)
        self.assertEqual(report["axioms"], [])
        prefix = subprocess.check_output(["lake", "env", "lean", "--print-prefix"],
                                         cwd=self.work, text=True, timeout=60).strip()
        available = (Path(prefix) / "bin" / "leanchecker").is_file()
        self.assertEqual(report["leanchecker"], "passed" if available else "unavailable")
