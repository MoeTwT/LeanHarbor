"""Watch only selected compiled declaration types and explicit definition bodies."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from audit import run_audit
from theorem_lock import compare, fingerprint_statements, read_fingerprints


WATCH = {"theorems": ["Demo.main"], "definitions": ["Demo.P"]}


class TheoremLock(unittest.TestCase):
    def setUp(self):
        self.raw = [
            dict(name="Demo.main", kind="theorem", type="∀ n, Demo.P n", type_key="forallP"),
            dict(name="Demo.P", kind="definition", type="Nat → Prop", type_key="predicate",
                 value="fun n => n = n", value_key="body"),
        ]
        self.rows = fingerprint_statements(self.raw)

    def test_optional_keys_are_bounded_to_matching_rows(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "audit.keys"
        rows = [dict(name="A"), dict(name="B"), dict(name="C")]
        path.write_text('["A","statement",""]\n["C","bad","bad"]\n')
        read_fingerprints(path, rows)
        self.assertEqual(len(rows[0]["type_fingerprint"]), 64)
        self.assertNotIn("proof_fingerprint", rows[0])
        self.assertEqual(rows[1:], [dict(name="B"), dict(name="C")])
        path.write_bytes(b'["A","type","truncated')
        read_fingerprints(path, rows)
        self.assertNotIn("proof_fingerprint", rows[0])

    def test_structural_not_display(self):
        rows = fingerprint_statements([self.raw[0] | {"type": "∀ m, Demo.P m"}, self.raw[1]])
        self.assertTrue(compare(WATCH, self.rows, rows)["ok"])
        self.assertNotIn("type_key", rows[0])
        self.assertNotIn("value_key", rows[1])
        changed = fingerprint_statements([self.raw[0] | {"type_key": "different"},
                                           self.raw[1] | {"value_key": "different"}])
        diff = compare(WATCH, self.rows, changed)
        self.assertFalse(diff["ok"])
        self.assertEqual([d["status"] for d in diff["changes"]], ["changed", "changed"])

    def test_missing_and_wrong_kind(self):
        for rows in [self.rows[1:], [self.rows[0] | {"kind": "definition"}, self.rows[1]]]:
            diff = compare(WATCH, self.rows, rows)
            self.assertFalse(diff["ok"])
            self.assertEqual(diff["changes"][0]["status"], "missing")
        self.assertFalse(compare(WATCH, [], self.rows)["ok"])
        self.assertFalse(compare(WATCH, self.rows, [])["ok"])
        self.assertTrue(compare({}, [], [])["ok"])

    def test_incomplete_or_ambiguous_snapshot(self):
        for patch in [{"type": ""}, {"type_key": None}, {"type_key": "x"*524289}, {"type": "ℕ"*6000}]:
            with self.assertRaises(ValueError):
                fingerprint_statements([self.raw[0] | patch])
        with self.assertRaises(ValueError):
            fingerprint_statements(self.raw * 2)
        with self.assertRaises(ValueError):
            compare(WATCH, self.rows * 2, self.rows)

    @unittest.skipUnless(os.getenv("TEST_LEAN") == "1", "requires local Lean and Lake")
    def test_compiled_statements(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        toolchain = os.getenv("TEST_AUDIT_TOOLCHAIN", "leanprover/lean4:v4.37.1")
        (root / "lean-toolchain").write_text(toolchain + "\n")
        (root / "lakefile.toml").write_text(
            'name = "Mini"\ndefaultTargets = ["Mini"]\n[[lean_lib]]\nname = "Mini"\n')
        watch = {"theorems": ["Demo.main", "Demo.refl"], "definitions": ["Demo.P"]}

        def check(*cmd):
            subprocess.run(cmd, check=True, cwd=root, capture_output=True, text=True, timeout=90)

        inventory = []

        def snapshot(main, pred="n = n", u="u", proof="True.intro"):
            (root / "Mini.lean").write_text(
                f"namespace Demo\ndef P (n : Nat) : Prop := {pred}\n"
                f"theorem refl.{{{u}}} {{A : Type {u}}} (a : A) : a = a := rfl\n"
                "axiom imported : True\ntheorem used : True := imported\n"
                f"theorem auxiliary : True := {proof}\n{main}\nend Demo\n")
            check("lake", "build")
            report = run_audit(root, check, "no", watch=watch)
            self.assertTrue(report["ok"], report["errors"])
            used = next(t for t in report["theorems"] if t["name"] == "Demo.used")
            self.assertEqual(used["direct_axioms"], ["Demo.imported"])
            inventory.append({r["name"]: r for r in report["theorems"]})
            for row in report["statements"]:
                if row["kind"] == "theorem":
                    self.assertEqual(inventory[-1][row["name"]]["type_fingerprint"], row["fingerprint"])
            return report["statements"]

        base = snapshot("theorem main (n : Nat) : P n := rfl")
        self.assertEqual(len(base), 3)
        self.assertTrue(compare(watch, base, base)["ok"])
        renamed = snapshot("theorem main (k : Nat) : P k := by rfl", u="v", proof="id True.intro")
        self.assertTrue(compare(watch, base, renamed)["ok"])
        self.assertEqual(inventory[0]["Demo.refl"]["proof_fingerprint"],
                         inventory[1]["Demo.refl"]["proof_fingerprint"])
        first, second = (r["Demo.auxiliary"] for r in inventory[:2])
        for key in ("type_fingerprint", "dependencies", "axioms"):
            self.assertEqual(first[key], second[key])
        self.assertNotEqual(first["proof_fingerprint"], second["proof_fingerprint"])
        weakened = snapshot("theorem main (n : Nat) (_h : n ≤ 100) : P n := rfl")
        diff = compare(watch, base, weakened)
        self.assertFalse(diff["ok"])
        self.assertEqual(diff["changes"][0]["status"], "changed")
        self.assertIn("100", diff["changes"][0]["after"]["type"])
        changed = snapshot("theorem main (n : Nat) : P n := True.intro", pred="True")
        diff = compare(watch, base, changed)
        self.assertEqual([item["status"] for item in diff["changes"]], ["unchanged", "unchanged", "changed"])
        replaced = snapshot("axiom main : ∀ n : Nat, P n")
        self.assertEqual(compare(watch, base, replaced)["changes"][0]["status"], "missing")
