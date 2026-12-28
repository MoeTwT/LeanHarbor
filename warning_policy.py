"""Classify actual Lake source files. Unknown paths never get an exemption."""
import json
from pathlib import Path
import re

from lake_sources import path_packages
from lean_diagnostics import PROOF_MARKER, _ANSI, _header


class Sources:
    def __init__(self, work):
        self.work = Path(work).absolute()
        self.roots = []
        self.valid = True
        try:
            self.roots = path_packages(self.work)
            manifest = self.work / "lake-manifest.json"
            if manifest.is_file() and not manifest.is_symlink():
                data = json.loads(manifest.read_text())
                for pkg in data["packages"]:
                    name = pkg.get("name")
                    if pkg.get("type") == "git" and isinstance(name, str) and re.fullmatch(r"[\w.-]+", name) and name not in (".", ".."):
                        root = self.work / ".lake/packages" / name
                        if root.is_dir() and root.resolve() == root:
                            self.roots.append(root)
        except (OSError, RuntimeError, TypeError, ValueError, KeyError):
            self.valid = False

    def locate(self, file):
        path = Path(file)
        if not self.valid or not file.endswith(".lean") or ".." in path.parts or "\\" in file:
            return "unknown", None
        matches = []
        try:
            for root in ([self.work] if path.is_absolute() else [self.work, *self.roots]):
                candidate = root / path
                if not candidate.is_relative_to(self.work):
                    continue
                if candidate.is_file():
                    if candidate.resolve() != candidate:
                        return "unknown", None
                    matches.append(candidate)
            if len(matches) == 1:
                found = matches[0]
                origin = "dependency" if any(found.is_relative_to(p) for p in self.roots) else "project"
                return origin, found.relative_to(self.work).as_posix()
        except (OSError, RuntimeError, ValueError):
            pass
        return "unknown", None

    def annotate(self, item):
        origin, path = self.locate(item["file"])
        item["origin"] = origin
        if path:
            item["file"] = path
        else:
            item["file"] = item["file"].removeprefix(str(self.work) + "/")
            if self.roots and item["file"]:
                item["source_unresolved"] = True


class WarningFiles:
    """Bounded display hints only. Keep full logs and count every warning separately."""

    def __init__(self):
        self.paths = {}
        self.remaining = 32 * 1024

    def record(self, path, eligible):
        if not path or not path.isprintable():
            return
        if path in self.paths:
            # An ambiguous or proof-related occurrence vetoes folding the whole file.
            self.paths[path] &= eligible
            return
        size = len(json.dumps(path)) + 2
        if len(self.paths) < 1024 and size <= self.remaining:
            self.remaining -= size
            self.paths[path] = eligible

    def foldable(self):
        return [path for path, safe in self.paths.items() if safe]


class WarningScan:
    """Count the command stream before either log or diagnostics truncation."""
    def __init__(self, work, policy, strict, files=None):
        self.files = files or WarningFiles()
        self.work, self.strict = work, strict
        self.sources = None
        self.summary = dict(policy=policy, project=0, dependency=0, unknown=0, blocking=0)
        self.buffer = ""
        self.overflow = False

    def line(self, raw):
        line = _ANSI.sub("", raw).strip()
        item = _header(line)
        if not (item and item["level"] == "warning" or re.match(r"warning(?:\([^)]*\))?:", line, re.I)):
            return
        if self.sources is None:
            self.sources = Sources(self.work)
        origin = self.sources.locate(item["file"])[0] if item and not self.overflow else "unknown"
        s = self.summary
        s[origin] += 1
        sensitive = bool(PROOF_MARKER.search(line))
        if self.strict and (s["policy"] == "all" or origin != "dependency" or sensitive):
            s["blocking"] += 1
        if item:
            self.files.record(item["file"], origin == "dependency" and not sensitive
                              and not (self.strict and s["policy"] == "all"))

    def feed(self, text):
        parts = text.replace("\r", "\n").split("\n")
        for i, part in enumerate(parts):
            size = 16384 - len(self.buffer)
            self.buffer += part[:size]
            self.overflow |= len(part) > size
            if i < len(parts) - 1:
                self.line(self.buffer)
                self.buffer = ""
                self.overflow = False

    def finish(self):
        self.feed("\n")
        return self.summary
