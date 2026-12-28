"""Optional whole-phase checkpoints for trusted builds. Never infer a pass from logs."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time


_MAX_BYTES = 256 * 1024 * 1024
_ARTIFACTS = (".lean", ".olean", ".olean.private", ".olean.server", ".ir", ".so", ".dylib", ".dll")
_CONFIG = {"lakefile.toml", "lake-manifest.json", "lean-toolchain"}


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _complete(report, modules):
    if not isinstance(report, dict) or not modules or report.get("modules") != modules:
        return False
    rows = report.get("theorems")
    return (report.get("declarations_complete") is True and isinstance(rows, list)
            and report.get("theorem_count") == len(rows)
            and report.get("unfinished_count") == 0 and report.get("unfinished_definitions") == []
            and report.get("errors") == [] and not report.get("stopped_early")
            and not report.get("policy", {}).get("violations")
            and all(isinstance(row, dict) and row.get("unfinished") is False for row in rows))


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _raise(error):
    raise error


class Checkpoints:
    """One atomic record per branch. Every cache hit requires a content hash."""

    def __init__(self, work, *, project, sha, run_id, context, check=None):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", project):
            raise ValueError("Invalid checkpoint project")
        self.work = Path(work).resolve()
        self.path = self.work.parent / ".leanharbor-checkpoints" / project / "latest.json"
        self.context = dict(format=1, project=project, sha=sha, context=context)
        self.run_id = run_id
        self.check = check
        self.reason = "not_checked"
        self.key = self.record = None
        self.modules = []
        self._snapshot = {}
        self._prefix = self.work
        self._search = []
        self._deferred = False
        self._next_check = 0

    def _poll(self):
        if self.check and time.monotonic() >= self._next_check:
            self._next_check = time.monotonic() + 0.5
            self.check()

    def _probe(self, *args):
        return subprocess.check_output(args, cwd=self.work, text=True, timeout=10,
                                       stderr=subprocess.DEVNULL).strip()

    def _files(self, root):
        for base, dirs, files in os.walk(root, onerror=_raise):
            dirs[:] = sorted(d for d in dirs if d != ".git")
            if any((Path(base) / d).is_symlink() for d in dirs):
                raise ValueError("Linked directory")
            for name in sorted(files):
                if name.endswith(_ARTIFACTS) or name in _CONFIG or ".so." in name:
                    yield Path(base) / name

    def _environment(self):
        prefix = Path(self._probe("lean", "--print-prefix"))
        if not prefix.is_absolute():
            raise ValueError("Unknown toolchain")
        lib = prefix / "lib/lean"
        search = self._probe("lake", "env", "printenv", "LEAN_PATH").split(os.pathsep)
        for entry in search:
            path = Path(entry)
            if not path.is_absolute() or not (path.resolve().is_relative_to(self.work)
                                              or path.resolve() == lib.resolve()):
                raise ValueError("External search path")
        return prefix, search

    def _capture(self):
        self._prefix, self._search = self._environment()
        self._snapshot = {}
        for path in self._inputs(self._prefix):
            self._poll()
            before = path.lstat()
            if not stat.S_ISREG(before.st_mode):
                raise ValueError("Unsupported checkpoint input")
            self._snapshot[path] = _identity(before)

    def _fingerprint(self):
        digest = hashlib.sha256(_json([self.context, self.modules, self._search, str(self._prefix)]))
        # Bind every byte to the pre-scan input set. Never use metadata for a hit.
        for path, identity in self._snapshot.items():
            self._poll()
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
                before = os.fstat(source.fileno())
                if _identity(before) != identity:
                    raise ValueError("Input changed before hashing")
                digest.update(_json([str(path), before.st_size, before.st_mode]))
                while chunk := source.read(1024 * 1024):
                    digest.update(chunk)
                    self._poll()
                if _identity(os.fstat(source.fileno())) != identity:
                    raise ValueError("Input changed while hashing")
        return digest.hexdigest()

    def _inputs(self, prefix):
        yield prefix / "bin/lean"
        yield prefix / "bin/lake"
        checker = prefix / "bin/leanchecker"
        if checker.exists():
            yield checker
        yield from self._files(prefix / "lib/lean")
        yield from self._files(self.work)

    def load(self, modules):
        self.record = self.key = None
        self._deferred = False
        self.modules = list(modules)
        self._next_check = 0
        self._poll()
        try:
            self._capture()
            if not self.path.exists():
                # A failed cold scan needs no toolchain or dependency file reads.
                self._deferred = True
                self.reason = "empty"
                return None
            self.key = self._fingerprint()
            with self.path.open("rb") as stream:
                signature = stream.readline(66)
                raw = stream.read(_MAX_BYTES + 1)
            if len(raw) > _MAX_BYTES or signature != hashlib.sha256(raw).hexdigest().encode() + b"\n":
                raise ValueError("Checkpoint checksum mismatch")
            data = json.loads(raw)
            if data["key"] != self.key or not self._unchanged():
                self.reason = "inputs_changed"
                return None
            if (not _complete(data["report"], self.modules) or not isinstance(data["checker_available"], bool)
                    or not isinstance(data["run_id"], str) or not data["run_id"]
                    or (data["replay_run_id"] is not None and
                        (not data["checker_available"] or not isinstance(data["replay_run_id"], str)
                         or not data["replay_run_id"]))):
                raise ValueError("Incomplete checkpoint")
            self.record = data
            self.reason = "hit"
            return {k: v for k, v in data.items() if k != "key"}
        except TimeoutError:
            raise
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            self.reason = "invalid" if self.key else "unsupported_inputs"
            return None

    def _unchanged(self):
        count = 0
        for path in self._inputs(self._prefix):
            self._poll()
            if self._snapshot.get(path) != _identity(path.lstat()):
                return False
            count += 1
        return count == len(self._snapshot)

    def _save(self, data):
        self._next_check = 0
        self._poll()
        try:
            if self._deferred:
                self._deferred = False
                if self._environment() != (self._prefix, self._search):
                    self.reason = "inputs_changed"
                    return False
                self.key = data["key"] = self._fingerprint()
            if not self._unchanged():
                self.reason = "inputs_changed"
                return False
            raw = _json(data)
            if len(raw) > _MAX_BYTES:
                self.reason = "too_large"
                return False
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as stream:
                tmp = Path(stream.name)
                try:
                    stream.write(hashlib.sha256(raw).hexdigest().encode() + b"\n")
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                    stream.close()
                    tmp.replace(self.path)
                finally:
                    tmp.unlink(missing_ok=True)
            self.record = data
            self.reason = "saved"
            return True
        except TimeoutError:
            raise
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, RecursionError):
            self.reason = "save_failed"
            return False

    def save_scan(self, report, checker_available):
        if (not (self.key or self._deferred) or not _complete(report, self.modules)
                or not isinstance(checker_available, bool)
                or report.get("leanchecker") not in ("disabled", "not_run")):
            return False
        scan = {k: v for k, v in report.items() if k not in ("policy", "leanchecker", "ok")}
        return self._save(dict(key=self.key, run_id=self.run_id, replay_run_id=None,
                               report=scan, checker_available=checker_available))

    def save_replay(self, report):
        if (not self.record or not self.record["checker_available"] or report.get("leanchecker") != "passed"
                or not _complete(report, self.modules)):
            return False
        return self._save(dict(self.record, replay_run_id=self.run_id))
