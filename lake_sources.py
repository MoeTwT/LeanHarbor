"""Match sources to Lake artifacts within each repository-local package."""
import json
import os
from pathlib import Path


def path_packages(work):
    manifest = work / "lake-manifest.json"
    if not manifest.is_file() or manifest.is_symlink():
        return []
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("packages", []), list):
        raise TypeError("Expected a Lake manifest with a package list")
    roots = set()
    for pkg in data.get("packages", []):
        if not isinstance(pkg, dict) or pkg.get("type") != "path" or not isinstance(pkg.get("dir"), str):
            continue
        rel = Path(pkg["dir"])
        if not rel.parts or rel.is_absolute() or set(rel.parts) & {"..", ".git", ".lake"}:
            continue
        root = work / rel
        if root.is_dir() and root.resolve() == work.resolve() / rel:
            roots.add(root)
    return sorted(roots)


def _raise(exc):
    raise exc


def _objects(root):
    lib = root / ".lake/build/lib"
    if (lib / "lean").is_dir():
        lib /= "lean"
    if not lib.is_dir() or lib.resolve() != root.resolve() / lib.relative_to(root):
        return set()
    objects = set()
    for parent, _, files in os.walk(lib, onerror=_raise):
        for name in files:
            if name.endswith(".olean"):
                path = Path(parent) / name
                if not path.is_symlink() and path.is_file():
                    objects.add(path.relative_to(lib).with_suffix("").parts)
    return objects


def source_modules(work):
    """Yield repository paths and optional module names, including srcDir layouts."""
    roots = {work, *path_packages(work)}
    owners = {}
    for root in sorted(roots):
        objects = _objects(root)
        for parent, dirs, files in os.walk(root, onerror=_raise):
            base = Path(parent)
            dirs[:] = [d for d in dirs if d not in {".lake", ".git"} and base / d not in roots]
            for name in files:
                if not name.endswith(".lean") or (base == root and name == "lakefile.lean"):
                    continue
                path = base / name
                parts = path.relative_to(root).with_suffix("").parts
                mod = next((".".join(parts[i:]) for i in range(len(parts)) if parts[i:] in objects), None)
                # Lean resolves a module name only once on its search path.
                # Do not count two packages as replayed by a single import.
                if mod and owners.setdefault(mod, root) != root:
                    raise ValueError(f"Conflicting compiled Lean module in multiple packages: {mod}")
                yield path.relative_to(work), mod
