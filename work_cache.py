"""Project storage management. Only the serial verifier touches the work volume."""
from contextlib import contextmanager
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import tempfile
import time


REQUEST = "work-cache-request.json"
RESULT = "work-cache-result.json"
PREVIEW_TTL = 300
REQUEST_TTL = 30
FIELDS = {"total", "build", "dependencies", "other", "toolchains", "variants", "free", "capacity"}


def _write(path, data):
    fd, name = tempfile.mkstemp(dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _read(path):
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
            data = json.loads(f.read(8192))
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _fresh(data, seconds):
    stamp = data.get("timestamp")
    return type(stamp) is int and 0 <= time.time() - stamp <= seconds


def _nonce(value):
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{32}", value))


def _preview(key, result):
    return hmac.digest(key, json.dumps(result, sort_keys=True).encode(), "sha256").hex()


def dashboard(data, registry, reports, key):
    """One authenticated, session-bound preview. Never accept paths from the client."""
    action = data.get("action")
    fields = {"scan": set(), "status": {"request"}, "clear": {"token", "scope"}}
    if (not isinstance(action, str) or action not in fields or set(data) != {"id", "action"} | fields[action]
            or not isinstance(data["id"], str) or not re.fullmatch("[0-9a-f]{20}", data["id"])):
        raise ValueError("Invalid cache request")
    if action == "status" and not _nonce(data["request"]):
        raise ValueError("Invalid cache request ID")
    if action == "clear" and (data["scope"] not in ("build", "project")
                              or not isinstance(data["token"], str)
                              or not re.fullmatch("[0-9a-f]{64}", data["token"])):
        raise ValueError("Invalid cleanup confirmation")
    live = _read(reports / "verifier-memory.json")
    epoch = live.get("cache_epoch")
    if not _fresh(live, 10) or "cache_epoch" not in live:
        return dict(state="offline")
    request = _read(registry / REQUEST)
    result = _read(reports / RESULT)
    ident = data["id"]
    matches = (result.get("id") == ident and result.get("epoch") == epoch
               and _nonce(result.get("request")) and result.get("request") == request.get("request"))
    complete = matches and result.get("state") in ("ready", "done") and _fresh(result, PREVIEW_TTL)
    if action == "status":
        rid = data["request"]
        if request.get("request") != rid or request.get("id") != ident:
            return dict(state="stale", request=rid)
        if result.get("request") == rid and result.get("id") == ident:
            state = result.get("state")
            if state in ("error", "stale", "clearing", "scanning") and result.get("epoch") == epoch:
                return dict(state=state, request=rid)
            if complete:
                usage = result.get("usage")
                freed = result.get("freed", 0)
                if (not isinstance(usage, dict) or set(usage) != FIELDS
                        or any(type(v) is not int or v < 0 for v in [*usage.values(), freed])):
                    return dict(state="error", request=rid)
                return dict(state=state, request=rid, usage=usage, freed=freed, token=_preview(key, result))
        if not _nonce(epoch):
            return dict(state="busy", request=rid)
        if request.get("epoch") != epoch or not _fresh(request, REQUEST_TTL):
            return dict(state="stale", request=rid)
        return dict(state="pending", request=rid)
    if not _nonce(epoch):
        return dict(state="busy")
    # A large NAS can take minutes to scan. Never overwrite its active request.
    if request.get("epoch") == epoch:
        if result.get("request") == request.get("request"):
            if result.get("state") in ("clearing", "scanning"):
                return dict(state="busy")
        elif _fresh(request, REQUEST_TTL):
            return dict(state="busy")
    job = dict(id=ident, request=secrets.token_hex(16), epoch=epoch,
               action=action, timestamp=int(time.time()))
    if action == "clear":
        if not complete or not hmac.compare_digest(_preview(key, result), data["token"]):
            return dict(state="stale")
        job.update(scope=data["scope"], preview=result["request"])
    _write(registry / REQUEST, job)
    return dict(state="pending", request=job["request"])


def _directory(path):
    try:
        if not stat.S_ISDIR(path.lstat().st_mode):
            raise ValueError("Unsafe cache directory")
        return True
    except FileNotFoundError:
        return False


def _raise(error):
    raise error


def _measure(root, digest=None):
    # Count allocated blocks, not apparent file length. Never follow checkout links.
    sizes = dict(build=0, dependencies=0, other=0)
    links = set()

    def count(path, info):
        if digest is not None:
            digest.update(os.fsencode(path) + b"\0")
            digest.update(repr((info.st_dev, info.st_ino, info.st_mode, info.st_size,
                                info.st_mtime_ns, info.st_ctime_ns, info.st_blocks, info.st_nlink)).encode())
        if not stat.S_ISDIR(info.st_mode) and info.st_nlink > 1:
            inode = (info.st_dev, info.st_ino)
            if inode in links:
                return
            links.add(inode)
        prefix = path.split("/", 2)[:2]
        bucket = ("build" if prefix == [".lake", "build"] else
                  "dependencies" if prefix == [".lake", "packages"] else "other")
        sizes[bucket] += info.st_blocks * 512

    if _directory(root):
        for base, dirs, files, fd in os.fwalk(root, onerror=_raise, follow_symlinks=False):
            dirs.sort()
            relative = os.path.relpath(base, root)
            if relative == ".":
                count("", os.fstat(fd))
            for name in sorted(dirs + files):
                path = name if relative == "." else relative + "/" + name
                count(path, os.stat(name, dir_fd=fd, follow_symlinks=False))
    return sizes


def inspect(root, ident):
    if not re.fullmatch("[0-9a-f]{20}", ident):
        raise ValueError("Invalid project")
    names = sorted(n for n in os.listdir(root) if re.fullmatch(ident + r"(?:-[0-9a-f]{12})?", n))
    digest = hashlib.sha256()
    sizes = dict(build=0, dependencies=0, other=0)
    for name in names:
        digest.update(name.encode())
        work = root / name
        if not _directory(work):
            raise ValueError("Missing workspace")
        if _directory(work / ".lake"):
            _directory(work / ".lake" / "build")
        for key, size in _measure(work, digest).items():
            sizes[key] += size
    tools = sum(_measure(root / "elan").values())
    disk = shutil.disk_usage(root)
    return (dict(**sizes, total=sum(sizes.values()), variants=len(names), toolchains=tools,
                 free=disk.free, capacity=disk.total), digest.digest(), names)


@contextmanager
def _dirfd(name, parent=None):
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def _remove(root, names, scope):
    if not shutil.rmtree.avoids_symlink_attacks or scope not in ("build", "project"):
        raise ValueError("Unsupported cleanup")
    with _dirfd(root) as base:
        for name in names:
            if scope == "project":
                shutil.rmtree(name, dir_fd=base)
                continue
            with _dirfd(name, base) as work:
                if ".lake" not in os.listdir(work):
                    continue
                with _dirfd(".lake", work) as lake:
                    if "build" in os.listdir(lake):
                        shutil.rmtree("build", dir_fd=lake)


class Worker:
    """Consume at most one request between verification jobs, including upgrade trials."""

    def __init__(self, registry, reports, root=Path("/data")):
        self.registry, self.reports, self.root = registry, reports, root
        self.invalidate()

    def invalidate(self):
        self.epoch = secrets.token_hex(16)
        self.preview = self.last = None
        self.active = False
        self.idle_until = 0

    def heartbeat(self):
        return self.epoch if self.active or time.monotonic() < self.idle_until else None

    def poll(self, projects):
        self.idle_until = time.monotonic() + 6
        job = _read(self.registry / REQUEST)
        rid = job.get("request")
        if (job.get("epoch") != self.epoch or not _nonce(rid) or rid == self.last
                or not _fresh(job, REQUEST_TTL)):
            return
        self.last = rid
        ident = job.get("id")
        if not isinstance(ident, str) or not re.fullmatch("[0-9a-f]{20}", ident):
            return
        previous, self.preview = self.preview, None

        def publish(state, **extra):
            _write(self.reports / RESULT, dict(id=ident, request=rid, epoch=self.epoch, state=state,
                                                timestamp=int(time.time()), **extra))

        if ident not in projects or job.get("action") not in ("scan", "clear"):
            publish("stale")
            return
        clear = job["action"] == "clear"
        self.active = True
        try:
            publish("clearing" if clear else "scanning")
            usage, fingerprint, names = inspect(self.root, ident)
            freed = 0
            if clear:
                if (not previous or previous[:3] != (ident, job.get("preview"), fingerprint)
                        or time.monotonic() > previous[3]):
                    publish("stale")
                    return
                _remove(self.root, names, job.get("scope"))
                before = usage["total"]
                usage, fingerprint, _ = inspect(self.root, ident)
                freed = max(0, before - usage["total"])
            self.preview = (ident, rid, fingerprint, time.monotonic() + PREVIEW_TTL)
            publish("done" if clear else "ready", usage=usage, freed=freed)
        except (OSError, ValueError, RecursionError):
            self.preview = None
            publish("error")
        finally:
            self.active = False
            self.idle_until = time.monotonic() + 6
