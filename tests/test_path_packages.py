"""Repository-local Lake packages must contribute their own modules."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from audit import _module_sources, run_audit
from proof_policy import evaluate


class LocalPackages(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.dep = self.work / "vendor/Vend"
        self.dep.mkdir(parents=True)

    def test_package_boundaries(self):
        paths = ["vendor/Vend", "../external", ".lake/packages/Other", "alias"]
        (self.work / "alias").symlink_to(self.dep)
        (self.work / "lake-manifest.json").write_text(json.dumps({
            "packages": [{"type": "path", "dir": p} for p in paths]}))
        for root, name in [(self.work, "Main"), (self.dep, "Vend"), (self.work / "junk", "Other")]:
            lib = root / ".lake/build/lib/lean"
            lib.mkdir(parents=True)
            (lib / (name + ".olean")).touch()
            (root / (name + ".lean")).touch()
        (self.work / "Vend.lean").touch()
        (self.dep / "Main.lean").touch()
        (self.dep / "lakefile.lean").touch()
        sources = _module_sources(self.work)
        self.assertEqual(sources, {"Main": "Main.lean", "Vend": "vendor/Vend/Vend.lean"})
        policy = evaluate(self.work, {"modules": list(sources), "theorems": []}, {"coverage_policy": "all"})
        self.assertEqual(policy["coverage"]["missing"], ["Vend.lean", "junk/Other.lean", "vendor/Vend/Main.lean"])

    def test_duplicate_compiled_module_cannot_pass_replay(self):
        (self.work / "lake-manifest.json").write_text(json.dumps({
            "packages": [{"type": "path", "dir": "vendor/Vend"}]}))
        for root in (self.work, self.dep):
            (root / "Demo.lean").touch()
            lib = root / ".lake/build/lib/lean"
            lib.mkdir(parents=True)
            (lib / "Demo.olean").touch()
        report = run_audit(self.work, self.fail, "yes")
        self.assertFalse(report["ok"])
        self.assertIn("Conflicting compiled Lean module", report["errors"][0])

    @unittest.skipUnless(os.getenv("TEST_LEAN") == "1", "requires Lean and leanchecker")
    def test_real_local_package(self):
        (self.work / "lakefile.toml").write_text(
            'name = "Demo"\ndefaultTargets = ["Main"]\n[[require]]\nname = "Vend"\n'
            'path = "vendor/Vend"\n[[lean_lib]]\nname = "Main"\n')
        (self.dep / "lakefile.toml").write_text('name = "Vend"\n[[lean_lib]]\nname = "Vend"\n')
        (self.dep / "Vend.lean").write_text("theorem vendored : True := True.intro\n")
        (self.work / "Main.lean").write_text("import Vend\ntheorem top : True := vendored\n")
        replay = []

        def check(*cmd, replay_modules=()):
            result = subprocess.run(cmd, cwd=self.work, check=False, capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            if replay_modules:
                replay.extend((result.stdout + result.stderr).splitlines())

        check("lake", "build")
        report = run_audit(self.work, check, "yes")
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["modules"], ["Main", "Vend"])
        self.assertEqual(report["theorem_count"], 2)
        self.assertIn("replaying Vend", replay)
        self.assertIn("replaying Main", replay)
        policy = evaluate(self.work, report, {"coverage_policy": "all"})
        self.assertFalse(policy["violations"])
        self.assertEqual(policy["coverage"]["audited_count"], 2)
