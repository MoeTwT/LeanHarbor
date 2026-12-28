import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from lean_diagnostics import MAX_CONTEXT, MAX_ITEMS, MAX_MESSAGE, diagnostics, github_source_url


class TestDiagnostics(unittest.TestCase):
    def test_lake_multiple_goals_and_commands(self):
        result = diagnostics(
            "\x1b[31merror:\x1b[0m ./Mini.lean:1:53: unsolved goals\r\n"
            "case left\nn : Nat\nh : n = 0\n⊢ n = 0\n\ncase right\nn : Nat\nh : n = 0\n⊢ True\n"
            "error: Mini.lean:3:26: Type mismatch\n  True.intro\nhas type\n  True\n"
            "but is expected to have type\n  1 = 2\n"
            "warning: Mini.lean:4:8: declaration uses `sorry`\n"
            "info: Mini.lean:5:0: Nat : Type\n"
            "Some required targets logged failures:\n- Mini\nerror: build failed\n"
            "$ lake build\nFAIL  Unfinished proof")
        self.assertEqual([d["level"] for d in result], ["error", "error", "warning", "info"])
        first, mismatch, _, info = result
        self.assertEqual((first["file"], first["line"], first["column"]), ("Mini.lean", 1, 53))
        self.assertEqual(first["message"], "unsolved goals")
        self.assertEqual(first["goals"], ["n = 0", "True"])
        self.assertIn("h : n = 0\n⊢ n = 0\n\ncase right", first["context"])
        self.assertTrue(mismatch["context"].endswith("but is expected to have type\n  1 = 2"))
        self.assertEqual(info["context"], "")
        self.assertFalse(first["truncated"])

    def test_plain_lean_and_wrapped_goals(self):
        items = diagnostics(
            "Dir with spaces/例.lean:1:0: warning: unused\n"
            "Test.lean:2:7: error: unsolved goals\n" +
            "".join(f"h{i} : True\n" for i in range(16)) +
            "⊢ 1 = 1 ∧\n  2 = 2\n\n$ lean --version\nLean 4.37.1\n"
            "Demo.lean:27:0: error(lean.unknownIdentifier): Unknown identifier\n"
            "[Audit] Loading modules\n"
            "NoLevel.lean:42:11: another error\n✖ [3/5] Building Foo\n"
            "trace: .> command\n")
        self.assertEqual(len(items), 4)
        self.assertEqual(items[0]["level"], "warning")
        self.assertEqual(items[0]["file"], "Dir with spaces/例.lean")
        self.assertIn("h15 : True", items[1]["context"])
        self.assertEqual(items[1]["goals"], ["1 = 1 ∧\n  2 = 2"])
        self.assertEqual(items[2]["message"], "Unknown identifier")
        self.assertEqual(items[3]["context"], "")

    def test_resource_limits_and_error_priority(self):
        warnings = "warning: A.lean:1:1: lint\n" * (MAX_ITEMS + 10)
        out = diagnostics(warnings + "error: B.lean:1:1: boom\n" + "x" * (MAX_CONTEXT + 10) +
                          "\nerror: B.lean:2:1: " + "y" * (2 * MAX_MESSAGE) + "\n⊢ True")
        self.assertEqual(len(out), MAX_ITEMS)
        self.assertEqual(out[-2]["message"], "boom")
        self.assertEqual(len(out[-2]["context"]), MAX_CONTEXT)
        self.assertTrue(out[-2]["truncated"])
        self.assertTrue(out[-1]["truncated"])
        self.assertEqual(out[-1]["goals"], ["True"])
        self.assertEqual(len(out[-1]["message"]), MAX_MESSAGE)
        self.assertEqual(diagnostics("Foo.lean:" + "7"*5000 + ":0: oversized"), [])

    def test_runtime_exception_after_warning_flood(self):
        message = "uncaught exception: failed to allocate 39032952 bytes after mapping it failed"
        for prefix in ("", "error: "):
            items = diagnostics("warning: OAI/A.lean:1:1: lint\n" * 1229 + prefix + message +
                                "\nAudit: 0 theorems, 0 unfinished, leanchecker=not_run\n")
            self.assertEqual(len(items), MAX_ITEMS)
            error = items[-1]
            self.assertEqual((error["level"], error["message"], error["context"]), ("error", message, ""))
            self.assertEqual((error["file"], error["line"], error["column"]), ("", 0, 0))

    def test_source_url(self):
        sha = "d" * 40
        self.assertEqual(github_source_url("Org/Test", sha, "./A B/例#?.lean", 7),
                         f"https://github.com/Org/Test/blob/{sha}/A%20B/%E4%BE%8B%23%3F.lean#L7")
        for path in ("../Outside.lean", "./../Outside.lean", "Dir/../Foo.lean", "/tmp/Foo.lean",
                     ".lake/packages/Mathlib/Data.lean", ".git/Foo.lean", "a//b.lean",
                     "C:\\Repo\\Test.lean", "https://other/Foo.lean", "Bad\nFile.lean", None, "README"):
            with self.subTest(path=path):
                self.assertIsNone(github_source_url("Org/Test", sha, path, 1))
        for repo, commit, line in (("Org/..", sha, 2), ("Org/repo/issues", sha, 1),
                                  ("Org/Test", "main", 1), ("Org/Test", sha, True),
                                  ("Org/Test", sha, 0), ("Org/Test", sha, "7")):
            self.assertIsNone(github_source_url(repo, commit, "Dir/X.lean", line))

    @unittest.skipUnless(os.getenv("TEST_LEAN") == "1", "requires local Lean and Lake")
    def test_real_lake_and_lean(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "lean-toolchain").write_text(os.getenv("TEST_AUDIT_TOOLCHAIN", "leanprover/lean4:v4.19.0"))
            (root / "lakefile.toml").write_text(
                'name = "Mini"\ndefaultTargets = ["Mini"]\n[[lean_lib]]\nname = "Mini"\n')
            (root / "Mini.lean").write_text(
                "theorem demo (n : Nat) (h : n = 0) : n = 0 ∧ True := by\n  constructor\n")
            for command in (["lean", "Mini.lean"], ["lake", "build"]):
                with self.subTest(command=command):
                    result = subprocess.run(command, cwd=tmp, stdout=subprocess.PIPE,
                                            stderr=subprocess.STDOUT, timeout=60, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    errors = [d for d in diagnostics(result.stdout) if d["level"] == "error"]
                    self.assertEqual(len(errors), 1, result.stdout)
                    self.assertEqual(errors[0]["goals"], ["n = 0", "True"])
                    self.assertIn("h : n = 0", errors[0]["context"])
                    self.assertNotIn("required targets", errors[0]["context"])
