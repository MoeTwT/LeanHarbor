"""Per-branch checks on declarations and source coverage, independent of kernel replay."""
from collections import defaultdict, deque
from fnmatch import fnmatchcase
import os
from pathlib import Path
import re


DEFAULTS = {
    "main_theorems": "",
    "protected_definitions": "",
    "axiom_policy": "off",
    "allowed_axioms": "propext\nClassical.choice\nQuot.sound",
    "coverage_policy": "report",
    "required_modules": "",
    "exclude_paths": "",
}
_CHOICES = {"axiom_policy": ("off", "main", "all"),
            "coverage_policy": ("report", "required", "all")}
_SEGMENT = r"(?:[^\s./\\*?«»]+|«[^«»]+»)"
_NAME = re.compile(_SEGMENT + r"(?:\." + _SEGMENT + r")*")


def normalize(settings):
    """Accept a full project, return only the policy settings. Empty allowlist means none."""
    result = {}
    for key, default in DEFAULTS.items():
        raw = settings.get(key, default)
        if not isinstance(raw, str) or len(raw.encode("utf-8")) > 8192:
            raise ValueError(f"Invalid or oversized {key}")
        if key in _CHOICES:
            if raw not in _CHOICES[key]:
                raise ValueError(f"Invalid {key}")
            result[key] = raw
            continue
        lines = list(dict.fromkeys(s.strip() for s in raw.splitlines() if s.strip()))
        if key in ("main_theorems", "protected_definitions") and len(lines) > 32:
            raise ValueError(f"At most 32 names in {key}")
        for line in lines:
            if not line.isprintable():
                raise ValueError(f"Invalid control character in {key}")
            if key == "exclude_paths":
                if ("\\" in line or ":" in line or any(p in ("", ".", "..") for p in line.split("/"))):
                    raise ValueError("Use repository-relative exclusion patterns")
            elif not _NAME.fullmatch(line):
                raise ValueError(f"Expected one Lean name per line in {key}")
        if key == "allowed_axioms" and "sorryAx" in lines:
            raise ValueError("sorryAx cannot be approved")
        result[key] = "\n".join(lines)
    if result["axiom_policy"] == "main" and not result["main_theorems"]:
        raise ValueError("Main theorem axiom checks require a main theorem")
    if result["coverage_policy"] == "required" and not result["required_modules"]:
        raise ValueError("Required module checks need at least one module")
    return result


def _path(rows, start, axiom):
    """Shortest witnessed chain of project theorem edges, never infer a direct use."""
    parents = {start: None}
    todo = deque([start])
    while todo:
        name = todo.popleft()
        row = rows[name]
        if axiom in row.get("direct_axioms", []):
            path = [axiom]
            while name is not None:
                path.append(name)
                name = parents[name]
            return path[::-1]
        for dep in sorted(row.get("dependencies", [])):
            if dep not in parents and dep in rows and axiom in rows[dep]["axioms"]:
                parents[dep] = name
                todo.append(dep)
    return []  # e.g. a definition or an imported library between theorem and axiom


def _axioms(report, cfg, violations):
    policy = cfg["axiom_policy"]
    allowed = cfg["allowed_axioms"].splitlines()
    rows = {t["name"]: t for t in report.get("theorems", [])}
    main = cfg["main_theorems"].splitlines()
    missing = [name for name in main if name not in rows]
    if policy == "main" and missing:
        violations.append("Main theorem not audited: " + ", ".join(missing[:5]))
    selected = [n for n in main if n in rows] if policy == "main" else list(rows)
    used = {a for n in selected for a in rows[n]["axioms"]}
    blocked = used.difference(allowed) if policy != "off" else set()
    if blocked:
        violations.append("Unapproved axiom dependencies: " + ", ".join(sorted(blocked)[:5]))
    affected = [n for n in selected if not blocked.isdisjoint(rows[n]["axioms"])]
    examples = []
    # Prefer the user's target theorems over the many downstream declarations.
    for name in sorted(affected, key=lambda n: (n not in main, n)):
        for axiom in sorted(blocked.intersection(rows[name]["axioms"])):
            examples.append(dict(theorem=name, axiom=axiom, path=_path(rows, name, axiom)))
            if len(examples) == 20:
                break
        if len(examples) == 20:
            break
    return dict(policy=policy, allowed=allowed, declared=sorted(report.get("declared_axioms", [])),
                used=sorted(used), blocked=sorted(blocked), missing_theorems=missing,
                affected_count=len(affected), examples=examples)


def _matches(parts, pattern):
    """Root-relative glob, with ** matching zero or more complete path segments."""
    positions = {0}
    for glob in pattern:
        if glob == "**":
            positions = set(range(min(positions), len(parts) + 1))
        else:
            positions = {i + 1 for i in positions if i < len(parts) and fnmatchcase(parts[i], glob)}
        if not positions:
            return False
    return len(parts) in positions


def _coverage(work, report, cfg, violations):
    # Mirror audit._modules' longest-suffix match for Lake projects with a srcDir.
    lib = work / ".lake/build/lib/lean"
    if not lib.is_dir():
        lib = lib.parent
    objects = {p.relative_to(lib).with_suffix("").parts for p in lib.rglob("*.olean")
               if p.is_file() and not p.is_symlink()}
    patterns = [p.split("/") for p in cfg["exclude_paths"].splitlines()]
    matches = defaultdict(list)
    missing, excluded, ambiguous = [], [], []
    audited = set(report.get("modules", []))
    confirmed = set()
    compiled = 0

    def raise_error(exc):
        raise exc  # An unreadable directory must not silently improve coverage.

    for parent, dirs, files in os.walk(work, onerror=raise_error):
        dirs[:] = [d for d in dirs if d not in {".lake", ".git"}]
        for name in files:
            if not name.endswith(".lean"):
                continue
            source = Path(parent) / name
            path = source.relative_to(work)
            rel = path.as_posix()
            if rel == "lakefile.lean":
                continue
            ignored = any(_matches(path.parts, pattern) for pattern in patterns)
            if ignored:
                excluded.append(rel)
            parts = path.with_suffix("").parts
            match = next((parts[i:] for i in range(len(parts)) if parts[i:] in objects), None)
            if match:
                matches[".".join(match)].append(rel)
            elif not ignored:
                missing.append(rel)

    skipped = set(excluded)
    for module, paths in matches.items():
        for path in paths:
            if path in skipped:
                continue
            # One .olean cannot prove which of two colliding source files it came from.
            if len(paths) > 1 or (work / path).is_symlink():
                ambiguous.append(path)
                continue
            compiled += 1
            if module in audited:
                confirmed.add(module)
            else:
                missing.append(path)

    policy = cfg["coverage_policy"]
    required = cfg["required_modules"].splitlines()
    absent = sorted(set(required) - confirmed)
    count = len(confirmed) + len(missing) + len(ambiguous)
    if policy != "report" and absent:
        violations.append("Required modules not audited: " + ", ".join(absent[:5]))
    if policy == "all":
        if not count:
            violations.append("No Lean sources in coverage scope")
        if missing:
            violations.append(f"Sources not audited ({len(missing)}): " + ", ".join(sorted(missing)[:3]))
        if ambiguous:
            violations.append(f"Ambiguous sources ({len(ambiguous)}): " + ", ".join(sorted(ambiguous)[:3]))
    return dict(policy=policy, source_count=count, compiled_count=compiled, audited_count=len(confirmed),
                excluded=sorted(excluded), missing=sorted(missing), ambiguous=sorted(ambiguous),
                required=required, missing_required=absent)


def evaluate(work, report, settings):
    """Evaluate after the inspector succeeds. Object presence does not imply freshness."""
    cfg = normalize(settings)
    violations = []
    return dict(axioms=_axioms(report, cfg, violations),
                coverage=_coverage(Path(work), report, cfg, violations),
                violations=violations)
