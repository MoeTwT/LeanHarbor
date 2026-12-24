"""Inspect a trusted project's compiled Lean declarations and optionally replay them.

Only the project modules in Lake's build directory are imported as roots. Lean's
own collectAxioms follows dependencies into imported libraries. This report is a
diagnostic, not evidence that the project imported every intended source file.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile


# Run with the project's toolchain. Keeping names in an input file avoids
# interpolating repository-controlled strings into generated Lean syntax.
_INSPECTOR = r"""
import Lean

open Lean

def inspectModules (mods : Array Name) : CoreM Json := do
  let env ← getEnv
  let mut thms : NameSet := {}
  let mut declared := #[]
  let mut holes := #[]
  for mod in mods do
    let some idx := env.getModuleIdx? mod
      | throwError "missing module {mod}"
    for c in env.header.moduleData[idx.toNat]!.constants do
      if c matches .thmInfo _ then
        thms := thms.insert c.name
      else if c matches .axiomInfo _ then
        declared := declared.push c.name.toString
      else if c.getUsedConstantsAsSet.contains `sorryAx then
        holes := holes.push c.name.toString
  let mut rows := #[]
  for mod in mods do
    let some idx := env.getModuleIdx? mod
      | throwError "missing module {mod}"
    for c in env.header.moduleData[idx.toNat]!.constants do
      if c matches .thmInfo _ then
        let ax ← collectAxioms c.name
        let deps := c.getUsedConstantsAsSet.toList.filter (fun d => thms.contains d)
        rows := rows.push (Json.mkObj [
          ("name", toJson c.name.toString), ("module", toJson mod.toString),
          ("dependencies", toJson (deps.map Name.toString)),
          ("axioms", toJson (ax.map Name.toString)),
          ("unfinished", toJson (ax.contains `sorryAx))])
  return Json.mkObj [
    ("theorems", toJson rows),
    ("declared_axioms", toJson declared),
    ("unfinished_definitions", toJson holes)]

def main (args : List String) : IO Unit := do
  let [input, output] := args | throw (IO.userError "expected input and output files")
  let root ← findSysroot
  initSearchPath root
  let mods := ((← IO.FS.lines input).map String.toName)
  let env ← importModules (mods.map fun mod => { module := mod }) {}
  let (report, _) ← (inspectModules mods).toIO
    { fileName := input, fileMap := default } { env }
  let available ← (root / "bin" / "leanchecker").pathExists
  IO.FS.writeFile output (Json.mkObj [
    ("declarations", report), ("checker_available", toJson available)]).compress
"""


def _modules(work):
    """Ignore dependencies and orphaned objects from previously deleted files."""
    lib = work / ".lake/build/lib/lean"
    if not lib.is_dir():
        lib = lib.parent
    objects = {p.relative_to(lib).with_suffix("").parts for p in lib.rglob("*.olean")}
    modules = set()
    for parent, dirs, files in os.walk(work):
        dirs[:] = [d for d in dirs if d not in {".lake", ".git"}]
        for name in files:
            if not name.endswith(".lean"):
                continue
            parts = (Path(parent) / name).relative_to(work).with_suffix("").parts
            for i in range(len(parts)):
                if parts[i:] in objects:
                    modules.add(".".join(parts[i:]))
                    break
    return sorted(modules)


def _roots(modules):
    """leanchecker recursively checks all modules under each given prefix."""
    names = set(modules)
    for name in modules:
        if not any(name[:i] in names for i, c in enumerate(name) if c == "."):
            yield name


def run_audit(work: Path, check, mode: str = "auto") -> dict:
    """Call check(*argv) in work, using the same timeout and logs as the build."""
    if mode not in ("yes", "no", "auto"):
        raise ValueError("Expected leanchecker mode auto, yes or no")
    modules = _modules(work)
    report = dict(modules=modules, theorem_count=0, unfinished_count=0, axioms=[],
                  declared_axioms=[], unfinished_definitions=[], theorems=[],
                  leanchecker="disabled" if mode == "no" else "unavailable",
                  ok=False, errors=[])
    if not modules:
        report["errors"].append("No compiled project modules with matching Lean sources found")
        return report
    try:
        with tempfile.TemporaryDirectory(prefix="leanharbor-") as tmp:
            helper = Path(tmp) / "Inspect.lean"
            source, result = Path(tmp) / "modules", Path(tmp) / "report.json"
            helper.write_text(_INSPECTOR)
            source.write_text("\n".join(modules) + "\n")
            check("lake", "env", "lean", "--run", str(helper), str(source), str(result))
            data = json.loads(result.read_text())
        report.update(data["declarations"])
        rows = report["theorems"]
        report["theorem_count"] = len(rows)
        report["unfinished_count"] = sum(t["unfinished"] for t in rows)
        report["axioms"] = sorted({a for t in rows for a in t["axioms"]})
        if mode != "no":
            if data["checker_available"]:
                report["leanchecker"] = "failed"
                check("lake", "env", "leanchecker", *_roots(modules))
                report["leanchecker"] = "passed"
            elif mode == "yes":
                report["errors"].append("leanchecker required but unavailable in this toolchain")
    except (subprocess.SubprocessError, OSError, ValueError, RuntimeError) as exc:
        if report["leanchecker"] == "failed" and isinstance(exc, subprocess.CalledProcessError):
            report["leanchecker_exit_code"] = exc.returncode
            if exc.returncode in (139, -11):
                report["errors"].append(
                    f"leanchecker exited with {exc.returncode} (possible segmentation fault). Replay incomplete. Automatic retry disabled.")
        report["errors"].append(str(exc))
    report["ok"] = not (report["errors"] or report["unfinished_count"]
                        or report["unfinished_definitions"])
    return report
