"""Axiom reachability and source coverage, including real Lean inspector data."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from proof_policy import DEFAULTS, evaluate, normalize


class ProofPolicyTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.report = dict(theorems=[], modules=[], declared_axioms=[])

    def touch(self, path):
        file = self.work / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch()
        return file

    def compiled(self, path, *, old=False):
        base = ".lake/build/lib/" if old else ".lake/build/lib/lean/"
        return self.touch(base + path + ".olean")

    def check(self, **settings):
        return evaluate(self.work, self.report, settings)

    def test_normalization(self):
        self.assertEqual(normalize({"repo": "Example/Project"}), DEFAULTS)
        names = " Demo.main\r\nA.lemma₁\n\nDemo.main\n«some theorem»"
        self.assertEqual(normalize(dict(main_theorems=names))["main_theorems"],
                         "Demo.main\nA.lemma₁\n«some theorem»")
        for invalid in (dict(axiom_policy="yes"), dict(coverage_policy="custom"),
                        dict(coverage_policy="required"), dict(axiom_policy="main"),
                        dict(allowed_axioms="propext\nsorryAx"), dict(allowed_axioms="*"),
                        dict(allowed_axioms="a" * 8193), dict(main_theorems=17),
                        dict(protected_definitions="\n".join(f"n{i}" for i in range(33))),
                        dict(required_modules="Demo..A"), dict(exclude_paths="./foo"),
                        dict(exclude_paths="/tmp/file"), dict(exclude_paths="x/../file"),
                        dict(exclude_paths="Foo\\bar"), dict(exclude_paths="C:/tmp"),
                        dict(exclude_paths="Foo\x00")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalize(invalid)

    def test_axiom_scopes_and_implicit_trust(self):
        self.report.update(declared_axioms=["privateAxiom", "unused"], theorems=[
            dict(name="Goal", axioms=["propext", "Classical.choice", "Quot.sound"]),
            dict(name="Gap", axioms=["privateAxiom", "sorryAx"])])
        self.assertFalse(self.check()["violations"])
        main = self.check(main_theorems="Goal", axiom_policy="main")
        self.assertFalse(main["violations"])
        self.assertEqual(main["axioms"]["declared"], ["privateAxiom", "unused"])
        self.assertNotIn("privateAxiom", main["axioms"]["used"])
        self.assertEqual(self.check(main_theorems="Goal", axiom_policy="main",
                                    allowed_axioms="")["axioms"]["blocked"], main["axioms"]["used"])
        missing = self.check(axiom_policy="main", main_theorems="Goal\nDeleted")
        self.assertTrue(missing["violations"])
        self.assertEqual(missing["axioms"]["missing_theorems"], ["Deleted"])
        all_rows = self.check(axiom_policy="all", allowed_axioms=DEFAULTS["allowed_axioms"] + "\nprivateAxiom")
        self.assertEqual(all_rows["axioms"]["blocked"], ["sorryAx"])
        self.assertEqual(all_rows["axioms"]["affected_count"], 1)
        self.assertTrue(all_rows["violations"])

    def test_shortest_known_path_and_unobserved_edge(self):
        self.report["theorems"] = [
            dict(name="Goal", axioms=["A", "B"], dependencies=["Long", "Short", "External"]),
            dict(name="Short", axioms=["A"], direct_axioms=["A"]),
            dict(name="Long", axioms=["A"], dependencies=["Goal", "Short"])]
        result = self.check(main_theorems="Goal", axiom_policy="main")
        self.assertEqual(result["axioms"]["examples"], [
            dict(theorem="Goal", axiom="A", path=["Goal", "Short", "A"]),
            dict(theorem="Goal", axiom="B", path=[])])
        self.assertEqual(self.check(axiom_policy="all")["axioms"]["affected_count"], 3)

    def test_missed_unimported_or_excluded_sources(self):
        for path in ("lakefile.lean", ".git/Scratch.lean", ".lake/packages/Foo.lean", "src/Demo.lean",
                     "src/Demo/Unbuilt.lean", "src/Demo/NotAudited.lean", "tmp/Example.lean",
                     "tmp/other/Foo.lean", "elsewhere/tmp/Example.lean"):
            self.touch(path)
        for path in ("Demo", "Demo/NotAudited", "Orphan"):
            self.compiled(path)
        self.report["modules"] = ["Demo", "Orphan"]
        result = self.check(exclude_paths="tmp/**/*.lean")
        self.assertFalse(result["violations"])
        c = result["coverage"]
        self.assertEqual((c["source_count"], c["compiled_count"], c["audited_count"]), (4, 2, 1))
        self.assertEqual(c["excluded"], ["tmp/Example.lean", "tmp/other/Foo.lean"])
        self.assertEqual(c["missing"], ["elsewhere/tmp/Example.lean", "src/Demo/NotAudited.lean",
                                        "src/Demo/Unbuilt.lean"])
        self.assertTrue(self.check(coverage_policy="all")["violations"])
        self.assertFalse(self.check(coverage_policy="required", required_modules="Demo")["violations"])
        req = self.check(coverage_policy="required", required_modules="Demo\nOrphan",
                         exclude_paths="src/*.lean")
        self.assertTrue(req["violations"])
        self.assertEqual(req["coverage"]["missing_required"], ["Demo", "Orphan"])
        self.assertEqual(req["coverage"]["excluded"], ["src/Demo.lean"])
        self.assertTrue(self.check(coverage_policy="all", exclude_paths="**")["violations"])

    def test_ambiguous_suffix_and_legacy_layout(self):
        self.touch("src/A.lean")
        self.compiled("A", old=True)
        self.report["modules"] = ["A"]
        self.assertFalse(self.check(coverage_policy="all")["violations"])
        self.touch("test/A.lean")
        result = self.check(coverage_policy="all", required_modules="A")
        self.assertEqual(result["coverage"]["ambiguous"], ["src/A.lean", "test/A.lean"])
        self.assertEqual(result["coverage"]["audited_count"], 0)
        self.assertEqual(result["coverage"]["missing_required"], ["A"])
        self.assertTrue(result["violations"])

    @unittest.skipUnless(os.getenv("TEST_LEAN") == "1", "requires local Lean and Lake")
    def test_real_lean_transitive_axiom_and_omitted_module(self):
        from audit import run_audit

        def check(*cmd, **kwargs):
            subprocess.run(cmd, cwd=self.work, check=True, timeout=120)

        (self.work / "lean-toolchain").write_text(os.getenv("TEST_AUDIT_TOOLCHAIN", "leanprover/lean4:v4.19.0"))
        (self.work / "lakefile.toml").write_text(
            'name = "Demo"\ndefaultTargets = ["Demo"]\n[[lean_lib]]\nname = "Demo"\n')
        self.touch("Demo.lean").write_text("axiom premise : True\naxiom unused : True\n"
                                           "theorem lemmaA : True := premise\n"
                                           "theorem mainGoal : True := lemmaA\n")
        self.touch("NotImported.lean").write_text("theorem absent : True := True.intro\n")
        check("lake", "build")
        self.report = run_audit(self.work, check, "no")
        self.assertTrue(self.report["ok"], self.report.get("errors"))
        policy = self.check(axiom_policy="main", main_theorems="mainGoal", coverage_policy="all")
        self.assertEqual(policy["axioms"]["blocked"], ["premise"])
        self.assertEqual(policy["axioms"]["examples"][0]["path"], ["mainGoal", "lemmaA", "premise"])
        self.assertEqual(policy["coverage"]["missing"], ["NotImported.lean"])
        self.assertEqual(len(policy["violations"]), 2)
        self.assertFalse(self.check(axiom_policy="all", allowed_axioms="premise",
                                    coverage_policy="all", exclude_paths="NotImported.lean")["violations"])
