"""Bounded snapshots of the inputs used by the verifier, never the web host."""
import hashlib
import json
import os
import re
import stat
from urllib.parse import urlsplit

import proof_guard
import versions


MAX_MANIFEST = 4 * 1024 * 1024
_SECRET = re.compile(r"password|passwd|authorization|credential|secret|token|api[_-]?key|private[_-]?key", re.I)


def _read(path, maximum):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
        meta = os.fstat(source.fileno())
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
            raise ValueError("Not a regular file")
        return source.read(maximum + 1)


def _safe(value):
    if isinstance(value, dict):
        return all(not _SECRET.search(k) and _safe(v) for k, v in value.items())
    if isinstance(value, list):
        return all(_safe(v) for v in value)
    if not isinstance(value, str):
        return True
    if re.search(r"[\x00-\x1f]|^(?:/|~|[a-zA-Z]:[\\/])|gh[pousr]_|github_pat_|-----BEGIN |@|[?#]", value):
        return False
    if "://" in value:
        parsed = urlsplit(value)
        return parsed.scheme in ("https", "http", "git") and bool(parsed.hostname) and not parsed.username
    return True


def _unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("Duplicate key")
    return obj


def _manifest(path):
    try:
        data = _read(path, MAX_MANIFEST)
        if len(data) > MAX_MANIFEST:
            return "oversize", None, None
        raw = data.decode("utf-8")
        obj = json.loads(raw, object_pairs_hook=_unique)
        if not isinstance(obj, dict) or not isinstance(obj.get("packages"), list):
            return "invalid", None, None
        if not _safe(obj):
            return "redacted", None, None
        return "complete", raw, hashlib.sha256(data).hexdigest()
    except FileNotFoundError:
        return "missing", None, None
    except (OSError, ValueError, RecursionError):
        return "invalid", None, None


def capture(worker, work=None):
    info = dict(version=versions.VERSION, toolchain=None, manifest=None, manifest_sha256=None,
                manifest_status="missing", image_digest=worker.image_digest,
                checks=worker.checks, mathlib_cache=worker.cache, proof_settings=worker.proof_settings,
                baseline=proof_guard.metadata(worker.proof_baseline))
    if work is not None:
        try:
            pin = _read(work / "lean-toolchain", 512)
            if len(pin) <= 512 and _safe(pin.decode("ascii").strip()) and re.fullmatch(r"[\w.+:/-]+", pin.decode("ascii").strip()):
                info["toolchain"] = pin.decode("ascii").strip()
        except (ValueError, OSError):
            pass
        info["manifest_status"], info["manifest"], info["manifest_sha256"] = _manifest(work / "lake-manifest.json")
    return info
