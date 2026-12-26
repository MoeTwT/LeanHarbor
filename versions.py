"""Public release discovery and conservative Lean/Mathlib pin editing for trial checkouts."""

import http.client
import json
import re
import stat
import subprocess
import tempfile
import time
import tomllib
from contextlib import suppress
from pathlib import Path
from urllib.request import HTTPRedirectHandler, Request, build_opener

VERSION = "0.6.2"
_CACHE = "leanharbor-releases.json"
_APP_CACHE = "leanharbor-app.json"
_APP_VERSION = re.compile(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}")
_DAY = 86400
_TAG = re.compile(r"v4\.(0|[1-9][0-9]{0,4})\.(0|[1-9][0-9]{0,4})(?:-rc([1-9][0-9]{0,4}))?")
_MATHLIB = "https://github.com/leanprover-community/mathlib4"
_TOOLCHAIN = "leanprover/lean4:"
_FILES = ("lean-toolchain", "lakefile.toml", "lakefile.lean", "lake-manifest.json")
_MAX_FILE = 1024 * 1024


def _tag(value):
    return value if isinstance(value, str) and _TAG.fullmatch(value) else None


def _key(tag):
    minor, patch, rc = _TAG.fullmatch(tag).groups()
    return int(minor), int(patch), rc is None, int(rc or 0)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _get(url):
    req = Request(url, headers={"User-Agent": "LeanHarbor release monitor"})
    with build_opener(_NoRedirect()).open(req, timeout=8) as response:
        data = response.read(2 * _MAX_FILE + 1)
        if len(data) > 2 * _MAX_FILE:
            raise ValueError("Release response too large")
        return data.decode("utf-8")


def _releases(repo):
    rows = json.loads(_get(f"https://api.github.com/repos/{repo}/releases?per_page=20"))
    if not isinstance(rows, list):
        raise TypeError("Expected GitHub releases")
    return {tag for row in rows if isinstance(row, dict) and not row.get("draft")
            and (tag := _tag(row.get("tag_name")))
            and ("-rc" in tag or not row.get("prerelease"))}


def _discover():
    lean = _releases("leanprover/lean4")
    mathlib = _releases("leanprover-community/mathlib4")
    pairs = {}
    checked = {}
    for channel in ("stable", "preview"):
        published = lean | mathlib
        if channel == "stable":
            published = {v for v in published if "-rc" not in v}
        # Never assume equal tag names imply a matching toolchain.
        for tag in sorted(published & lean & mathlib, key=_key, reverse=True)[:3]:
            if tag not in checked:
                url = f"https://raw.githubusercontent.com/leanprover-community/mathlib4/{tag}/lean-toolchain"
                checked[tag] = _get(url).strip() == _TOOLCHAIN + tag
            if checked[tag]:
                pairs[channel] = {"latest_lean": max(published & lean, key=_key),
                                  "latest_mathlib": max(published & mathlib, key=_key), "target": tag}
                break
        if channel not in pairs:
            raise ValueError("No verified release pair")
    return pairs


def _discover_app():
    data = json.loads(_get("https://api.github.com/repos/MoeTwT/LeanHarbor/releases/latest"))
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        raise ValueError("Expected a stable LeanHarbor release")
    tag = data.get("tag_name")
    if not isinstance(tag, str) or not _APP_VERSION.fullmatch(tag.removeprefix("v")):
        raise ValueError("Invalid LeanHarbor tag")
    return {"latest": tag.removeprefix("v")}


def _read(root, filename=_CACHE):
    try:
        with (root / filename).open() as stream:
            data = json.loads(stream.read(8192))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _refresh(root, filename, discover, force):
    now = int(time.time())
    data = _read(root, filename)
    attempted = data.get("attempted_at")
    delay = 60 if force else 3600 if data.get("failed") else _DAY
    if type(attempted) is int and 0 <= now - attempted < delay:
        return
    try:
        data = dict(discover(), checked_at=now, failed=False)
    except (OSError, ValueError, TypeError, RecursionError, http.client.HTTPException):
        data["failed"] = True
    data["attempted_at"] = now
    with suppress(OSError, RecursionError), tempfile.TemporaryDirectory(dir=root) as tmp:
        path = Path(tmp) / filename
        path.write_text(json.dumps(data))
        path.replace(root / filename)


def refresh(root: Path, force=False):
    """Called by sync only. Offline lookups never prevent ordinary verification."""
    _refresh(root, _CACHE, _discover, force)


def refresh_app(root: Path, force=False):
    _refresh(root, _APP_CACHE, _discover_app, force)


def _freshness(cache):
    checked = cache.get("checked_at")
    checked = checked if type(checked) is int else None
    stale = bool(cache.get("failed") or checked is None or not 0 <= time.time() - checked < _DAY)
    return checked, stale


def about(root: Path):
    cache = _read(root, _APP_CACHE)
    checked, stale = _freshness(cache)
    latest = cache.get("latest")
    if not isinstance(latest, str) or not _APP_VERSION.fullmatch(latest):
        latest = None
    available = bool(latest and tuple(map(int, latest.split("."))) > tuple(map(int, VERSION.split("."))))
    return {"version": VERSION, "latest": latest, "update_available": available,
            "checked_at": checked, "stale": stale}


def _version(config):
    toolchain = config.get("lean-toolchain", "").strip()
    return _tag(toolchain[len(_TOOLCHAIN):]) if toolchain.startswith(_TOOLCHAIN) else None


def _official(url):
    return url in (_MATHLIB, _MATHLIB + ".git")


def _packages(config):
    packages = json.loads(config["lake-manifest.json"])["packages"] if "lake-manifest.json" in config else []
    if not isinstance(packages, list) or not all(isinstance(p, dict) for p in packages):
        raise ValueError("Invalid Lake manifest")
    return packages


def _dependencies(packages):
    result = []
    for item in sorted(packages, key=lambda p: p.get("name") != "mathlib"):
        name = item.get("name")
        if not isinstance(name, str) or not re.fullmatch("[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}", name):
            continue
        version, rev = item.get("inputRev"), item.get("rev")
        if not isinstance(version, str) or not re.fullmatch(r"v[0-9]{1,5}(\.[0-9]{1,5}){2}(-rc[0-9]{1,5})?", version):
            version = None
        if not isinstance(rev, str) or not re.fullmatch("[a-f0-9]{40}", rev):
            rev = None
        result.append({"name": name, "version": version, "rev": rev})
        if len(result) == 100:
            break
    return result


def _locked(packages):
    matches = [p for p in packages if p["name"] == "mathlib"]
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError("Ambiguous Mathlib dependency")
    pin = matches[0]
    if pin["type"] != "git" or not _official(pin["url"]) or pin.get("subDir") or pin.get("inherited"):
        raise ValueError("Expected a direct official Mathlib Git dependency")
    return pin


def _toml_pin(text, locked):
    doc = tomllib.loads(text)
    matches = [p for p in doc.get("require", []) if p.get("name") == "mathlib"]
    if len(matches) != 1:
        raise ValueError("Expected one Mathlib dependency")
    dep = matches[0]
    scoped = locked and "git" not in dep and dep.get("scope") == "leanprover-community"
    if (not scoped and not _official(dep.get("git"))) or "subDir" in dep or "path" in dep:
        raise ValueError("Expected official Mathlib Git URL")
    tag = _tag(dep.get("rev"))
    if tag:
        # Reparse with a marker to exclude comments, multiline strings and other
        # dependencies pinned to the same version. Never rewrite the whole file.
        dep["rev"] = "leanharbor-marker"
        for i, match in enumerate(re.finditer(r"""(?m)^[ \t]*rev[ \t]*=[ \t]*["']([^"'\n]*)["']""", text)):
            if i > 100:
                break
            start, end = match.span(1)
            if match[1] == tag and tomllib.loads(text[:start] + dep["rev"] + text[end:]) == doc:
                return tag, start, end
    raise ValueError("Expected an explicit Mathlib revision")


def _lean_pin(text, locked):
    # Accept only literal Lake declarations. Do not evaluate Lean to read pins.
    declarations = re.findall(r'(?m)^[ \t]*require\s+(?:"leanprover-community"\s*/\s*)?"?mathlib\b', text)
    if len(declarations) != 1:
        raise ValueError("Expected one Mathlib dependency")
    matches = list(re.finditer(
        r'(?m)^[ \t]*require\s+(?:(?:mathlib|"mathlib")\s+from\s+git\s+"([^"\n]+)"\s*@'
        r'|"leanprover-community"\s*/\s*"mathlib"\s*@\s*git)\s*"([^"\n]+)"[ \t]*(?:--.*)?\r?$', text))
    if len(matches) != 1:
        raise ValueError("Expected one literal Mathlib dependency")
    m = matches[0]
    prefix = text[:m.start()]
    # Refuse apparent declarations inside block comments or multiline strings.
    if (prefix.count("/-") != prefix.count("-/") or prefix.count('"') % 2
            or (not _official(m[1]) if m[1] else not locked) or not _tag(m[2])):
        raise ValueError("Unsupported Mathlib declaration")
    return m[2], *m.span(2)


def _pin(config, locked):
    files = [name for name in ("lakefile.toml", "lakefile.lean") if name in config]
    if len(files) != 1:
        raise ValueError("Expected a single lakefile")
    name = files[0]
    text = config[name]
    tag, start, end = _toml_pin(text, locked) if name.endswith(".toml") else _lean_pin(text, locked)
    if locked and locked.get("inputRev") != tag:
        raise ValueError("Mathlib declaration and lock disagree")
    return tag, name, start, end


_INVALID = (ValueError, TypeError, KeyError, AttributeError, RecursionError)


def _inspect(config):
    info = {"lean": _version(config), "mathlib": None, "supported": False, "dependencies": []}
    with suppress(*_INVALID):
        packages = _packages(config)
        info["dependencies"] = _dependencies(packages)
        pin = _locked(packages)
        if pin:
            info["mathlib"] = _tag(pin.get("inputRev"))
        info["mathlib"] = _pin(config, pin)[0]
        info["supported"] = bool(info["lean"])
    return info


def inspect_project(mirror: Path, sha: str):
    """Inspect small, regular Git blobs of the pinned commit without checking out code."""
    info = dict(sha=sha, **_inspect({}))
    if not isinstance(sha, str) or not re.fullmatch("[a-f0-9]{40}", sha):
        return info

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=mirror, timeout=8, stderr=subprocess.DEVNULL)

    try:
        config = {}
        for row in git("ls-tree", "-lz", sha, "--", *_FILES).split(b"\0"):
            if row:
                mode, kind, _, size, name = row.decode().split()
                if mode not in ("100644", "100755") or kind != "blob" or int(size) > _MAX_FILE:
                    return info
                config[name] = git("show", "--no-textconv", f"{sha}:{name}").decode()
        info.update(_inspect(config))
    except (*_INVALID, OSError, subprocess.SubprocessError):
        pass
    return info


def describe(root: Path, info: dict, policy: str):
    cache = _read(root)
    pair = cache.get("preview" if policy == "preview" else "stable")
    pair = pair if isinstance(pair, dict) else {}
    target = _tag(pair.get("target"))
    checked, stale = _freshness(cache)
    lean, mathlib = _tag(info.get("lean")), _tag(info.get("mathlib"))
    if not lean:
        status = "unknown"
    elif not mathlib or not info.get("supported"):
        status = "unsupported"
    elif not target or stale:
        status = "unavailable"
    elif max(_key(lean), _key(mathlib)) > _key(target):
        status = "ahead"
    elif lean == mathlib == target:
        status = "current"
    else:
        status = "available"
    return {"lean": lean, "mathlib": mathlib, "target": target, "status": status, "sha": info.get("sha"),
            "latest_lean": _tag(pair.get("latest_lean")), "latest_mathlib": _tag(pair.get("latest_mathlib")),
            "dependencies": info.get("dependencies", []),
            "warning": lean == "v4.36.0", "checked_at": checked, "stale": stale}


def _checkout(work):
    if work.is_symlink():
        raise ValueError("Expected a checkout directory")
    config = {}
    for name in _FILES:
        path = work / name
        try:
            meta = path.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(meta.st_mode) or meta.st_size > _MAX_FILE or meta.st_nlink != 1:
            raise ValueError(f"Unsupported configuration file: {name}")
        config[name] = path.read_bytes().decode()
    return config


def inspect_work(work: Path):
    try:
        return _inspect(_checkout(work))
    except (OSError, ValueError):
        return _inspect({})


def prepare(work: Path, target: str):
    """Edit only the two release pins in the caller's disposable checkout."""
    config = _checkout(work)
    lean = _version(config)
    try:
        tag, name, start, end = _pin(config, _locked(_packages(config)))
    except _INVALID:
        raise ValueError("Unsupported Mathlib pin") from None
    if not lean or not _tag(target) or _key(target) < max(_key(lean), _key(tag)):
        raise ValueError("Unsupported or older target version")
    text = config[name]
    (work / name).write_bytes((text[:start] + target + text[end:]).encode())
    (work / "lean-toolchain").write_bytes(config["lean-toolchain"].replace(lean, target).encode())


def check_prepared(work: Path, target: str):
    """Verify that Lake kept both pins and locked the official repository."""
    config = _checkout(work)
    try:
        pin = _locked(_packages(config))
        if (_tag(target) and _version(config) == target and _pin(config, pin)[0] == target
                and pin and re.fullmatch("[0-9a-f]{40}", pin["rev"])):
            return
    except _INVALID:
        pass
    raise ValueError("Unexpected Lean or Mathlib version after lake update")
