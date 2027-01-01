"""LeanHarbor verifies trusted GitHub branches."""

import argparse
import codecs
import copy
from contextlib import contextmanager, ExitStack
import errno
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import shlex
import signal
import sqlite3
import subprocess as sp
import tempfile
import threading
import time

import audit
import baseline_revisions
import intake
import verification_records
import work_cache
import evidence
import scheduling
import resources
import checks
import credentials
import failure
import proof_guard
import versions
from warning_policy import WarningScan
from replay_stats import container_memory
from journal import Journal
from lake_sources import path_packages
from lean_diagnostics import diagnostics as parse_lean_log
from transfer import Transfer


LIMIT_RANGES = {
    "timeout_seconds": (60, 604800),
    "lean_num_threads": (1, 64),
    "replay_threads": (1, 64),
    "replay_timeout_seconds": (60, 604800),
    "replay_warn_seconds": (10, 86400),
}


VERIFY_MODES = ("inherit", "quick", "daily", "full", "paper")
QUEUE_POLICIES = ("all", "latest", "hybrid", "manual")


def parse_targets(value):
    if not isinstance(value, str) or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid Lake targets")
    targets = shlex.split(value)
    if any(not t or t.startswith("-") for t in targets):
        raise ValueError("TARGETS accepts Lake targets only")
    return targets


def validate_commit_target(targets, sha):
    # A qualified Lake target remains available even for a hash-like name.
    if len(targets) == 1 and re.fullmatch(r"[0-9a-fA-F]{7,40}", targets[0]) and sha.lower().startswith(targets[0].lower()):
        raise ValueError("Lake target matches the commit SHA. Clear targets for the default build or qualify the target.")


def valid_duration(value):
    return type(value) is int and 60 <= value <= 604800


def log(*args):
    print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), *args, flush=True)


def stream(proc, timeout, output, terminal=None, transfer=None, live_deadline=None):
    """Drain both output streams even for progress updates without a newline."""
    deadline = time.monotonic() + timeout
    def remaining_time():
        nonlocal deadline, timeout
        if live_deadline:
            updated = live_deadline(deadline)
            timeout += updated - deadline
            deadline = updated
        return deadline - time.monotonic()

    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    with selectors.DefaultSelector() as selector:
        source = terminal if terminal is not None else proc.stdout.fileno()
        selector.register(source, selectors.EVENT_READ)
        while True:
            remaining = remaining_time()
            if remaining <= 0:
                raise sp.TimeoutExpired(proc.args, timeout)
            if not selector.select(min(remaining, 1) if transfer or live_deadline else remaining):
                if transfer:
                    transfer.tick()
                continue
            try:
                chunk = os.read(source, 16384)
            except OSError as exc:
                # Linux signals EOF with EIO after the last PTY slave closes.
                if terminal is None or exc.errno != errno.EIO:
                    raise
                chunk = b""
            text = decoder.decode(chunk, final=not chunk)
            if transfer:
                transfer.feed(text)
            output(text)
            if not chunk:
                break
    # A silent child may close stdout before exit. Continue polling for changes.
    while True:
        remaining = remaining_time()
        try:
            proc.wait(timeout=max(0, min(1, remaining) if transfer or live_deadline else remaining))
            break
        except sp.TimeoutExpired:
            if remaining_time() <= 0:
                raise sp.TimeoutExpired(proc.args, timeout) from None
            if transfer:
                transfer.tick()


def run(*command, cwd=None, capture=False, timeout=180, output=None, transfer=None, threads=None, live_deadline=None):
    with ExitStack() as stack:
        master = slave = None
        env = dict(os.environ, LEAN_NUM_THREADS=str(threads)) if threads else None
        if command[:3] == ("lake", "update", "mathlib"):
            env = dict(env or os.environ, MATHLIB_NO_CACHE_ON_UPDATE="1")
        if transfer and transfer.kind in ("lean", "replay"):
            # Elan hides byte counts on pipes. Line-buffer verbose leanchecker
            # output too so module names reach the log even if it crashes.
            try:
                master, slave = os.openpty()
            except OSError:
                pass  # No devpts: preserve the download and show unknown totals.
            else:
                stack.callback(os.close, master)
                env = dict(env or os.environ, TERM="xterm")
        try:
            proc = stack.enter_context(sp.Popen(
                command, cwd=cwd, text=True, start_new_session=True, env=env,
                stderr=sp.STDOUT if output else None,
                stdout=slave if slave is not None else (sp.PIPE if capture or output else None)))
        finally:
            if slave is not None:
                os.close(slave)
        try:
            if transfer and transfer.kind in ("audit", "replay"):
                transfer.attach(proc.pid)
            if output:
                chunks = []

                def emit(text):
                    if capture:
                        chunks.append(text)
                    output(text)

                stream(proc, timeout, emit, master, transfer, live_deadline)
                out = "".join(chunks)
            else:
                out, _ = proc.communicate(timeout=timeout)
        except BaseException:
            # A parent can exit while a grandchild still holds the output pipe.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise
        if proc.returncode:
            raise sp.CalledProcessError(proc.returncode, command)
        return out.strip() if capture else None


def record(path, state, sha=None, **details):
    """Publish a complete snapshot to readers on the shared volume."""
    tmp = path.with_suffix(".tmp")
    data = dict(state=state, sha=sha, timestamp=int(time.time()), **details)
    payload = json.dumps(data)
    # Never let optional folding hints displace live status from read()'s window.
    if len(payload) >= 65536 and (data.get("execution") or {}).get("dependency_warning_files"):
        data["execution"] = dict(data["execution"])
        del data["execution"]["dependency_warning_files"]
        payload = json.dumps(data)
    tmp.write_text(payload + "\n")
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
        digest = env.get("LEANHARBOR_IMAGE_DIGEST", "")
        self.image_digest = digest if re.fullmatch("sha256:[a-f0-9]{64}", digest) else None
        self.repo = env.get("REPO", "")
        self.branch = env.get("BRANCH", "main")
        if (self.repo == "OWNER/REPO"
                or not re.fullmatch(r"[\w-]+/[\w.-]+", self.repo, re.ASCII)
                or self.repo.split("/")[1] in (".", "..")):
            raise ValueError("Set REPO to a GitHub owner/repository in .env or docker-compose.yml")
        check_branch(self.branch)
        self.interval = int(env.get("POLL_SECONDS", "300"))
        self.timeout = int(env.get("TIMEOUT_SECONDS", "7200"))
        threads = int(env["LEAN_NUM_THREADS"]) if env.get("LEAN_NUM_THREADS") else None
        self.limits = dict(
            timeout_seconds=self.timeout,
            lean_num_threads=threads,
            replay_threads=int(env["REPLAY_THREADS"]) if env.get("REPLAY_THREADS") else threads,
            replay_timeout_seconds=int(env["REPLAY_TIMEOUT_SECONDS"]) if env.get("REPLAY_TIMEOUT_SECONDS") else None,
            replay_warn_seconds=int(env.get("REPLAY_WARN_SECONDS") or 300),
        )
        self.audit_batch_size = env.get("AUDIT_BATCH_SIZE", "auto")
        self.default_limits = self.limits.copy()
        self.schedule_settings = scheduling.normalize({})
        self._last_wait = None
        self.checkpoint_mode = "off"
        self.execution = self.recovered_from = self._stage_name = None
        self.timing = None
        self.cache = env.get("MATHLIB_CACHE", "auto")
        strict = env.get("STRICT", "yes")
        if self.interval < 60 or self.timeout <= 0:
            raise ValueError("POLL_SECONDS must be >= 60 and TIMEOUT_SECONDS must be positive")
        if strict not in ("yes", "no") or self.cache not in ("auto", "yes", "no"):
            raise ValueError("Expected STRICT=yes|no and MATHLIB_CACHE=auto|yes|no")
        self.strict = strict == "yes"
        self.warning_policy = env.get("WARNING_POLICY", "project")
        if self.warning_policy not in ("project", "all"):
            raise ValueError("Expected warning_policy project or all")
        self.checks = checks.parse(env.get("CHECKS", ""))
        self.targets = parse_targets(env.get("TARGETS", ""))
        self.verify_mode = env.get("VERIFY_MODE", "inherit")
        self.queue_policy = env.get("QUEUE_POLICY", "all")
        if self.verify_mode not in VERIFY_MODES or self.queue_policy not in QUEUE_POLICIES:
            raise ValueError("Invalid verification mode or queue policy")
        if env.get("FAIL_FAST", "yes") not in ("yes", "no"):
            raise ValueError("Expected FAIL_FAST=yes|no")
        self.fail_fast = env.get("FAIL_FAST", "yes") == "yes"
        self.request = env.get("REQUEST", "")
        ident = hashlib.sha256(f"{self.repo}:{self.branch}".encode()).hexdigest()[:20]
        self.mirror = mirror_root / ident
        self.source = mirror_root / f"{ident}.json"
        self.ident = ident
        self.work = self.work_path(data_root, self.targets)
        reports = Path(env.get("REPORT_ROOT", data_root))
        self.result = reports / f"{ident}.json"
        self.logfile = reports / f"{ident}.log"
        self.last = None
        self.attempts = 0
        self.journal = Journal(env.get("JOURNAL_ROOT", env.get("REPORT_ROOT", mirror_root)))
        self.checker = env.get("LEANCHECKER", "auto")
        if self.checker not in ("auto", "yes", "no"):
            raise ValueError("Expected LEANCHECKER=auto|yes|no")
        self.run_id = None
        self.failure = None
        self.first_error = None
        self.dependencies_info = None
        self.upgrade_path = reports / f"{ident}.upgrade.json"
        self.upgrade_target = None
        self.version_policy = env.get("VERSION_POLICY", "pinned")
        if self.version_policy not in ("pinned", "stable", "preview"):
            raise ValueError("Expected VERSION_POLICY=pinned|stable|preview")

        self.proof_settings = proof_guard.settings({})
        self.proof_baseline = None
        self.job_options = self.resolve_options()
        self.job_snapshot = self.retry_from = self.registry_entry = None

    def work_path(self, root, targets):
        # Never mix .olean files for different target sets.
        if not targets:
            return root / self.ident
        suffix = hashlib.sha256(json.dumps(targets).encode()).hexdigest()[:12]
        return root / f"{self.ident}-{suffix}"

    def resolve_options(self, options=None):
        """Resolve one-off choices without mutating the long-lived worker."""
        options = options or {}
        mode = options.get("mode", "inherit")
        if mode not in VERIFY_MODES:
            raise ValueError("Invalid verification mode")
        if mode == "inherit":
            mode = self.verify_mode
        fast = options.get("fail_fast", self.fail_fast)
        if type(fast) is not bool:
            raise ValueError("fail_fast must be a boolean")
        targets = parse_targets(options.get("targets", "")) or self.targets
        strict, checker = self.strict, self.checker
        if mode == "quick":
            strict, checker = False, "no"
        elif mode == "daily":
            checker = "no"
        elif mode in ("full", "paper"):
            strict, checker = True, "yes"
        return dict(mode=mode, targets=shlex.join(targets), fail_fast=fast,
                    strict=strict, leanchecker=checker)

    def freeze_job(self, sha, options=None, *, origin="automatic"):
        resolved = self.resolve_options(options)
        validate_commit_target(parse_targets(resolved["targets"]), sha)
        return verification_records.freeze(self, sha, resolved, origin)

    @contextmanager
    def current_project(self):
        """Linearize a short admission/claim against registry edits, never hold the lock for Git or Lake."""
        if self.registry_entry is None:
            yield True  # A standalone worker configured directly, without the registry.
            return
        with baseline_revisions.registry_lock(REGISTRY, exclusive=False):
            current = next((p for p in projects(REGISTRY) if intake.trusted_project(p)
                            and (p["repo"], p["branch"]) == (self.repo, self.branch)), None)
            if not current or current.get("paused") or current != self.registry_entry:
                yield False
                return
            baseline_revisions.read(current, REGISTRY)
            yield True

    def apply_job_snapshot(self, snapshot):
        """Called inside claim, before the attempt and its effective limits are persisted."""
        if snapshot is None:
            return  # Legacy work stays identifiable by the missing admission record.
        commands = verification_records.validate(self, snapshot)
        options = snapshot["options"]
        validate_commit_target(parse_targets(options["targets"]), snapshot["sha"])
        # Scheduling, current cgroup and operator limits may reduce resources.
        # They must never replace the checks or expand a frozen budget.
        if not hasattr(self, "resource_plan"):
            # Direct claims during recovery may precede the scheduler's first admission.
            self._plan_resources()
        requested = snapshot["limits"]
        for key in ("timeout_seconds", "replay_timeout_seconds", "lean_num_threads", "replay_threads"):
            if requested[key] is not None:
                self.limits[key] = min(requested[key], self.limits[key] or requested[key])
        self.resource_plan.update(build_threads=self.limits["lean_num_threads"],
                                  replay_threads=self.limits["replay_threads"])
        self.resource_plan["tightened"] = [k for k, value in requested.items()
                                           if value is not None and self.limits[k] is not None
                                           and self.limits[k] < value]
        self.timeout = self.limits["timeout_seconds"]
        self.proof_settings, self.proof_baseline = snapshot["policy"], snapshot["baseline"]
        self.checks, self.cache = commands, snapshot["mathlib_cache"]
        self.warning_policy, self.checkpoint_mode = snapshot["warning_policy"], snapshot["checkpoint_mode"]

    def sync_once(self):
        with self.current_project() as current:
            if not current:
                return
        requests = self.journal.requested(self.ident)
        errors = []

        def diagnostic(text):
            errors[:] = [("".join(errors) + text)[-2048:]]

        try:
            run("git", "init", "--quiet", "--bare", str(self.mirror))
            # Upgrade existing shallow mirrors so intermediate commits are reachable.
            deepen = ["--unshallow"] if (self.mirror / "shallow").exists() else []
            key = getattr(self, "credential_key", "")
            helper = credentials.helper(self.repo, key) if key or not getattr(self, "no_legacy", False) else ""
            run("git", "-c", "credential.helper=", "-c", "credential.useHttpPath=true",
                "-c", "credential.helper=" + helper, "fetch", "--quiet",
                "--no-tags", *deepen, f"https://github.com/{self.repo}.git",
                f"+refs/heads/{self.branch}:refs/heads/latest", cwd=self.mirror, timeout=900, output=diagnostic)
            sha = run("git", "rev-parse", "--verify", "refs/heads/latest",
                      cwd=self.mirror, capture=True)
            if not self.publish(sha, requests):
                return  # Configuration changed during fetch. Let the next tick resync.
        except Exception as exc:
            message = "".join(errors).strip() or str(exc)
            self.journal.reject([row["seq"] for row in requests], message)
            record(self.source, "ERROR", request=self.request, message=message)
            log("SYNC ERROR", message)
            raise
        info = read(self.source).get("version_info") or {}
        if info.get("sha") != sha or not info.get("lean"):
            info = versions.inspect_project(self.mirror, sha)
        record(self.source, "SYNC", sha, request=self.request, version_info=info)
        log("SYNC", self.repo, self.branch, sha)

    def publish(self, sha, requests):
        previous = self.journal.tip(self.ident)

        def ancestor(commit):
            # Never accept a caller-supplied object outside this tracked branch.
            return sp.run(["git", "merge-base", "--is-ancestor", commit, sha],
                          cwd=self.mirror, stderr=sp.DEVNULL, timeout=60).returncode == 0

        commits = []
        if not previous:
            commits = [sha]
        elif previous["sha"] != sha:
            old = previous["sha"]
            if ancestor(old):
                commits = run("git", "rev-list", "--reverse", "--topo-order", old + ".." + sha,
                              cwd=self.mirror, capture=True).splitlines()
            else:
                log("Branch rewritten, checking the new head", self.repo, self.branch)
                commits = [sha]
        elif previous["generation"] != self.request:
            commits = [sha]

        accepted, rejected = [], []
        for ticket in requests:
            if ancestor(ticket["sha"]):
                accepted.append(ticket)
            else:
                rejected.append(ticket["seq"])
        self.journal.reject(rejected, "Commit is not reachable from the configured branch")
        pin_trial = self.queue_policy == "manual" and self.version_policy != "pinned" and bool(commits)
        if self.queue_policy == "manual":
            commits = []
        elif self.queue_policy == "latest":
            commits = [c for c in commits if c == sha]
        pins = set(commits) | {row["sha"] for row in accepted}
        if pin_trial:
            pins.add(sha)
        if pins:
            # Anchor queued objects across force pushes and Git garbage collection.
            refs = "".join(f"update refs/leanharbor/{c} {c}\n" for c in pins)
            sp.run(["git", "update-ref", "--stdin"], input=refs, text=True, check=True,
                   cwd=self.mirror, timeout=180)

        def subject(commit):
            return run("git", "show", "-s", "--format=%s", commit,
                       cwd=self.mirror, capture=True)[:300]

        automatic = [(c, subject(c)) for c in commits]
        manual = [(subject(row["sha"]), row["seq"]) for row in accepted]
        with self.current_project() as current:
            if not current:
                return False
            self.journal.publish(self.ident, sha, self.request, automatic, manual,
                                 policy=self.queue_policy, snapshot=self.freeze_job)
        return True

    def check_cancelled(self, deadline=None):
        if self.run_id and self.journal.cancelled(self.run_id):
            raise audit.Cancelled("Cancelled by user")
        return deadline

    def checkout(self, sha):
        output = self.append if self.logfile.exists() else None

        def git(*args, **kwargs):
            self.check_cancelled()
            return run("git", *args, output=output, live_deadline=self.check_cancelled, **kwargs)

        git("init", "--quiet", str(self.work))
        git("fetch", "--quiet", "--no-tags", "--depth=1", self.mirror.as_uri(),
            "refs/leanharbor/" + sha, cwd=self.work, timeout=600)
        if run("git", "rev-parse", "FETCH_HEAD", cwd=self.work, capture=True) != sha:
            raise RuntimeError("Wrong commit fetched from mirror")
        git("checkout", "--quiet", "--detach", "--force", sha, cwd=self.work)
        protected = self.job_options["mode"] != "quick" and proof_guard.enforced(self.proof_settings)
        packages = path_packages(self.work)
        # Invalidate the whole local dependency graph if a package tree or the
        # root toolchain/config changed. Never exempt arbitrary nested .lake dirs.
        marker = self.work / ".git/leanharbor-path-inputs"
        keep = ["-e", "/.lake/"]
        key = ""
        if packages and not protected:
            paths = [p.relative_to(self.work).as_posix() for p in packages]
            trees = run("git", "--literal-pathspecs", "ls-tree", "-z", "HEAD", "--", *paths,
                        cwd=self.work, capture=True)
            key = hashlib.sha256((cache_key(self.work) + trees).encode()).hexdigest()
            if marker.is_file() and marker.read_text() == key:
                for path in paths:
                    if re.fullmatch(r"[\w./ -]+", path):
                        keep.extend(["-e", f"/{path}/.lake/build/"])
        git("clean", "-ffdxq", *keep, cwd=self.work)
        marker.write_text(key)
        if protected:
            git("clean", "-ffdxq", "--", ".lake/build", cwd=self.work)
            if any(any((root / ".lake/build").rglob("*.olean")) for root in [self.work, *packages]):
                raise RuntimeError("Protected audits require a clean build without tracked .olean files")
        if not (self.work / "lean-toolchain").is_file():
            raise RuntimeError("Missing lean-toolchain at repository root")
        if not any((self.work / f"lakefile.{ext}").is_file() for ext in ("toml", "lean")):
            raise RuntimeError("Missing lakefile.toml or lakefile.lean at repository root")

    def append(self, text):
        if not text:
            return
        # Bound each repository's current log even for verbose builds.
        if self.logfile.stat().st_size > 2 * 1024 * 1024:
            raw = self.logfile.read_bytes()
            offset = len(raw) - 1024 * 1024
            if self.run_id and not self.upgrade_target and not self.first_error:
                # Only archive a header that is about to leave the retained window.
                # Parse the entire log so a context crossing the cut stays intact.
                first = next((d for d in parse_lean_log(raw.decode(errors="replace"))
                              if d["level"] == "error"), None)
                if first and first not in parse_lean_log(raw[offset:].decode(errors="replace")):
                    self.first_error = first
                self.journal.rotate_log(self.run_id, self.first_error)
            self.logfile.write_bytes(raw[offset:])
        with self.logfile.open("a") as out:
            out.write(text)
        print(text, end="", flush=True)

    def _advance(self, name):
        if self.execution is None:
            return
        now = time.monotonic()
        if self._stage_name:
            times = self.execution["stage_seconds"]
            key = self._stage_name
            times[key] = round(times.get(key, 0) + now - self._stage_started, 3)
        self._stage_name, self._stage_started = name, now

    def stage(self, name, state="RUNNING"):
        if not self.upgrade_target:
            self._advance(name)
            self.journal.stage(self.run_id, name, self.execution)
        self.progress(name, state)

    def progress(self, name, state="RUNNING", download=None, audit_progress=None):
        if self.upgrade_target:
            record(self.result, state, self.last, request=self.request, stage=name, target=self.upgrade_target,
                   started=self.started, finished=None, summary="", dependencies_info=self.dependencies_info)
            return
        record(self.result, state, self.last, request=self.request, stage=name, run_id=self.run_id,
               dependencies_info=self.dependencies_info,
               started=self.started, attempt=self.attempts, options=self.job_options,
               leanchecker=self.job_options["leanchecker"], download=download,
               audit_progress=audit_progress, replay_status=self.replay_status, limits=self.limits,
               timing=self.timing, execution=self.execution, failure=self.failure if state == "FAIL" else None)

    def capture_versions(self, sha):
        self.dependencies_info = versions.inspect_work(self.work) | {"sha": sha}
        if self.run_id and not self.upgrade_target:
            self.journal.dependencies(self.run_id, self.dependencies_info)
            self.journal.save_evidence(self.run_id, evidence.capture(self, self.work))

    def build(self, sha):
        options = self.job_options
        checker = options["leanchecker"]
        strict = options["strict"]
        targets = parse_targets(options["targets"])
        validate_commit_target(targets, sha)
        self.checkout(sha)
        started = time.monotonic()
        deadline = started + self.timeout
        if self.run_id and not self.upgrade_target:
            self.timing = dict(started=time.time(), revision=0, replay_started=None, rejected=False)
        last_poll = -1.0
        if self.upgrade_target:
            self.stage("prepare")
            versions.prepare(self.work, self.upgrade_target)
        else:
            self.capture_versions(sha)

        replay = audit_resources = batch_state = inspector_command = None
        build_scan = WarningScan(self.work, self.warning_policy, strict)
        strict_scan = WarningScan(self.work, self.warning_policy, strict, build_scan.files)
        last_warning_update = -1.0

        def publish_warnings(live=False):
            nonlocal last_warning_update
            if self.execution is None or self.upgrade_target:
                return
            now = time.monotonic()
            if live and now - last_warning_update < 1:
                return
            last_warning_update = now
            # The strict check may replay the same Lake output. Use the same
            # per-category high water marks as the final audit, never their sum.
            counts = dict(build_scan.summary)
            for key in ("project", "dependency", "unknown", "blocking"):
                counts[key] = max(counts[key], strict_scan.summary[key])
            self.execution["warnings"] = counts
            self.execution["dependency_warning_files"] = build_scan.files.foldable()
            if live:
                self.progress("build")

        def check(*cmd, stage=None, replay_modules=()):
            nonlocal replay, deadline, last_poll
            self.check_cancelled()
            if stage:
                step = stage
            elif cmd[0] == "lean":
                step = "toolchain"
            elif cmd[:3] == ("lake", "env", "leanchecker"):
                step = "replay"
            else:
                step = {"update": "update", "exe": "cache", "check-build": "targets", "env": "audit",
                        "--wfail": "strict", "--log-level=warning": "strict"}.get(cmd[1], "build")
            if self.timing and step == "replay":
                self.timing["replay_started"] = time.time()
            self.stage(step)
            self.append("\n$ " + shlex.join(cmd) + "\n")
            if stage:
                checks.validate_script(self.work, cmd)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                exc = TimeoutError("Build deadline exceeded")
                self.failure = failure.classify(step, exc, deadline="total")
                raise exc
            meter = None
            if step in ("toolchain", "cache"):
                meter = Transfer(step, lambda data: self.progress(step, download=data))
                meter.tick()
            elif step in ("audit", "strict"):
                meter = audit.AuditProgress(
                    step, lambda data: self.progress(step, audit_progress=(
                        dict(data, batches=batch_state) if batch_state and step == "audit" else data)), self.append,
                    warn_seconds=self.limits["replay_warn_seconds"])
            bound = "total"
            replay_start = None

            def adjust(previous):
                nonlocal deadline, last_poll, bound
                now = time.monotonic()
                if now - last_poll < 0.5 and now < previous:
                    return previous
                last_poll = now
                self.check_cancelled()
                change = read(REGISTRY.with_name(f"{self.ident}.deadline.json"))
                if (not isinstance(change, dict) or change.get("run_id") != self.run_id
                        or change.get("revision") != self.timing["revision"] + 1):
                    return previous
                total, cap = change.get("timeout_seconds"), change.get("replay_timeout_seconds")
                if not valid_duration(total) or (cap is not None and not valid_duration(cap)):
                    return previous
                end = started + total
                capped = replay_start is not None and cap is not None and replay_start + cap < end
                effective = replay_start + cap if capped else end
                rejected = effective - now < 5
                self.timing.update(revision=change["revision"], rejected=rejected)
                if rejected:
                    self.append("\n[Limits] Change rejected: less than five seconds remaining.\n")
                else:
                    deadline = end
                    bound = "replay" if capped else "total"
                    self.limits.update(timeout_seconds=total, replay_timeout_seconds=cap)
                    self.journal.update_limits(self.run_id, self.limits)
                    self.append(f"\n[Limits] Run {total}s | replay {cap or 'inherit'} | remaining {effective-now:.1f}s\n")
                    if replay_start is not None:
                        meter.replay.update(budget_seconds=round(effective-replay_start, 2), deadline=bound)
                if step in ("audit", "strict", "replay"):
                    meter.tick(force=True)
                else:
                    self.progress(step, download=read(self.result).get("download"))
                return previous if rejected else effective

            live = adjust if self.timing and not self.upgrade_target else None

            def invoke(budget, threads):
                nonlocal audit_resources
                # Capture evidence here, before run_audit turns exceptions into text.
                before = failure.oom_counter()
                replay_output = ""
                rejected = False

                def observe(text):
                    nonlocal rejected, replay_output
                    self.append(text)
                    if step == "build":
                        build_scan.feed(text)
                        if build_scan.sources is not None:
                            publish_warnings(live=True)
                    elif step == "strict":
                        strict_scan.feed(text)
                    data = replay_output + text
                    replay_output = data[-16384:]
                    if step == "replay" and not rejected:
                        rejected = bool(failure.REJECTION.search(data))

                try:
                    return run(*cmd, cwd=self.work, timeout=budget,
                               output=observe if step in ("audit", "build", "strict", "replay") else self.append,
                               transfer=meter, threads=threads, live_deadline=live)
                except (sp.SubprocessError, OSError) as exc:
                    delta = failure.oom_delta(before, failure.oom_counter())
                    has_error = False
                    if step == "build":
                        has_error = bool(self.first_error and self.first_error.get("file")) or any(
                            d["file"] and d["level"] == "error" for d in parse_lean_log(self.logfile.read_text(errors="replace")))
                    self.failure = failure.classify(step, exc, delta=delta, deadline=bound,
                                                    lean_error=has_error, rejected=rejected,
                                                    output=replay_output, resources=getattr(meter, "last_live", None))
                    if "requested_bytes" in self.failure and step != "replay":
                        hint = {
                            "memory_mapping": "File mapping failed. Check vm.max_map_count and available memory.",
                            "mapping_limit": "File mapping failed. Sampled mappings reached vm.max_map_count.",
                            "memory_allocation": "Memory allocation failed. Check host and container limits.",
                        }[self.failure["kind"]]
                        if (step == "audit" and meter.phase == "loading" and
                                self.failure["kind"] in ("memory_mapping", "mapping_limit")
                                and self.failure["exit_code"] == 1 and not delta):
                            raise audit.MappingFailure(f"{hint} Requested {self.failure['requested_bytes']} bytes.") from exc
                        raise RuntimeError(f"{hint} Requested {self.failure['requested_bytes']} bytes.") from exc
                    raise
                finally:
                    if step == "audit":
                        audit_resources = meter.last_live
                    elif step in ("build", "strict"):
                        (build_scan if step == "build" else strict_scan).finish()
                        publish_warnings()

            if step != "replay":
                return invoke(remaining, self.limits["lean_num_threads"])

            replay_start = time.monotonic()
            threads = self.limits["replay_threads"]
            limit = self.limits["replay_timeout_seconds"]
            budget = min(remaining, limit) if limit else remaining
            bound = "replay" if budget < remaining else "total"
            meter = audit.AuditProgress(
                step, lambda data: self.progress(step, audit_progress=data), self.append,
                warn_seconds=self.limits["replay_warn_seconds"], modules=replay_modules,
                toolchain=self.dependencies_info.get("lean"), budget=round(budget, 2), deadline=bound)
            self.append(f"[Replay] Lean threads {threads or 'auto'} | budget {budget:.1f}s ({bound})\n")
            code, timed_out = None, False
            try:
                invoke(budget, threads)
                code = 0
            except sp.TimeoutExpired:
                timed_out = True
                self.append(f"\n[Replay] Timeout ({bound} deadline)\n")
                message = ("Replay timeout reached. Increase or clear Replay timeout."
                           if bound == "replay" else "Run timeout reached during replay. Increase Run timeout.")
                raise RuntimeError(f"{message} ({meter.replay['budget_seconds']:.1f}s){meter.module_summary()}") from None
            except sp.CalledProcessError as exc:
                code = exc.returncode
                raise
            finally:
                replay = meter.finish(code, timed_out)

        check("lean", "--version")
        if self.upgrade_target:
            check("lake", "update", "mathlib")
            versions.check_prepared(self.work, self.upgrade_target)
            self.capture_versions(sha)
        fetch_mathlib(self.work, self.cache, check)
        if not targets:
            check("lake", "check-build")
        # Build first so warning-only failures (in particular sorry) still have
        # current .olean files available for the declaration report.
        check("lake", "build", *targets)
        if self.execution is not None:
            self.execution["build_passed"] = True
        # Lake can create a manifest even if the repository did not ship one.
        self.capture_versions(sha)
        if self.upgrade_target:
            versions.check_prepared(self.work, self.upgrade_target)
        if options["mode"] == "quick":
            self.append("[Quick] Build only. No declaration audit, replay, strict or custom checks.\n")
            return
        self.stage("audit")
        self.append("\n[Audit] Looking for compiled project modules\n")

        def evaluate_policy(report):
            self.check_cancelled()
            policy = proof_guard.evaluate(self.work, report, self.proof_settings, self.proof_baseline)
            fingerprints = report.get("fingerprints")
            if fingerprints:
                self.append(f"[Audit] Fingerprints: types {fingerprints['types']}/{report['theorem_count']}"
                            f" | proofs {fingerprints['proofs']}/{report['theorem_count']}\n")
            coverage = policy["coverage"]
            self.append(f"[Audit] Coverage: {coverage['audited_count']}/{coverage['source_count']} sources"
                        f" | proof policy violations: {len(policy['violations'])}\n")
            return policy

        def progress(state):
            nonlocal batch_state
            if state["retries"] > (batch_state or {}).get("retries", 0):
                self.append("[Audit] Import mapping failed. Retrying the same modules in smaller batches.\n")
                self.failure = None
            batch_state = state
            self.append(f"[Audit] Batch {state['completed'] + 1}/{state['total']} | "
                        f"modules completed {state['modules_completed']}/{state['modules_total']}\n")

        def inspect(helper, source, result, module_count):
            nonlocal inspector_command
            if inspector_command:
                return check(*inspector_command, str(source), str(result))
            plan = self.resource_plan
            limit = plan["max_map_count"]
            # The same source and complete module list are used in both modes.
            # Only preparation can fall back. Never retry a failed native verdict.
            if module_count >= 512 and (limit is None or limit <= 131072):
                plan["inspector"] = "compiling"
                self.append("[Resources] Compiling the inspector to reduce mapped imports.\n")
                try:
                    command = audit.compile_inspector(check, helper)
                except sp.CalledProcessError as exc:
                    if exc.returncode != 1 or (self.failure or {}).get("signal"):
                        raise
                    self.append("[Resources] Native preparation unavailable. Running the full interpreter audit.\n")
                    self.failure = None
                else:
                    plan["inspector"] = "native"
                    inspector_command = command
                    return check(*command, str(source), str(result))
            plan["inspector"] = "interpreted"
            inspector_command = ("lake", "env", "lean", "--run", str(helper))
            return check(*inspector_command, str(source), str(result))

        hooks = {}
        if self.execution and self.execution["checkpoint_mode"] == "reuse":
            from checkpoints import Checkpoints

            self.append("[Checkpoint] Inspecting toolchain, project and dependency inputs\n")
            next_notice = time.monotonic() + 20

            def guard():
                nonlocal next_notice
                self.check_cancelled()
                if time.monotonic() >= next_notice:
                    self.append("[Checkpoint] Checking inputs and persisted results\n")
                    next_notice = time.monotonic() + 20
                if time.monotonic() >= deadline:
                    raise TimeoutError("Build deadline exceeded during checkpoint validation")

            def checkpoint_event(action, phase, source):
                suffix = "" if action == "saved" else f": {source}"
                self.append(f"[Checkpoint] {phase} {action}{suffix}\n")
                if action == "reused":
                    self.execution["reused"].append(phase)
                    self.execution["resumed_from" if phase == "audit" else "replay_from"] = source
                elif action == "saved":
                    self.execution["checkpoints"].append(phase)
                self.journal.stage(self.run_id, self._stage_name, self.execution)
                self.progress(self._stage_name)

            context = dict(version=versions.VERSION, options=options, limits=self.limits.copy(),
                           settings=self.proof_settings, baseline=self.proof_baseline,
                           checks=self.checks, mathlib_cache=self.cache)
            hooks = dict(checkpoint=Checkpoints(self.work, project=self.ident, sha=sha, run_id=self.run_id,
                                                context=context, check=guard), on_checkpoint=checkpoint_event)

        if getattr(self, "resource_plan", None):
            plan = self.resource_plan
            size = resources.audit_batch_size(plan, self.audit_batch_size)
            plan["audit_batch_size"] = size
            hooks.update(inspector=inspect, batch_size=size, progress=progress,
                         compact=self.dependencies_info.get("lean") == "v4.37.1"
                         and (plan["max_map_count"] or 65530) <= 131072)
        try:
            self.audit = audit.run_audit(self.work, check, checker, fail_fast=strict and options["fail_fast"],
                                         watch=proof_guard.watch(self.proof_settings), policy_check=evaluate_policy, **hooks)
        except audit.Cancelled as exc:
            if exc.report is not None:
                self.audit = exc.report
                self.audit.update(options=options, limits=self.limits, leanchecker_mode=checker)
                self.replay_status = self.audit["leanchecker"]
                if audit_resources:
                    self.audit["resources"] = audit_resources
                if replay is not None:
                    self.audit["replay"] = replay
            raise
        report = self.audit
        if audit_resources:
            report["resources"] = audit_resources
        report["warnings"] = build_scan.summary
        report["options"] = options
        report["limits"] = self.limits
        report["toolchain"] = self.dependencies_info.get("lean")
        if report["toolchain"] == "v4.36.0" and report.get("leanchecker_exit_code") in (139, -11):
            hint = ("Lean 4.36.0 may hit the findOLean cache bug during multi-module replay. "
                    "Try a compatible newer Lean and Mathlib pair. See https://github.com/leanprover/lean4/pull/16320")
            report["errors"].append(hint)
            self.append(hint + "\n")
        if replay is not None:
            report["replay"] = replay
        self.replay_status = report["leanchecker"]
        report["leanchecker_mode"] = checker
        if self.checks:
            report["checks"] = [dict(command=shlex.join(argv), state="SKIP") for argv in self.checks]
        counts = (f"{report['theorem_count']} theorems, {report['unfinished_count']} unfinished"
                  if report.get("declarations_complete") else "declaration counts incomplete")
        self.append(f"Audit: {counts}, leanchecker={report['leanchecker']}\n")
        violations = report.get("policy", {}).get("violations", [])
        if violations:
            self.stage("audit")
            self.failure = dict(kind="policy", stage="audit", count=len(violations))
            raise RuntimeError("Proof policy: " + "; ".join(violations[:8]))
        if report["errors"]:
            if self.failure and self.failure.get("stage") == "replay" and "requested_bytes" in self.failure:
                report["errors"].insert(0, f"Replay allocation failed ({self.failure['requested_bytes']} bytes). "
                                        "Check system memory and vm.max_map_count.")
            if self.replay_status == "unavailable" and checker == "yes":
                self.stage("replay")
            raise RuntimeError("; ".join(report["errors"]))
        if strict and not report["ok"]:
            if report.get("stopped_early"):
                self.append("[Audit] Fast fail: unfinished declaration. Remaining checks skipped.\n")
            self.stage("audit")
            raise RuntimeError("Unfinished proof or definition (sorryAx)")
        if strict:
            warnings = report["warnings"]
            selective = self.warning_policy == "project" and warnings["dependency"] > 0
            # Never ignore a failed Lake process. When dependency warnings were
            # observed, recheck at normal error severity and enforce both streams.
            flag = "--log-level=warning" if selective else "--wfail"
            try:
                check("lake", flag, "build", *targets)
            finally:
                again = strict_scan.summary
                for key in ("project", "dependency", "unknown", "blocking"):
                    warnings[key] = max(warnings[key], again[key])
                self.append(f"[Strict] Policy {self.warning_policy} | project {warnings['project']} "
                            f"| dependency {warnings['dependency']} | unknown {warnings['unknown']} "
                            f"| blocking {warnings['blocking']}\n")
            if warnings["blocking"]:
                raise RuntimeError(f"Strict warning policy: {warnings['blocking']} blocking warnings")
        for index, argv in enumerate(self.checks):
            item = report["checks"][index]
            try:
                check(*argv, stage=f"checks:{index + 1}/{len(self.checks)}")
            except audit.Cancelled:
                item["state"] = "CANCELLED"
                raise
            except Exception:
                item["state"] = "FAIL"
                raise
            item["state"] = "PASS"

    def snapshot(self):
        source = read(self.source)
        if source.get("request", "") != self.request:
            return {"state": "WAIT", "sha": None}
        if source["state"] == "SYNC" and time.time() - source["timestamp"] > 2 * self.interval:
            source["state"] = "STALE"
        return source

    def admit(self):
        decision = scheduling.decide(self.schedule_settings)
        if not decision["allowed"]:
            # Publish the verifier's judgment only for blocked branches with work.
            # A short expiry covers a worker restart or another branch taking over.
            now = time.monotonic()
            if (not self.upgrade_target and
                    (not self._last_wait or self._last_wait[0] != decision["reason"]
                     or now - self._last_wait[1] >= 6)):
                self._last_wait = (decision["reason"], now)
                if self.journal.pending(self.ident):
                    record(self.result.with_suffix(".schedule.json"), "WAITING",
                           settings=self.schedule_settings, decision=decision)
            return None
        if self._last_wait and not self.upgrade_target:
            self.result.with_suffix(".schedule.json").unlink(missing_ok=True)
            self._last_wait = None
        self.limits = self.default_limits.copy()
        for key in ("lean_num_threads", "replay_threads"):
            if decision[key] is not None:
                self.limits[key] = decision[key]
        self._plan_resources()
        return decision

    def _plan_resources(self):
        self.resource_plan = resources.plan(self.limits)
        self.limits.update(lean_num_threads=self.resource_plan["build_threads"],
                           replay_threads=self.resource_plan["replay_threads"])

    def verify_once(self):
        # Paper checkouts must survive source resolution in journal.finish.
        with ExitStack() as stack:
            # Do not let the policy of a queued attempt leak into a later attempt or upgrade trial.
            for key in ("proof_settings", "proof_baseline", "checks", "cache", "warning_policy",
                        "checkpoint_mode", "timeout"):
                stack.callback(setattr, self, key, getattr(self, key))
            return self._verify_once(stack)

    def _verify_once(self, stack):
        source = self.snapshot()
        if source["state"] != "SYNC":
            return False
        decision = self.admit()
        if not decision:
            return False
        self.timing = None
        with self.current_project() as current:
            if not current:
                return False
            job = self.journal.claim(self, source["sha"])
        if not job:
            return False
        self.run_id, self.last, self.attempts = job
        sha = self.last
        self._stage_name = None
        mode = "off" if self.job_options["mode"] in ("quick", "paper") else self.checkpoint_mode
        self.execution = dict(checkpoint_mode=mode, recovered_from=self.recovered_from,
                              job_id=self.job_snapshot["job_id"] if self.job_snapshot else None,
                              retry_from=self.retry_from,
                              resumed_from=None, replay_from=None, reused=[], checkpoints=[],
                              stage_seconds={}, schedule=decision, resource_plan=self.resource_plan)
        self.audit = self.failure = None
        self.dependencies_info = None
        self.replay_status = None
        self.started = int(time.time())
        clock = time.monotonic()
        self.first_error = None
        with _snapshot_lock:
            self.logfile.write_text(f"→ {self.repo}  {self.branch}  {sha}\n")
            self.stage("checkout")
        log("START", self.repo, self.branch, sha, "attempt", self.attempts)
        original_work = self.work
        try:
            self.journal.save_evidence(self.run_id, evidence.capture(self))
            options = self.job_options
            plan = self.resource_plan
            self.append(f"[Resources] Build threads {plan['build_threads']} | replay threads {plan['replay_threads']}"
                        f" | available {plan['available_memory_bytes']} bytes | vm.max_map_count {plan['max_map_count']}"
                        f" | {', '.join(plan['reasons']) or 'within budget'}\n")
            self.append(f"[Run] Mode {options['mode']} | targets {options['targets'] or 'default'}"
                        f" | strict {options['strict']} | replay {options['leanchecker']}"
                        f" | fast fail {options['fail_fast']}\n")
            self.check_cancelled()
            if options["mode"] == "paper":
                self.work = Path(stack.enter_context(tempfile.TemporaryDirectory(
                    prefix="leanharbor-paper-", dir=original_work.parent)))
            elif (targets := parse_targets(options["targets"])) != self.targets:
                self.work = self.work_path(original_work.parent, targets)
            self.build(sha)
            self.check_cancelled()
        except audit.Cancelled as exc:
            state, summary = "CANCELLED", str(exc)
            step = read(self.result).get("stage", "checkout")
        except Exception as exc:
            state, summary = "FAIL", str(exc)
            step = read(self.result).get("stage", "checkout")
            if self.failure is None:
                self.failure = failure.classify(step, exc, audit=self.audit)
        else:
            state, summary, step = "PASS", "", "done"
        finally:
            run_root = self.work
            self.work = original_work
        self.append(f"\n{state}  {summary or sha}\n")
        self._advance(None)
        self.journal.stage(self.run_id, step, self.execution)
        elapsed = round((time.monotonic() - clock) * 1000)
        final = self.journal.finish(self.run_id, state, elapsed, self.logfile.read_text(errors="replace"),
                                    self.audit, summary, failure=self.failure,
                                    first_error=self.first_error, work_root=run_root)
        if final != state:
            self.append("\nCANCELLED  Cancelled by user\n")
        self.progress(step, final)
        log(final, sha, summary)
        return True

    def upgrade_once(self):
        """Test one compatible pair on a disposable checkout outside the commit queue."""
        if self.version_policy == "pinned":
            return False
        with self.current_project() as current:
            if not current:
                return False
        source = self.snapshot()
        info = source.get("version_info") or {}
        sha = source["sha"]
        if source["state"] != "SYNC" or not sha or info.get("sha") != sha:
            return False
        comparison = versions.describe(self.mirror.parent, info, self.version_policy)
        if comparison["status"] != "available":
            return False
        target = comparison["target"]
        previous = read(self.upgrade_path)
        if (previous["sha"], previous.get("target"), previous.get("request")) == (sha, target, self.request):
            return False
        trial = copy.copy(self)
        trial.job_options = trial.resolve_options()
        trial.result = self.upgrade_path
        trial.logfile = trial.result.with_suffix(".log")
        trial.upgrade_target = target
        trial.last = sha
        trial.execution = None
        if not trial.admit():
            return False
        trial.timing = None
        trial.run_id = trial.audit = trial.replay_status = trial.dependencies_info = trial.failure = None
        trial.first_error = None
        trial.started = int(time.time())
        trial.logfile.write_text(f"Trial {sha} → {target}\n")
        trial.stage("checkout")
        try:
            with tempfile.TemporaryDirectory(prefix="leanharbor-upgrade-", dir=self.work.parent) as tmp:
                trial.work = Path(tmp)
                trial.build(sha)
        except Exception as exc:
            state, summary = "FAIL", str(exc)[:500]
            stage = read(trial.result).get("stage", "checkout")
            if trial.failure is None:
                trial.failure = failure.classify(stage, exc, audit=trial.audit)
        else:
            state, summary, stage = "PASS", "", "done"
        trial.append(f"\nTrial {state} {summary}\n")
        record(trial.result, state, sha, request=self.request, target=target, stage=stage,
               started=trial.started, finished=int(time.time()), summary=summary,
               dependencies_info=trial.dependencies_info, failure=trial.failure if state == "FAIL" else None)
        return True

    def status(self):
        source = self.snapshot()
        result = read(self.result)
        if not self.journal.has_run(self.ident, result.get("run_id")):
            result = {"state": "WAIT", "sha": None}
        state = source["state"]
        pending = self.journal.pending(self.ident)
        if state == "SYNC":
            current = result["sha"] == source["sha"] and result.get("request", "") == self.request
            if result["state"] == "RUNNING":
                state = "RUNNING"
            elif pending:
                state = "PENDING"
            elif current:
                state = result["state"]
            else:
                # A requested older SHA may finish after the tip. Keep its log
                # labelled separately from the latest branch result.
                latest = self.journal.history(dict(repo=self.repo, branch=self.branch,
                                                   sha=source["sha"], limit=1))["runs"]
                state = latest[0]["state"] if latest else "WAIT"
        comparison = versions.describe(self.mirror.parent, source.pop("version_info", None) or {}, self.version_policy)
        return dict(repo=self.repo, branch=self.branch, state=state, source=source,
                    version_policy=self.version_policy, versions=comparison,
                    latest_full=self.journal.latest_full(self.ident, source["sha"]) if source["sha"] else None,
                    result=result, pending=pending)


REGISTRY = Path("/registry/projects.json")


def projects(path=REGISTRY):
    if path.exists():
        return json.loads(path.read_text())
    if os.getenv("REPO", "OWNER/REPO") not in ("", "OWNER/REPO"):
        return [dict(repo=os.environ["REPO"], branch=os.getenv("BRANCH", "main"))]
    return []


def from_project(project):
    intake.require_trusted_project(project)
    env = dict(os.environ)
    for key in ("repo", "branch", "targets", "checks", "strict", "mathlib_cache", "poll_seconds", "request", "version_policy",
                "verify_mode", "queue_policy", "fail_fast", "warning_policy"):
        if key in project:
            env[key.upper()] = str(project[key])
    for key, (low, high) in LIMIT_RANGES.items():
        value = project.get(key, "")
        if value == "":
            continue
        if not isinstance(value, str) or not re.fullmatch("[0-9]{1,6}", value) or not low <= int(value) <= high:
            raise ValueError(f"{key} must be {low}–{high}")
        env[key.upper()] = value
    if project.get("leanchecker", "inherit") != "inherit":
        env["LEANCHECKER"] = project["leanchecker"]
    worker = Harbor(env)
    worker.schedule_settings = scheduling.normalize(project)
    worker.checkpoint_mode = project.get("checkpoint_mode", "off")
    if worker.checkpoint_mode not in ("off", "reuse"):
        raise ValueError("Expected checkpoint_mode off or reuse")
    worker.proof_settings = proof_guard.settings(project)
    worker.proof_baseline = baseline_revisions.read(project)
    worker.credential_key = project.get("_credential", "")
    worker.no_legacy = project.get("no_legacy", False)
    return worker


class Scheduler:
    """Single worker per role. Re-read the registry between jobs for fairness."""

    def __init__(self, role):
        self.role = role
        self.active = {}
        self.queue = []

    def tick(self, entries):
        enabled = {p["repo"] + ":" + p["branch"]: p for p in entries
                   if intake.trusted_project(p) and not p.get("paused")}
        self.queue = [key for key in self.queue if key in enabled]
        self.active = {k: v for k, v in self.active.items() if k in enabled}
        for key, project in enabled.items():
            if key not in self.active or self.active[key][0] != project:
                worker = from_project(project)
                worker.registry_entry = project
                self.active[key] = (project, worker, 0)
                if key not in self.queue:
                    self.queue.append(key)
        for _ in range(len(self.queue)):
            key = self.queue.pop(0)
            self.queue.append(key)
            project, worker, due = self.active[key]
            if self.role == "sync":
                if time.monotonic() < due and not worker.journal.requested(worker.ident):
                    continue
                try:
                    worker.sync_once()
                finally:
                    self.active[key] = (project, worker, time.monotonic() + worker.interval)
                return True
            if worker.verify_once():
                return True
        # All ready commit jobs have priority over elective upgrade trials.
        if self.role == "verify":
            for key in self.queue:
                project, worker, _ = self.active[key]
                if project.get("version_policy", "pinned") != "pinned" and worker.upgrade_once():
                    return True
        return False


def recover_trials(reports):
    for path in reports.glob("*.upgrade.json"):
        if not re.fullmatch(r"[a-f0-9]{20}\.upgrade\.json", path.name):
            continue
        trial = read(path)
        if trial["state"] == "RUNNING":
            trial.pop("timestamp", None)
            trial.update(state="INTERRUPTED", finished=int(time.time()), summary="Verifier restarted before completion")
            record(path, **trial)


MIRROR_ROOT = Path("/mirror")


def update_pending(registry, mirror):
    try:
        requested = registry.with_name("check-updates").stat().st_mtime_ns
    except FileNotFoundError:
        return None
    if time.time_ns() - requested > 120_000_000_000:
        return None
    if read(mirror / "updates.json").get("requested") != requested:
        return requested


def refresh_versions():
    # Only sync has write access to /mirror. Web requests are coalesced, and
    # no remote service is contacted on the HTTP or commit verification path.
    due = 0
    while True:
        try:
            requested = update_pending(REGISTRY, MIRROR_ROOT)
            if requested or time.monotonic() >= due:
                versions.refresh_app(MIRROR_ROOT, force=bool(requested))
                versions.refresh(MIRROR_ROOT, force=bool(requested))
                record(MIRROR_ROOT / "updates.json", "DONE", requested=requested)
                due = time.monotonic() + 3600
        except Exception as exc:
            log("Release check failed", type(exc).__name__)
        time.sleep(2)


# The web service mounts reports read-only. Only the verifier may unlink
# snapshots. Serialize cleanup with the handover to the next job's log.
_snapshot_lock = threading.Lock()


def purge_cleared_reports(reports, journal):
    for path in reports.glob("*.json"):
        if not re.fullmatch("[0-9a-f]{20}", path.stem):
            continue
        with _snapshot_lock:
            status = read(path)
            rid = status.get("run_id") if isinstance(status, dict) else None
            if (isinstance(rid, str) and re.fullmatch("[0-9a-f]{32}", rid)
                    and not journal.has_run(path.stem, rid)):
                path.with_suffix(".log").unlink(missing_ok=True)
                path.unlink(missing_ok=True)


def publish_memory(reports, cache):
    journal = Journal()
    # Shared reports are writable only by verify. Never sample the web cgroup.
    while True:
        try:
            record(reports / "verifier-memory.json", "LIVE", cache_epoch=cache.heartbeat(), **container_memory())
        except OSError as exc:
            log("Verifier memory unavailable", type(exc).__name__)
        try:
            purge_cleared_reports(reports, journal)
        except (OSError, sqlite3.Error) as exc:
            log("Report cleanup deferred", type(exc).__name__)
        time.sleep(2)


def serve(role):
    if role == "verify":
        reports = Path(os.getenv("REPORT_ROOT", "/reports"))
        Journal().recover(reports)
        recover_trials(reports)
        cache = work_cache.Worker(REGISTRY.parent, reports)
        threading.Thread(target=publish_memory, args=(reports, cache), daemon=True).start()
    elif role == "sync":
        threading.Thread(target=refresh_versions, daemon=True).start()
    scheduler = Scheduler(role)
    log("Starting", role)
    while True:
        try:
            entries = [p for p in projects() if intake.trusted_project(p)]
            if role == "verify":
                try:
                    cache.poll(from_project(entry).ident for entry in entries)
                except OSError as exc:
                    log("Cache management unavailable", type(exc).__name__)
            if scheduler.tick(entries):
                if role == "verify":
                    cache.invalidate()
                continue
        except Exception as exc:
            if role == "verify":
                cache.invalidate()
            log(role, "ERROR", exc)
        time.sleep(2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=["sync", "verify", "status"])
    args = parser.parse_args()
    if args.role == "status":
        results = [from_project(p).status() | {"paused": p.get("paused", False)}
                   for p in projects() if intake.trusted_project(p)]
        print(json.dumps(results[0] if len(results) == 1 else results, indent=2))
        raise SystemExit(0 if results and all(s["state"] == "PASS" and not s["paused"]
                                             for s in results) else 1)
    serve(args.role)
