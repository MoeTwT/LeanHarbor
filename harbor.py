"""LeanHarbor verifies trusted GitHub branches."""

import argparse
import codecs
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import shlex
import signal
import subprocess as sp
import time


def log(*args):
    print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), *args, flush=True)


def stream(proc, timeout, output):
    """Drain both output streams even for progress updates without a newline."""
    deadline = time.monotonic() + timeout
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    with selectors.DefaultSelector() as selector:
        selector.register(proc.stdout, selectors.EVENT_READ)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not selector.select(remaining):
                raise sp.TimeoutExpired(proc.args, timeout)
            chunk = os.read(proc.stdout.fileno(), 16384)
            output(decoder.decode(chunk, final=not chunk))
            if not chunk:
                break
    proc.wait(timeout=max(0, deadline - time.monotonic()))


def run(*command, cwd=None, capture=False, timeout=180, output=None):
    with sp.Popen(command, cwd=cwd, text=True, start_new_session=True,
                  stderr=sp.STDOUT if output else None,
                  stdout=sp.PIPE if capture or output else None) as proc:
        try:
            if output:
                stream(proc, timeout, output)
            else:
                out, _ = proc.communicate(timeout=timeout)
        except BaseException:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
            raise
        if proc.returncode:
            raise sp.CalledProcessError(proc.returncode, command)
        return out.strip() if capture else None


def record(path, state, sha=None, **details):
    """Publish a complete snapshot to readers on the shared volume."""
    tmp = path.with_suffix(".tmp")
    data = dict(state=state, sha=sha, timestamp=int(time.time()), **details)
    tmp.write_text(json.dumps(data) + "\n")
    tmp.replace(path)


def read(path):
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
            return json.loads(f.read(65536))
    except (OSError, ValueError):
        return {"state": "WAIT", "sha": None}


def cache_key(work):
    digest = hashlib.sha256()
    for name in ("lean-toolchain", "lake-manifest.json", "lakefile.toml", "lakefile.lean"):
        path = work / name
        if path.exists():
            digest.update(name.encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def fetch_mathlib(work, mode, check):
    if mode == "no":
        return
    manifest = work / "lake-manifest.json"
    if mode == "auto":
        if not manifest.exists():
            return
        packages = json.loads(manifest.read_text()).get("packages", [])
        if not any(p.get("name") == "mathlib" for p in packages):
            return
    stamp = work / ".lake" / "leanharbor-cache-key"
    key = cache_key(work)
    if manifest.exists() and stamp.exists() and stamp.read_text() == key:
        return
    check("lake", "exe", "cache", "get")
    stamp.parent.mkdir(exist_ok=True)
    stamp.write_text(key)


@lru_cache(maxsize=256)
def check_branch(branch):
    run("git", "check-ref-format", "refs/heads/" + branch)


class Harbor:
    def __init__(self, env, mirror_root=Path("/mirror"), data_root=Path("/data")):
        self.repo = env.get("REPO", "")
        self.branch = env.get("BRANCH", "main")
        if (self.repo == "OWNER/REPO"
                or not re.fullmatch(r"[\w-]+/[\w.-]+", self.repo, re.ASCII)
                or self.repo.split("/")[1] in (".", "..")):
            raise ValueError("Set REPO to a GitHub owner/repository in .env or docker-compose.yml")
        check_branch(self.branch)
        self.interval = int(env.get("POLL_SECONDS", "300"))
        self.timeout = int(env.get("TIMEOUT_SECONDS", "7200"))
        self.cache = env.get("MATHLIB_CACHE", "auto")
        strict = env.get("STRICT", "yes")
        if self.interval < 60 or self.timeout <= 0:
            raise ValueError("POLL_SECONDS must be >= 60 and TIMEOUT_SECONDS must be positive")
        if strict not in ("yes", "no") or self.cache not in ("auto", "yes", "no"):
            raise ValueError("Expected STRICT=yes|no and MATHLIB_CACHE=auto|yes|no")
        self.strict = strict == "yes"
        self.targets = shlex.split(env.get("TARGETS", ""))
        if any(t.startswith("-") for t in self.targets):
            raise ValueError("TARGETS accepts Lake targets only")
        self.request = env.get("REQUEST", "")
        ident = hashlib.sha256(f"{self.repo}:{self.branch}".encode()).hexdigest()[:20]
        self.mirror = mirror_root / ident
        self.source = mirror_root / f"{ident}.json"
        self.work = data_root / ident
        self.ident = ident
        reports = Path(env.get("REPORT_ROOT", data_root))
        self.result = reports / f"{ident}.json"
        self.logfile = reports / f"{ident}.log"
        self.last = None
        self.attempts = 0
        self.retry_at = 0

    def sync_once(self):
        # Git invokes this helper on authentication challenges only. The token
        # never appears in argv, remote URLs, the mirror or the worker's env.
        helper = (
            '!f() { if test "$1" = get && test -s /run/leanharbor/github-token.txt; then '
            't=$(tr -d "[:space:]" < /run/leanharbor/github-token.txt); '
            'printf "username=x-access-token\\npassword=%s\\n" "$t"; fi; }; f'
        )
        errors = []

        def diagnostic(text):
            errors[:] = [("".join(errors) + text)[-2048:]]

        try:
            run("git", "init", "--quiet", "--bare", str(self.mirror))
            run("git", "-c", "credential.helper=" + helper, "fetch", "--quiet",
                "--no-tags", "--depth=1", f"https://github.com/{self.repo}.git",
                f"+refs/heads/{self.branch}:refs/heads/latest", cwd=self.mirror, timeout=900, output=diagnostic)
            sha = run("git", "rev-parse", "--verify", "refs/heads/latest",
                      cwd=self.mirror, capture=True)
        except Exception as exc:
            message = "".join(errors).strip() or str(exc)
            record(self.source, "ERROR", request=self.request, message=message)
            log("SYNC ERROR", message)
            raise
        record(self.source, "SYNC", sha, request=self.request)
        log("SYNC", self.repo, self.branch, sha)

    def checkout(self, sha):
        output = self.append if self.logfile.exists() else None
        run("git", "init", "--quiet", str(self.work), output=output)
        run("git", "fetch", "--quiet", "--no-tags", "--depth=1", self.mirror.as_uri(),
            "refs/heads/latest", cwd=self.work, timeout=600, output=output)
        if run("git", "rev-parse", "FETCH_HEAD", cwd=self.work, capture=True) != sha:
            raise RuntimeError("Branch moved during checkout")
        run("git", "checkout", "--quiet", "--detach", "--force", sha, cwd=self.work, output=output)
        run("git", "clean", "-ffdxq", "-e", "/.lake/", cwd=self.work, output=output)
        if not (self.work / "lean-toolchain").is_file():
            raise RuntimeError("Missing lean-toolchain at repository root")
        if not any((self.work / f"lakefile.{ext}").is_file() for ext in ("toml", "lean")):
            raise RuntimeError("Missing lakefile.toml or lakefile.lean at repository root")

    def append(self, text):
        if not text:
            return
        # Bound each repository's current log even for verbose builds.
        if self.logfile.stat().st_size > 2 * 1024 * 1024:
            tail = self.logfile.read_bytes()[-1024 * 1024:]
            self.logfile.write_bytes(tail)
        with self.logfile.open("a") as out:
            out.write(text)
        print(text, end="", flush=True)

    def stage(self, name, state="RUNNING"):
        record(self.result, state, self.last, request=self.request, stage=name,
               started=self.started, attempt=self.attempts)

    def build(self, sha):
        self.checkout(sha)
        deadline = time.monotonic() + self.timeout

        def check(*cmd):
            step = ("toolchain" if cmd[0] == "lean" else "cache" if "exe" == cmd[1]
                    else "targets" if cmd[1] == "check-build" else "build")
            self.stage(step)
            self.append("\n$ " + shlex.join(cmd) + "\n")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Build deadline exceeded")
            run(*cmd, cwd=self.work, timeout=remaining, output=self.append)

        check("lean", "--version")
        fetch_mathlib(self.work, self.cache, check)
        if not self.targets:
            check("lake", "check-build")
        flags = ["--wfail"] if self.strict else []
        check("lake", *flags, "build", *self.targets)

    def snapshot(self):
        source = read(self.source)
        if source.get("request", "") != self.request:
            return {"state": "WAIT", "sha": None}
        if source["state"] == "SYNC" and time.time() - source["timestamp"] > 2 * self.interval:
            source["state"] = "STALE"
        return source

    def verify_once(self):
        source = self.snapshot()
        if source["state"] != "SYNC":
            return
        sha = source["sha"]
        if sha != self.last:
            self.last, self.attempts, self.retry_at = sha, 0, 0
        if self.attempts >= 3 or time.monotonic() < self.retry_at:
            return
        self.attempts += 1
        self.started = int(time.time())
        self.logfile.write_text(f"→ {self.repo}  {self.branch}  {sha}\n")
        self.stage("checkout")
        log("START", self.repo, self.branch, sha, "attempt", self.attempts)
        try:
            self.build(sha)
        except Exception as exc:
            self.append(f"\nFAIL  {exc}\n")
            self.stage(read(self.result).get("stage", "checkout"), "FAIL")
            log("FAIL", sha, exc)
            self.retry_at = time.monotonic() + 300
        else:
            self.append("\nPASS  " + sha + "\n")
            self.stage("done", "PASS")
            log("PASS", sha)
            self.retry_at = float("inf")

    def status(self):
        source = self.snapshot()
        result = read(self.result)
        state = source["state"]
        if state == "SYNC":
            current = result["sha"] == source["sha"] and result.get("request", "") == self.request
            state = result["state"] if current else "PENDING"
        return dict(repo=self.repo, branch=self.branch, state=state, source=source, result=result)


REGISTRY = Path("/registry/projects.json")


def projects(path=REGISTRY):
    if path.exists():
        return json.loads(path.read_text())
    if os.getenv("REPO", "OWNER/REPO") not in ("", "OWNER/REPO"):
        return [dict(repo=os.environ["REPO"], branch=os.getenv("BRANCH", "main"))]
    return []


def from_project(project):
    env = dict(os.environ)
    for key in ("repo", "branch", "targets", "strict", "mathlib_cache", "poll_seconds", "request"):
        if key in project:
            env[key.upper()] = str(project[key])
    return Harbor(env)


class Scheduler:
    """Single worker per role. Re-read the registry between jobs for fairness."""

    def __init__(self, role):
        self.role = role
        self.active = {}
        self.queue = []

    def tick(self, entries):
        enabled = {p["repo"] + ":" + p["branch"]: p for p in entries if not p.get("paused")}
        self.queue = [key for key in self.queue if key in enabled]
        self.active = {k: v for k, v in self.active.items() if k in enabled}
        for key, project in enabled.items():
            if key not in self.active or self.active[key][0] != project:
                self.active[key] = (project, from_project(project), 0)
                if key not in self.queue:
                    self.queue.append(key)
        for _ in range(len(self.queue)):
            key = self.queue.pop(0)
            self.queue.append(key)
            project, worker, due = self.active[key]
            if self.role == "sync":
                if time.monotonic() < due:
                    continue
                try:
                    worker.sync_once()
                finally:
                    self.active[key] = (project, worker, time.monotonic() + worker.interval)
                return True
            before = (worker.last, worker.attempts)
            worker.verify_once()
            if before != (worker.last, worker.attempts):
                return True
        return False


def serve(role):
    scheduler = Scheduler(role)
    log("Starting", role)
    while True:
        try:
            if scheduler.tick(projects()):
                continue
        except Exception as exc:
            log(role, "ERROR", exc)
        time.sleep(2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=["sync", "verify", "status"])
    args = parser.parse_args()
    if args.role == "status":
        results = [from_project(p).status() | {"paused": p.get("paused", False)}
                   for p in projects()]
        print(json.dumps(results[0] if len(results) == 1 else results, indent=2))
        raise SystemExit(0 if results and all(s["state"] == "PASS" and not s["paused"]
                                             for s in results) else 1)
    serve(args.role)
