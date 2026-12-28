"""Conservative failure evidence for one verification command, not a proof verdict."""
from pathlib import Path
import os
import re
import signal
import subprocess

from replay_stats import _memory_files


def oom_counter(proc=Path("/proc"), root=Path("/sys/fs/cgroup")):
    """Snapshot the verifier's own OOM-kill counter, never host /proc/vmstat."""
    try:
        usage, _ = _memory_files(proc, root)
        if usage.name == "memory.current":
            # memory.events may aggregate unrelated descendants. Require local.
            events = usage.with_name("memory.events.local")
        else:
            events = usage.with_name("memory.oom_control")
        with events.open() as stream:
            stat = os.fstat(stream.fileno())
            for line in stream:
                key, value = line.split()
                if key == "oom_kill" and value.isascii() and value.isdecimal():
                    return stat.st_dev, stat.st_ino, int(value)
    except (OSError, ValueError):
        pass
    return None


def oom_delta(before, after):
    """A cgroup event says nothing about the victim PID in isolation."""
    if before and after and before[:2] == after[:2] and after[2] >= before[2]:
        return after[2] - before[2]
    return None


# Lean.Replay wraps the Kernel.Exception below in a declaration-specific message.
# Generic checker, import and resource errors don't establish a type rejection.
REJECTION = re.compile(
    r"while replaying declaration '[^\r\n]+':\r?\n\(kernel\) "
    r"(?:declaration type mismatch|declaration has (?:meta|free )variables|"
    r"(?:application |let-declaration )?type mismatch|function expected|type expected|"
    r"invalid projection|type of theorem '[^\r\n]+' is not a proposition)")


ALLOCATION = re.compile(
    r"(?m)^uncaught exception: failed to allocate ([0-9]{1,20}) bytes\b"
    r"( for file '[^\r\n]+' after mapping it failed:)?"
)


def classify(stage, exc, *, delta=None, deadline=None, lean_error=False, rejected=False, audit=None,
             output="", resources=None):
    """Preserve raw return codes. Shell-style 128+signal values are indicative."""
    code = exc.returncode if isinstance(exc, subprocess.CalledProcessError) else None
    signame = None
    if code is not None:
        if code < 0:
            try:
                signame = signal.Signals(-code).name
            except ValueError:
                pass
        elif code in (132, 134, 135, 136, 137, 139, 143):
            signame = signal.Signals(code - 128).name

    evidence = {}
    allocation = ALLOCATION.search(output) if code and stage in ("build", "audit", "replay", "strict") else None
    if isinstance(exc, (subprocess.TimeoutExpired, TimeoutError)):
        kind = "timeout"
    elif signame == "SIGSEGV":
        kind = "segfault"
    elif signame == "SIGKILL":
        kind = "oom" if delta and delta > 0 else "killed"
    elif signame in ("SIGABRT", "SIGBUS", "SIGFPE", "SIGILL"):
        kind = "crash"
    elif signame:
        kind = "killed"
    elif stage.startswith("checks:"):
        kind = "custom"
    elif allocation:
        evidence["requested_bytes"] = int(allocation[1])
        for key in ("peak_map_count", "max_map_count"):
            value = (resources or {}).get(key)
            if type(value) is int and value > 0:
                evidence[key] = value
        kind = "memory_allocation"
        if allocation[2]:
            kind = "memory_mapping"
            if evidence.get("max_map_count") and evidence.get("peak_map_count", 0) >= evidence["max_map_count"]:
                kind = "mapping_limit"
    elif stage == "replay":
        if (audit or {}).get("leanchecker") == "unavailable":
            kind = "setup"
        else:
            kind = "replay_rejected" if rejected and code else "replay_incomplete"
    elif stage == "audit" and audit and not audit.get("errors") and (
            audit.get("unfinished_count") or audit.get("unfinished_definitions")):
        kind = "unfinished"
    elif stage == "strict":
        kind = "strict"
    elif stage == "build" and lean_error:
        kind = "lean_error"
    elif stage in ("checkout", "prepare", "toolchain", "update", "cache", "targets") or isinstance(exc, FileNotFoundError):
        kind = "setup"
    else:
        kind = "other"
    return dict(kind=kind, stage=stage, exit_code=code, signal=signame,
                signal_inferred=bool(signame and code > 0), oom_kill_delta=delta,
                deadline=deadline if kind == "timeout" else None, **evidence)


def legacy_replay(report):
    """Use only persisted checker evidence when opening a pre-0.6.1 failure."""
    if report.get("state") != "FAIL" or report.get("stage") != "replay":
        return None
    audit = report.get("audit") or {}
    replay = audit.get("replay") or {}
    code = audit.get("leanchecker_exit_code", replay.get("exit_code"))
    if replay.get("timeout") is True:
        return classify("replay", TimeoutError(), deadline=replay.get("deadline"))
    if type(code) is int and code:
        return classify("replay", subprocess.CalledProcessError(code, ["leanchecker"]))
    return None
