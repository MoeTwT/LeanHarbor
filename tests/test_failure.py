"""Failures are classified from per-command evidence, never from a memory peak."""
import json
from pathlib import Path
import subprocess as sp
import tempfile
import unittest
from unittest.mock import patch

import failure
import harbor


class FailureEvidence(unittest.TestCase):
    def test_counter_selection_and_reset(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        proc, cgroup = root / "proc", root / "cgroup"
        (proc / "self").mkdir(parents=True)
        group = proc / "self/cgroup"
        group.write_text("0::/verify\n")
        (cgroup / "verify").mkdir(parents=True)
        (cgroup / "verify/memory.current").touch()
        (cgroup / "memory.events.local").write_text("oom_kill 12\n")
        (cgroup / "verify/memory.events").write_text("oom_kill 24\n")
        self.assertIsNone(failure.oom_counter(proc, cgroup))
        events = cgroup / "verify/memory.events.local"
        events.write_text("max 800\noom 12\noom_kill 3\n")
        before = failure.oom_counter(proc, cgroup)
        events.write_text("max 1000\noom 22\noom_kill 4\n")
        after = failure.oom_counter(proc, cgroup)
        self.assertEqual(failure.oom_delta(before, after), 1)
        self.assertIsNone(failure.oom_delta(after, before))
        self.assertIsNone(failure.oom_delta(None, after))
        events.write_text("oom_kill bogus\n")
        self.assertIsNone(failure.oom_counter(proc, cgroup))
        group.write_text("3:memory:/verify\n0::/verify\n")
        directory = cgroup / "memory/verify"
        directory.mkdir(parents=True)
        (directory / "memory.usage_in_bytes").touch()
        (directory / "memory.oom_control").write_text("oom_kill_disable 0\nunder_oom 1\noom_kill 6\n")
        v1 = failure.oom_counter(proc, cgroup)
        self.assertEqual(v1[2], 6)
        self.assertIsNone(failure.oom_delta(before, v1))

    def test_signal_evidence(self):
        for code, delta, kind, sig in (
                (139, 1, "segfault", "SIGSEGV"), (-11, None, "segfault", "SIGSEGV"),
                (137, None, "killed", "SIGKILL"), (-9, 0, "killed", "SIGKILL"),
                (137, 1, "oom", "SIGKILL"), (-9, 1, "oom", "SIGKILL"),
                (-6, None, "crash", "SIGABRT"), (1, 2, "replay_incomplete", None)):
            with self.subTest(code=code, delta=delta):
                result = failure.classify("replay", sp.CalledProcessError(code, ["lake"]), delta=delta)
                self.assertEqual((result["kind"], result["signal"]), (kind, sig))
                self.assertEqual(result["signal_inferred"], bool(sig and code > 0))
        self.assertEqual(failure.classify("checkout", RuntimeError())["kind"], "setup")
        self.assertEqual(failure.classify("checks:1/1", RuntimeError())["kind"], "custom")

    def test_checker_text_is_not_always_a_rejection(self):
        prefix = "leanchecker found a problem in Demo\n"
        for text in ("object file not found", "deterministic timeout", "interrupted",
                     "deep recursion detected", "excessive memory consumption detected"):
            self.assertIsNone(failure.REJECTION.search(
                prefix + "uncaught exception: while replaying declaration 'Demo.a':\n(kernel) " + text))
        self.assertIsNone(failure.REJECTION.search(prefix + "(kernel) declaration type mismatch"))


class FailureIntegration(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.w = harbor.Harbor(dict(REPO="Example/Local", REPLAY_TIMEOUT_SECONDS=60, JOURNAL_ROOT=str(root)), root, root / "data")
        lib = self.w.work / ".lake/build/lib/lean"
        lib.mkdir(parents=True)
        (lib / "Demo.olean").touch()
        (self.w.work / "Demo.lean").touch()
        self.sha = "a" * 40
        harbor.record(self.w.source, "SYNC", self.sha)
        self.enterContext(patch.object(self.w, "checkout"))

    def exercise(self, command, *, code=1, chunks=(), unfinished=False):
        w = self.w
        w.journal.publish(w.ident, self.sha, "", [(self.sha, "demo")], [])

        def fake(*cmd, **kw):
            if command and cmd[:len(command)] == command:
                for text in chunks:
                    kw["output"](text)
                if code is None:
                    raise sp.TimeoutExpired(cmd, kw["timeout"])
                raise sp.CalledProcessError(code, cmd)
            if cmd[:3] == ("lake", "env", "lean"):
                Path(cmd[-1]).write_text(json.dumps(dict(
                    checker_available=True,
                    declarations=dict(theorems=[dict(name="Demo.test", unfinished=unfinished, axioms=[])]))))

        with patch("harbor.run", side_effect=fake):
            self.assertTrue(w.verify_once())
        report = w.journal.detail(w.run_id)
        self.assertEqual(harbor.read(w.result)["failure"], report["failure"])
        return report["failure"]

    def test_failed_mapping_with_incomplete_counts(self):
        chunks = ("uncaught exception: failed to allocate 39032952 bytes for file 'Demo.olean.private' ",
                  "after mapping it failed: Cannot allocate memory\n")
        result = self.exercise(("lake", "env", "lean"), chunks=chunks)
        self.assertEqual(result["kind"], "memory_mapping")
        self.assertEqual(result["requested_bytes"], 39032952)
        row = self.w.journal.detail(self.w.run_id)
        self.assertFalse(row["audit"]["declarations_complete"])
        self.assertIn("vm.max_map_count", row["summary"])
        self.assertNotIn("0 unfinished", row["log"])
        for code, peak, kind in [(1, 65530, "mapping_limit"), (1, 65529, "memory_mapping"), (139, 65530, "segfault")]:
            outcome = failure.classify("audit", sp.CalledProcessError(code, ["lean"]), output="".join(chunks),
                                       resources=dict(peak_map_count=peak, max_map_count=65530))
            self.assertEqual(outcome["kind"], kind)

    def test_mapping_import_split_retains_whole_replay(self):
        w = self.w
        w.journal.publish(w.ident, self.sha, "", [(self.sha, "demo")], [])
        roots = []
        replay = []
        def fake(*cmd, **kw):
            if cmd[:3] == ("lake", "env", "leanchecker"):
                replay.append(cmd[4:])
            if cmd[:4] != ("lake", "env", "lean", "--run"):
                return
            modules = Path(cmd[-2]).read_text().splitlines()
            roots.append(modules)
            kw["transfer"].feed(f"[Audit] Loading {len(modules)} Lean modules\n")
            if len(modules) > 1:
                kw["output"]("uncaught exception: failed to allocate 74465896 bytes for file 'A.olean.private' "
                             "after mapping it failed: Cannot allocate memory\n")
                raise sp.CalledProcessError(1, cmd)
            self.assertEqual(harbor.read(w.result)["audit_progress"]["batches"]["retries"], 1)
            decl = dict(expected=[], theorems=[], statements=[], declared_axioms=[], unfinished_definitions=[])
            Path(cmd[-1]).write_text(json.dumps(dict(scanned=modules, checker_available=True, declarations=decl)))
            Path(cmd[-1] + ".names").write_text(json.dumps([modules[0], []]) + "\n" + json.dumps(modules))

        with patch("harbor.run", side_effect=fake), patch("audit._module_sources", return_value={"A": None, "B": None}):
            self.assertTrue(w.verify_once())
        row = w.journal.detail(w.run_id)
        self.assertEqual(row["state"], "PASS", row["log"])
        self.assertIsNone(row["failure"])
        self.assertEqual(roots, [["A", "B"], ["A"], ["B"]])
        self.assertEqual(replay, [("A", "B")])
        self.assertEqual(row["audit"]["batches"]["modules_completed"], 2)

    def test_native_failure_never_switches_to_interpreter(self):
        modules = {f"Project.M{i}": None for i in range(512)}
        plan = dict(build_threads=1, replay_threads=1, max_map_count=65530,
                    available_memory_bytes=2**31, reasons=["low_memory"])
        commands = []

        def fake(*cmd, **kw):
            commands.append(cmd)
            if cmd[:2] == ("lake", "env") and cmd[2].endswith("/lh-inspect"):
                self.assertEqual(set(Path(cmd[-2]).read_text().splitlines()), set(modules))
                raise sp.CalledProcessError(139, cmd)

        self.w.journal.publish(self.w.ident, self.sha, "", [(self.sha, "demo")], [])
        with patch("harbor.run", side_effect=fake), patch("harbor.resources.plan", return_value=plan), \
                patch("audit._module_sources", return_value=modules):
            self.assertTrue(self.w.verify_once())
        row = self.w.journal.detail(self.w.run_id)
        self.assertEqual(row["execution"]["resource_plan"]["inspector"], "native")
        self.assertEqual(row["state"], "FAIL")
        self.assertEqual(row["failure"]["kind"], "segfault")
        self.assertFalse(row["audit"]["declarations_complete"])
        self.assertFalse(any("--run" in cmd or "leanchecker" in cmd for cmd in commands))

    def test_replay_allocation_keeps_exit_status(self):
        result = self.exercise(("lake", "env", "leanchecker"), chunks=["uncaught exception: failed to allocate 23 bytes"])
        self.assertEqual(result["kind"], "memory_allocation")
        report = self.w.journal.detail(self.w.run_id)["audit"]
        self.assertEqual(report["leanchecker_exit_code"], 1)
        self.assertEqual(report["replay"]["exit_code"], 1)

    def test_audit_and_replay_wrappers(self):
        inspector = ("lake", "env", "lean")
        replay = ("lake", "env", "leanchecker")
        self.assertEqual(self.exercise(inspector, code=139)["kind"], "segfault")
        self.assertEqual(self.exercise(inspector, code=None)["deadline"], "total")
        self.assertEqual(self.exercise(replay, code=None)["deadline"], "replay")
        self.assertEqual(self.exercise(replay, code=-11)["exit_code"], -11)
        self.assertEqual(self.exercise(replay, chunks=["leanchecker found a problem in Demo\n"])["kind"],
                         "replay_incomplete")
        self.assertEqual(self.exercise(replay, chunks=["uncaught exception: while replaying ",
                         "declaration 'Demo.test':\r\n(kernel) declaration type mismatch"])["kind"],
                         "replay_rejected")
        self.assertEqual(self.exercise(None, unfinished=True)["kind"], "unfinished")
        self.assertIsNone(self.exercise(None))

    def test_build_and_strict_failures(self):
        with patch("failure.oom_counter", side_effect=[(1, 1, n) for n in (1, 2, 3, 4)]):
            self.assertEqual(self.exercise(("lake", "build"), code=137)["kind"], "oom")
        self.assertEqual(self.exercise(("lake", "build"), chunks=[
            "error: Demo.lean:7:2: unsolved goals\nn : Nat\n⊢ False\n"])["kind"], "lean_error")
        self.assertEqual(self.exercise(("lake", "--wfail"))["kind"], "strict")
        self.assertEqual(self.exercise(("lake", "build"), code=None)["kind"], "timeout")
        self.assertEqual(self.exercise(("lake", "build"), chunks=["unknown error\n"])["kind"], "other")
