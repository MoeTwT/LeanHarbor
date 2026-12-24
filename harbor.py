"""LeanHarbor monitors the tip of one trusted GitHub branch."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess as sp
import time


def log(*args):
    print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), *args, flush=True)


def run(*command, cwd=None, capture=False, timeout=180):
    with sp.Popen(command, cwd=cwd, text=True, start_new_session=True,
                  stdout=sp.PIPE if capture else None) as proc:
        try:
            out, _ = proc.communicate(timeout=timeout)
        except sp.TimeoutExpired:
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
        return json.loads(path.read_text())
    except FileNotFoundError:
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


class Harbor:
    def __init__(self, env, mirror_root=Path("/mirror"), data_root=Path("/data")):
        self.repo = env.get("REPO", "")
        self.branch = env.get("BRANCH", "main")
        if (self.repo == "OWNER/REPO"
                or not re.fullmatch(r"[\w-]+/[\w.-]+", self.repo, re.ASCII)
                or self.repo.split("/")[1] in (".", "..")):
            raise ValueError("Set REPO to a GitHub owner/repository in .env or docker-compose.yml")
        run("git", "check-ref-format", "refs/heads/" + self.branch)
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
        ident = hashlib.sha256(f"{self.repo}:{self.branch}".encode()).hexdigest()[:20]
        self.mirror = mirror_root / ident
        self.source = mirror_root / f"{ident}.json"
        self.work = data_root / ident
        self.result = data_root / f"{ident}.json"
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
        try:
            run("git", "init", "--quiet", "--bare", str(self.mirror))
            run("git", "-c", "credential.helper=" + helper, "fetch", "--quiet",
                "--no-tags", "--depth=1", f"https://github.com/{self.repo}.git",
                f"+refs/heads/{self.branch}:refs/heads/latest", cwd=self.mirror, timeout=900)
            sha = run("git", "rev-parse", "--verify", "refs/heads/latest",
                      cwd=self.mirror, capture=True)
        except Exception:
            record(self.source, "ERROR")
            raise
        record(self.source, "SYNC", sha)
        log("SYNC", self.repo, self.branch, sha)

    def checkout(self, sha):
        run("git", "init", "--quiet", str(self.work))
        run("git", "fetch", "--quiet", "--no-tags", "--depth=1", self.mirror.as_uri(),
            "refs/heads/latest", cwd=self.work, timeout=600)
        if run("git", "rev-parse", "FETCH_HEAD", cwd=self.work, capture=True) != sha:
            raise RuntimeError("Branch moved during checkout")
        run("git", "checkout", "--quiet", "--detach", "--force", sha, cwd=self.work)
        run("git", "clean", "-ffdxq", "-e", "/.lake/", cwd=self.work)
        if not (self.work / "lean-toolchain").is_file():
            raise RuntimeError("Missing lean-toolchain at repository root")
        if not any((self.work / f"lakefile.{ext}").is_file() for ext in ("toml", "lean")):
            raise RuntimeError("Missing lakefile.toml or lakefile.lean at repository root")

    def build(self, sha):
        self.checkout(sha)
        deadline = time.monotonic() + self.timeout

        def check(*cmd):
            log("$", shlex.join(cmd))
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Build deadline exceeded")
            run(*cmd, cwd=self.work, timeout=remaining)

        check("lean", "--version")
        fetch_mathlib(self.work, self.cache, check)
        if not self.targets:
            check("lake", "check-build")
        flags = ["--wfail"] if self.strict else []
        check("lake", *flags, "build", *self.targets)

    def snapshot(self):
        source = read(self.source)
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
        record(self.result, "RUNNING", sha, attempt=self.attempts)
        log("START", self.repo, self.branch, sha, "attempt", self.attempts)
        try:
            self.build(sha)
        except Exception as exc:
            record(self.result, "FAIL", sha, attempt=self.attempts)
            log("FAIL", sha, exc)
            self.retry_at = time.monotonic() + 300
        else:
            record(self.result, "PASS", sha, attempt=self.attempts)
            log("PASS", sha)
            self.retry_at = float("inf")

    def status(self):
        source = self.snapshot()
        result = read(self.result)
        state = source["state"]
        if state == "SYNC":
            state = result["state"] if result["sha"] == source["sha"] else "PENDING"
        return dict(repo=self.repo, branch=self.branch, state=state, source=source, result=result)

    def serve(self, role):
        if role == "verify":
            record(self.result, "WAIT")
        log(role, self.repo, self.branch)
        while True:
            try:
                if role == "sync":
                    self.sync_once()
                else:
                    self.verify_once()
            except Exception as exc:
                log(role, "ERROR", exc)
            time.sleep(self.interval if role == "sync" else 15)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=["sync", "verify", "status"])
    args = parser.parse_args()
    try:
        harbor = Harbor(os.environ)
    except (ValueError, sp.CalledProcessError) as error:
        parser.error(str(error))
    if args.role == "status":
        status = harbor.status()
        print(json.dumps(status, indent=2))
        raise SystemExit(0 if status["state"] == "PASS" else 1)
    harbor.serve(args.role)
