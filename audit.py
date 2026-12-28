"""Inspect a trusted project's compiled Lean declarations and optionally replay them.

Compiled project and in-repository path package modules are imported as roots. Lean's
own collectAxioms follows dependencies into imported libraries. This report is a
diagnostic, not evidence that the project imported every intended source file.
"""
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time

from lake_sources import source_modules
from replay_stats import ReplayStats
from theorem_lock import fingerprint_statements, read_fingerprints


# Run with the project's toolchain. Keeping names in an input file avoids
# interpolating repository-controlled strings into generated Lean syntax.
_INSPECTOR = r"""
import Lean

open Lean

def auditLog (msg : String) : IO Unit := do
  IO.println s!"[Audit] {msg}"
  (← IO.getStdout).flush

def theoremProgress (done total unfinished start : Nat) : IO Unit := do
  let elapsed := ((← IO.monoMsNow) - start) / 1000
  let pct := if total == 0 then 0 else done * 10000 / total
  let fraction := if pct % 100 < 10 then "0" ++ toString (pct % 100) else toString (pct % 100)
  auditLog s!"Theorems {done}/{total} ({pct / 100}.{fraction}%) | unfinished {unfinished} | elapsed {elapsed}s"

-- A prefix encoding for closed kernel expressions. Ignore binder labels and
-- metadata, preserve bound-variable indices and universe parameter positions.
-- Pretty-printed notation is for reviewers only and never used for equality.
abbrev KeyM := StateT String CoreM

def emitKey (s : String) : KeyM Unit := do
  modify (· ++ s)
  if (← get).utf8ByteSize > 524288 then
    throwError "protected declaration exceeds the structural size limit"

def keyName : Name → KeyM Unit
  | .anonymous => emitKey "_"
  | .str n s => do emitKey "s"; keyName n; emitKey s!"{s.utf8ByteSize}:{s}"
  | .num n i => do emitKey "n"; keyName n; emitKey s!"{i};"

def keyLevel (params : List Name) : Level → KeyM Unit
  | .zero => emitKey "z"
  | .succ u => do emitKey "s"; keyLevel params u
  | .max u v => do emitKey "m"; keyLevel params u; keyLevel params v
  | .imax u v => do emitKey "i"; keyLevel params u; keyLevel params v
  | .param n => do
    let i := params.idxOf n
    if i == params.length then throwError "unknown universe parameter"
    emitKey s!"p{i};"
  | .mvar _ => throwError "open universe in protected declaration"

def keyExpr (params : List Name) : Expr → KeyM Unit
  | .bvar i => emitKey s!"b{i};"
  | .sort u => do emitKey "s"; keyLevel params u
  | .const n us => do
    emitKey s!"c{us.length};"; keyName n
    for u in us do keyLevel params u
  | .app f a => do emitKey "a"; keyExpr params f; keyExpr params a
  | .lam _ t b bi => do emitKey s!"l{reprStr bi};"; keyExpr params t; keyExpr params b
  | .forallE _ t b bi => do emitKey s!"f{reprStr bi};"; keyExpr params t; keyExpr params b
  | .letE _ t v b _ => do emitKey "e"; keyExpr params t; keyExpr params v; keyExpr params b
  | .lit (.natVal n) => emitKey s!"n{n};"
  | .lit (.strVal s) => emitKey s!"t{s.utf8ByteSize}:{s}"
  | .mdata _ e => keyExpr params e
  | .proj n i e => do emitKey s!"p{i};"; keyName n; keyExpr params e
  | .mvar _ | .fvar _ => throwError "open expression in protected declaration"

def describeExpr (e : Expr) : CoreM String := do
  let fmt ← Lean.Meta.MetaM.run' (Meta.ppExpr e)
  let text := fmt.pretty
  if text.utf8ByteSize > 16384 then
    throwError "protected declaration exceeds the display size limit"
  return text

def statement (c : ConstantInfo) (kind : String) (value : Option Expr) : CoreM Json := do
  let params := c.levelParams
  let (_, typeKey) ← (keyExpr params c.type).run s!"u{params.length};"
  let mut fields := [("name", toJson c.name.toString), ("kind", toJson kind),
                     ("type", toJson (← describeExpr c.type)), ("type_key", toJson typeKey)]
  if let some v := value then
    let (_, valueKey) ← (keyExpr params v).run ""
    fields := ("value", toJson (← describeExpr v)) :: ("value_key", toJson valueKey) :: fields
  return Json.mkObj fields

-- Display metadata must never change the proof verdict.
def theoremInfo (c : ConstantInfo) : CoreM (List (String × Json)) := do
  let mut fields := []
  try
    if let some ranges ← findDeclarationRangesCore? c.name then
      fields := [("line", toJson ranges.selectionRange.pos.line)]
  catch _ => pure ()
  try
    let fmt ← Lean.Meta.MetaM.run' (Meta.ppExpr c.type)
    let text := fmt.pretty
    fields := ("type", toJson (text.take 4096).toString) ::
              ("type_truncated", toJson (decide (text.length > 4096))) :: fields
  catch _ => pure ()
  return fields

-- Stream optional comparison evidence separately from the declaration report.
-- Limit work per expression and temporary storage per audit. An absent key is
-- unknown, never a reason to reject a theorem or to equate two proofs.
def comparisonKey (params : List Name) (e : Expr) : CoreM String := do
  if e.approxDepth > 512 then return ""
  try
    let (_, key) ← (keyExpr params e).run s!"u{params.length};"
    return key
  catch _ => return ""

def writeKeys (h : IO.FS.Handle) (c : TheoremVal) (budget : Nat) : CoreM Nat := do
  if budget == 0 then return 0
  try
    let typeKey ← comparisonKey c.levelParams c.type
    let proofKey ← comparisonKey c.levelParams c.value
    let line := (toJson #[c.name.toString, typeKey, proofKey]).compress
    if line.utf8ByteSize + 1 > budget then return 0
    h.putStrLn line
    return budget - line.utf8ByteSize - 1
  catch _ => return 0

def inspectModules (mods : Array Name) (watch : Array String)
    (keys : Option IO.FS.Handle) : CoreM Json := do
  let mut budget := 128 * 1024 * 1024
  let mut statements := #[]
  let env ← getEnv
  let mut thms : NameSet := {}
  let mut total := 0
  let mut declared := #[]
  let mut holes := #[]
  for mod in mods do
    let some idx := env.getModuleIdx? mod
      | throwError "missing module {mod}"
    for c in env.header.moduleData[idx.toNat]!.constants do
      if !watch.isEmpty && watch.contains c.name.toString then
        match c with
        | .thmInfo _ => statements := statements.push (← statement c "theorem" none)
        | .defnInfo d => statements := statements.push (← statement c "definition" (some d.value))
        | _ => pure ()
      if c matches .thmInfo _ then
        thms := thms.insert c.name
        total := total + 1
      else if c matches .axiomInfo _ then
        declared := declared.push c.name.toString
      else if c.getUsedConstantsAsSet.contains `sorryAx then
        holes := holes.push c.name.toString
  auditLog s!"Found {total} theorems. Checking axiom dependencies"
  let start ← IO.monoMsNow
  let mut unfinished := 0
  let mut rows := #[]
  for mod in mods do
    let some idx := env.getModuleIdx? mod
      | throwError "missing module {mod}"
    for c in env.header.moduleData[idx.toNat]!.constants do
      if let .thmInfo thm := c then
        if let some h := keys then
          budget ← writeKeys h thm budget
        let ax ← collectAxioms c.name
        let used := c.getUsedConstantsAsSet.toList
        let deps := used.filter (fun d => thms.contains d)
        let direct := used.filter (fun d => ax.contains d)
        rows := rows.push (Json.mkObj ((← theoremInfo c) ++ [
          ("name", toJson c.name.toString), ("module", toJson mod.toString),
          ("dependencies", toJson (deps.map Name.toString)),
          ("axioms", toJson (ax.map Name.toString)),
          ("direct_axioms", toJson (direct.map Name.toString)),
          ("unfinished", toJson (ax.contains `sorryAx))]))
        if ax.contains `sorryAx then
          unfinished := unfinished + 1
        if rows.size % 100 == 0 || rows.size == total then
          theoremProgress rows.size total unfinished start
  auditLog s!"Writing report | theorems {rows.size} | unfinished {unfinished} | unfinished definitions {holes.size}"
  return Json.mkObj [
    ("theorems", toJson rows),
    ("statements", toJson statements),
    ("declared_axioms", toJson declared),
    ("unfinished_definitions", toJson holes)]

def main (args : List String) : IO Unit := do
  let [input, output] := args | throw (IO.userError "expected input and output files")
  let root ← findSysroot
  initSearchPath root
  let mods := ((← IO.FS.lines input).map String.toName)
  auditLog s!"Loading {mods.size} Lean modules"
  let env ← importModules (mods.map fun mod => { module := mod }) {}
  auditLog "Modules loaded. Scanning declarations"
  let watchPath : System.FilePath := input ++ ".watch"
  let watch ← if ← watchPath.pathExists then IO.FS.lines watchPath else pure #[]
  let keys ← try
    pure (some (← IO.FS.Handle.mk (output ++ ".keys") .write))
  catch _ => pure none
  let (report, _) ← (inspectModules mods watch keys).toIO
    { fileName := input, fileMap := default } { env }
  let available ← (root / "bin" / "leanchecker").pathExists
  IO.FS.writeFile output (Json.mkObj [
    ("declarations", report), ("checker_available", toJson available)]).compress
  auditLog "Declaration report written"
"""


def _module_sources(work):
    """Include compiled local packages and avoid ambiguous source links."""
    modules = {}
    for path, mod in source_modules(work):
        if mod:
            modules[mod] = None if mod in modules or (work / path).is_symlink() else path.as_posix()
    return modules


def _roots(modules):
    """leanchecker recursively checks all modules under each given prefix."""
    names = set(modules)
    for name in modules:
        if not any(name[:i] in names for i, c in enumerate(name) if c == "."):
            yield name


class Cancelled(Exception):
    """User cancellation, separate from a failed declaration or checker error."""
    report = None


def compile_inspector(check, helper):
    """Avoid keeping the Lean frontend and its mapped imports alive during inspection."""
    c_file = helper.with_suffix(".c")
    binary = helper.with_name("lh-inspect")
    check("lake", "env", "lean", f"--root={helper.parent}", "-c", str(c_file), str(helper))
    check("lake", "env", "leanc", "-O0", "-o", str(binary), str(c_file))
    return ("lake", "env", str(binary))


def run_audit(work: Path, check, mode: str = "auto", *, fail_fast=False, watch=None, policy_check=None,
              checkpoint=None, on_checkpoint=None, inspector=None) -> dict:
    """Call check(*argv) in work, using the same timeout and logs as the build."""
    if mode not in ("yes", "no", "auto"):
        raise ValueError("Expected leanchecker mode auto, yes or no")
    report = dict(modules=[], declarations_complete=False, theorem_count=0, unfinished_count=0, axioms=[],
                  declared_axioms=[], unfinished_definitions=[], theorems=[],
                  leanchecker="disabled" if mode == "no" else "not_run",
                  ok=False, errors=[])
    try:
        sources = _module_sources(work)
    except (OSError, TypeError, ValueError) as exc:
        report["errors"].append(str(exc))
        return report
    modules = sorted(sources)
    report["modules"] = modules
    if not modules:
        if policy_check:
            report["policy"] = policy_check(report)
        report["errors"].append("No compiled project modules with matching Lean sources found")
        return report
    try:
        notify = on_checkpoint or (lambda *args: None)
        saved = checkpoint.load(modules) if checkpoint else None
        if saved:
            report.update(saved["report"])
            available = saved["checker_available"]
            notify("reused", "audit", saved["run_id"])
        else:
            if checkpoint:
                notify("miss", "audit", checkpoint.reason)
            with tempfile.TemporaryDirectory(prefix="leanharbor-") as tmp:
                helper = Path(tmp) / "Inspect.lean"
                source, result = Path(tmp) / "modules", Path(tmp) / "report.json"
                helper.write_text(_INSPECTOR)
                if watch:
                    names = [*watch.get("theorems", []), *watch.get("definitions", [])]
                    source.with_suffix(".watch").write_text("\n".join(names))
                source.write_text("\n".join(modules) + "\n")
                if inspector:
                    inspector(helper, source, result, len(modules))
                else:
                    check("lake", "env", "lean", "--run", str(helper), str(source), str(result))
                data = json.loads(result.read_text())
                read_fingerprints(Path(str(result) + ".keys"), data["declarations"]["theorems"])
            report.update(data["declarations"])
            report["statements"] = fingerprint_statements(report.get("statements", []))
            rows = report["theorems"]
            for row in rows:
                if source_path := sources.get(row.get("module")):
                    row["source"] = source_path
            report["fingerprints"] = dict(
                types=sum("type_fingerprint" in row for row in rows),
                proofs=sum("proof_fingerprint" in row for row in rows))
            report["declarations_complete"] = True
            report["theorem_count"] = len(rows)
            report["unfinished_count"] = sum(t["unfinished"] for t in rows)
            report["axioms"] = sorted({a for t in rows for a in t["axioms"]})
            available = data["checker_available"]
        if policy_check:
            report["policy"] = policy_check(report)
        if (report.get("policy", {}).get("violations") or
                (fail_fast and (report["unfinished_count"] or report["unfinished_definitions"]))):
            # Keep the complete declaration report even when replay is skipped.
            report["stopped_early"] = True
            return report
        clean = not (report["unfinished_count"] or report["unfinished_definitions"])
        if checkpoint and clean and not saved:
            if checkpoint.save_scan(report, available):
                notify("saved", "audit", checkpoint.reason)
            else:
                notify("skipped", "audit", checkpoint.reason)
        if mode != "no":
            if available:
                if saved and saved.get("replay_run_id"):
                    notify("reused", "replay", saved["replay_run_id"])
                    report["leanchecker"] = "passed"
                else:
                    report["leanchecker"] = "failed"
                    check("lake", "env", "leanchecker", "--verbose", *_roots(modules), replay_modules=modules)
                    report["leanchecker"] = "passed"
                    if checkpoint and clean:
                        notify("saved" if checkpoint.save_replay(report) else "skipped", "replay", checkpoint.reason)
            else:
                report["leanchecker"] = "unavailable"
                if mode == "yes":
                    report["errors"].append("leanchecker required but unavailable in this toolchain")
    except Cancelled as exc:
        if report["leanchecker"] == "failed":
            report["leanchecker"] = "cancelled"
        exc.report = report
        raise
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


class ReplayCoverage:
    """Count only compiled project modules. Other search-path entries may also be replayed."""

    def __init__(self, modules, toolchain):
        self.expected = set(modules)
        self.seen = set()
        # In Lean 4.37.1 checkOlean prints each name *before* t.get,
        # advancing to the next entry only on success. Other versions can
        # still report coverage without assuming this ordering.
        self.ordered = toolchain == "v4.37.1"
        self.pending = None

    def announce(self, name):
        self.pending = name if name in self.expected and name not in self.seen else None
        if self.pending:
            self.seen.add(name)

    def counts(self, passed=False):
        total = len(self.expected) or None
        confirmed = None
        if total and passed:
            confirmed = len(self.seen)
        elif total and self.ordered:
            confirmed = len(self.seen) - int(self.pending is not None)
        return dict(modules_total=total, modules_seen=len(self.seen) if total else None,
                    modules_confirmed=confirmed)

    def final(self, passed):
        data = self.counts(passed)
        if self.expected:
            missing = self.expected - self.seen
            data["unseen_sample"] = sorted(missing)[:20]
        return data


def enrich_replay(report):
    """Reconstruct legacy counters on read only when all announcements were retained."""
    audit = report.get("audit") or {}
    replay = audit.get("replay")
    if not replay or "modules_total" in replay or not audit.get("modules"):
        return
    coverage = ReplayCoverage(audit["modules"], audit.get("toolchain"))
    replay["modules_total"] = len(coverage.expected)
    log = report.get("log") or ""
    start = log.rfind("[Audit] Running leanchecker kernel replay")
    if start < 0:
        return
    excerpt = log[start:].split("\n[Replay] Timeout (", 1)[0].split("\nAudit:", 1)[0]
    names = [line[10:].strip() for line in excerpt.splitlines() if line.startswith("replaying ")]
    if len(names) != replay.get("announcements") or (names and names[-1] != replay.get("last_module")):
        return
    for name in names:
        coverage.announce(name)
    replay.update(coverage.final(audit.get("leanchecker") == "passed"))
    if replay.get("timeout"):
        for scope in ("replay", "total"):
            if f"[Replay] Timeout ({scope} deadline)" in log[start:]:
                replay["deadline"] = scope


class AuditProgress:
    """Live telemetry only. The checker exit code and report decide the outcome."""

    phases = {
        "starting": "Starting declaration inspector",
        "loading": "Loading Lean modules",
        "indexing": "Scanning declarations",
        "theorems": "Checking axiom dependencies",
        "writing": "Writing declaration report",
        "replay": "Running leanchecker kernel replay",
        "strict": "Checking build warnings",
    }

    def __init__(self, stage, publish, log, clock=time.monotonic, *, warn_seconds=300,
                 modules=(), toolchain=None, budget=None, deadline=None):
        self.publish, self.log, self.clock = publish, log, clock
        self.phase = "starting" if stage == "audit" else stage
        self.kind = stage
        self.started = self.changed = self.last_beat = clock()
        self.counting = None
        self.current = self.total = self.unfinished = None
        self.map_warned = False
        self.buffer = ""
        self.stats = self.last_sample = self.last_live = None
        if stage == "replay":
            self.warn_seconds = warn_seconds
            self.coverage = ReplayCoverage(modules, toolchain)
            self.replay = dict(**self.coverage.counts(), budget_seconds=budget, deadline=deadline,
                               last_module=None, announcements=0, warned=False,
                               timeout=False, exit_code=None, sampled_at=None,
                               cpu_percent=None, rss_bytes=None, peak_rss_bytes=None,
                               peak_cpu_percent=None, memory_bytes=None, memory_limit_bytes=None)
        self.log(f"[Audit] {self.phases[self.phase]}\n")
        if stage == "replay" and self.replay["modules_total"]:
            self.log(f"[Replay] Project modules: {self.replay['modules_total']}\n")
        self.tick(force=True)

    def attach(self, pid):
        self.stats = ReplayStats(pid, inspector=True) if self.kind == "audit" else ReplayStats(pid)

    def finish(self, exit_code, timeout):
        # An exited process disappears from procfs. Retain the timestamp of the
        # last real observation, never attribute the parent's usage to it.
        r = self.replay
        if self.last_live:
            r.update(self.last_live)
        now = self.clock()
        r.update(exit_code=exit_code, timeout=timeout, elapsed=int(now - self.started),
                 idle=int(now - self.changed))
        r.update(self.coverage.final(exit_code == 0 and not timeout))
        status = f"exit={exit_code}" if exit_code is not None else "no exit code"
        self.log(f"\n[Replay] {status} timeout={timeout} elapsed={r['elapsed']}s"
                 f"{self.module_summary()} | last announcement={r['last_module'] or '-'} ({r['idle']}s ago)"
                 f" | sample={r['sampled_at'] or '-'} | {self.resources()}\n")
        return r.copy()

    def module_summary(self):
        r = self.replay
        if not r["modules_total"]:
            return ""
        counts = f" | modules reported {r['modules_seen']}/{r['modules_total']}"
        if r["modules_confirmed"] is not None:
            counts += f" | confirmed {r['modules_confirmed']}/{r['modules_total']}"
        return counts

    def resources(self):
        def metric(key, unit):
            value = self.replay[key]
            return f"{value}{unit}" if value is not None else "n/a"

        return (f"CPU={metric('cpu_percent', '%')} (peak {metric('peak_cpu_percent', '%')})"
                f" | RSS={metric('rss_bytes', ' B')} (peak {metric('peak_rss_bytes', ' B')})"
                f" | cgroup={metric('memory_bytes', ' B')}/{metric('memory_limit_bytes', ' B')}")

    def feed(self, text):
        if self.phase == "strict":
            self.tick()
            return
        lines = (self.buffer + text).split("\n")
        self.buffer = lines.pop()[-512:]
        changed = False
        for line in lines:
            if self.phase == "replay":
                # Verbose replay logs announce modules, not completed checks.
                if line.startswith("replaying ") and (module := line[10:].strip()):
                    self.changed = self.clock()
                    self.coverage.announce(module)
                    self.replay.update(**self.coverage.counts(), last_module=module[:256], warned=False,
                                       announcements=self.replay["announcements"] + 1)
                continue
            if not line.startswith("[Audit] "):
                continue
            event = line[8:].strip()
            if event.startswith("Loading "):
                self.phase = "loading"
            elif event.startswith("Modules loaded."):
                self.phase = "indexing"
            elif match := re.fullmatch(r"Found (\d{1,10}) theorems\. Checking axiom dependencies", event):
                self.phase = "theorems"
                self.current = self.unfinished = 0
                self.total = int(match[1])
                self.counting = self.clock()
            elif match := re.fullmatch(
                    r"Theorems (\d{1,10})/(\d{1,10}) \([\d.]+%\) \| unfinished (\d{1,10}) \| elapsed \d+s", event):
                done, total, unfinished = map(int, match.groups())
                if (self.phase != "theorems" or total != self.total or
                        not self.current < done <= total or not self.unfinished <= unfinished <= done):
                    continue
                self.current, self.unfinished = done, unfinished
            elif event.startswith("Writing report "):
                self.phase = "writing"
            else:
                continue
            self.changed = self.clock()
            changed = True
        self.tick(force=changed)

    def tick(self, force=False):
        now = self.clock()
        beat = now - self.last_beat >= 10
        elapsed, idle = int(now - self.started), int(now - self.changed)
        extra = {}
        sample = None
        if self.stats and (self.last_sample is None or now - self.last_sample >= 2):
            self.last_sample = now
            sample = self.stats.sample()
            if sample["sampled_at"] is not None:
                self.last_live = sample
                count, cap = sample.get("map_count"), sample.get("max_map_count")
                if cap and count and count * 100 >= cap * 85 and not self.map_warned:
                    self.map_warned = True
                    self.log(f"\n[Resources] High mapping pressure: {count}/{cap}. Continuing all checks.\n")
            force = True
        if self.kind == "audit" and self.last_live:
            extra["resources"] = self.last_live.copy()
        if self.phase == "replay":
            r = self.replay
            if sample:
                r.update(sample)
            if idle >= self.warn_seconds and not r["warned"]:
                self.log(f"\n[Replay] Warning: no new module announcement for {idle}s."
                         " Replay continues. Check CPU and memory.\n")
                r["warned"] = force = True
            r.update(elapsed=elapsed, idle=idle)
            extra["replay"] = r.copy()
        if not beat and not force:
            return
        speed = eta = None
        if self.phase == "theorems" and self.current and now > self.counting and idle < 60:
            rate = self.current / (now - self.counting)
            speed = round(rate, 3)
            eta = round((self.total - self.current) / rate)
        if beat:
            self.last_beat = now
            count = f" | {self.current}/{self.total}" if self.total is not None else ""
            if self.phase == "replay":
                count += self.module_summary() + f" | {self.resources()}"
            if self.last_live:
                r = self.last_live
                if self.kind == "audit":
                    count += f" | CPU={r['cpu_percent']}% | RSS={r['rss_bytes']} B | cgroup={r['memory_bytes']} B"
                if r.get("map_count") is not None:
                    count += f" | maps={r['map_count']}/{r.get('max_map_count') or '?'}"
            self.log(f"\n[Audit] Heartbeat | {self.phases[self.phase]}{count} | elapsed {elapsed}s"
                     f" | last checkpoint {idle}s ago\n")
        self.publish(dict(phase=self.phase, current=self.current, total=self.total,
                          unfinished=self.unfinished, elapsed=elapsed, idle=idle, speed=speed,
                          eta=eta, updated=int(time.time()), **extra))
