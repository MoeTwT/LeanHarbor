"""Private LAN dashboard. Only this service can modify the project registry."""
from collections import deque
import hashlib
import hmac
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import subprocess
import threading
import time
from urllib.parse import urlsplit, parse_qs

import api_v1
import audit
import baseline_revisions
import work_cache
import checks
import credentials
import failure
import intake
import proof_guard
import proof_diff
import scheduling
import sharing
import reports
import theorem_browser
import versions
import verification_records
from harbor import parse_targets, validate_commit_target, record, valid_duration, LIMIT_RANGES, MIRROR_ROOT, REGISTRY, from_project, projects, read, update_pending
from journal import Journal, merge_diagnostics, source_links
from lean_diagnostics import diagnostics, github_source_url

STATIC = Path(__file__).with_name("web")
PASSWORD = os.getenv("WEB_PASSWORD", "")
API_TOKEN = os.getenv("API_TOKEN", "")
LOCK = threading.Lock()
SESSIONS = {}
HISTORY_SECRET = secrets.token_bytes(32)
ATTEMPTS = deque()
MAX_LOG = 128 * 1024
RUN_DEFAULTS = {"verify_mode": "inherit", "queue_policy": "all", "fail_fast": "yes"}


def run_defaults():
    return {key: os.getenv(key.upper(), default) for key, default in RUN_DEFAULTS.items()}


def normalize(data):
    # The existing branch editor is the administrator's trusted registry.
    # Never discard a supplied intake classification during normalization.
    intake.require_trusted_project(data)

    def field(name, fallback="", limit=160):
        value = data.get(name, fallback)
        if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 for c in value):
            raise ValueError("字段无效或过长")
        return value.strip()

    project = dict(repo=field("repo"), branch=field("branch", "main"), trust="trusted",
                   version_policy=field("version_policy", "pinned"),
                   warning_policy=field("warning_policy", "project", 8),
                   checkpoint_mode=field("checkpoint_mode", "off", 8),
                   leanchecker=field("leanchecker", "inherit"),
                   checks=checks.normalize(data.get("checks", "")),
                   targets=field("targets", os.getenv("TARGETS", ""), 512),
                   strict=field("strict", os.getenv("STRICT", "yes")),
                   mathlib_cache=field("mathlib_cache", os.getenv("MATHLIB_CACHE", "auto")),
                   poll_seconds=field("poll_seconds", os.getenv("POLL_SECONDS", "300"), 6),
                   request=secrets.token_hex(10), paused=False)
    if project["checkpoint_mode"] not in ("off", "reuse"):
        raise ValueError("Invalid checkpoint mode")
    project.update(scheduling.normalize(data))
    project.update(proof_guard.settings(data))
    project.update({key: field(key, value, 16) for key, value in run_defaults().items()})
    project.update({key: field(key, "", 6) for key in LIMIT_RANGES})
    if any(re.search(r"(github_pat_|ghp_)[A-Za-z0-9_]{20,}", val, re.I)
           for val in project.values() if isinstance(val, str)):
        raise ValueError("请只在专用令牌栏填写 GitHub 令牌")
    if not project["poll_seconds"].isdigit():
        raise ValueError("轮询间隔必须是正整数")
    try:
        project["id"] = from_project(project).ident
    except subprocess.CalledProcessError:
        raise ValueError("分支名称无效") from None
    return project


def save(entries):
    baseline_revisions.save_registry(REGISTRY, entries)


def update(action, data):
    with baseline_revisions.registry_lock(REGISTRY):
        return _update(action, data)


def _update(action, data):
    entries = projects(REGISTRY)
    old_key = ""
    if action == "add":
        entry = normalize(data)
        entries.append(entry)
    else:
        entry = next((p for p in entries if p["id"] == data.get("id")), None)
        if not entry:
            raise ValueError("仓库已移除，请刷新页面")
        if action != "remove":
            intake.require_trusted_project(entry)
        previous_id = entry["id"]
        previous_repo = entry["repo"]
        old_key = entry.get("_credential", "")
        if action == "remove":
            entries.remove(entry)
        elif action == "edit":
            # Clients predating the new settings must not silently disable checks.
            data = {**proof_guard.settings(entry),
                    **{key: entry.get(key, default) for key, default in scheduling.DEFAULTS.items()},
                    "warning_policy": entry.get("warning_policy", "project"),
                    "checkpoint_mode": entry.get("checkpoint_mode", "off"),
                    **{key: entry.get(key, "") for key in LIMIT_RANGES},
                    **{key: entry.get(key, value) for key, value in run_defaults().items()},
                    "version_policy": entry.get("version_policy", "pinned"),
                    "checks": entry.get("checks", ""),
                    "leanchecker": entry.get("leanchecker", "inherit")} | data
            updated = normalize(data)
            if entry.get("proof_baseline") and any(updated[key] != entry.get(key, "") for key in
                    ("repo", "branch", "main_theorems", "protected_definitions")):
                raise ValueError("Unlock the baseline before changing the branch or protected names")
            # Tuning the next run must not enqueue a duplicate of the current tip.
            if (not data.get("github_token") and not data.get("clear_token")
                    and all(updated[k] == entry.get(k, data.get(k)) for k in updated
                            if k not in LIMIT_RANGES and k not in scheduling.DEFAULTS
                            and k not in ("request", "paused", "trust", "version_policy", "queue_policy",
                                          "fail_fast", "verify_mode", "checkpoint_mode"))):
                updated["request"] = entry.get("request", "")
            entry.update(updated, paused=entry["paused"])
        elif action == "run":
            if data.keys() - {"id", "sha", "mode", "targets", "fail_fast", "retry_from"}:
                raise ValueError("Invalid run fields")
            if entry.get("paused"):
                raise ValueError("Branch is paused")
            worker = from_project(entry)
            tip = worker.journal.tip(worker.ident)
            options = request_options(worker, data, tip["sha"] if tip else None)
            if tip:
                if "sha" in data and data["sha"] != tip["sha"]:
                    raise ValueError("Branch changed. Refresh and select the commit again.")
                baseline_revisions.read(entry, REGISTRY)
                snapshot = worker.freeze_job(tip["sha"], options, origin="dashboard")
                return {"id": worker.ident} | worker.journal.enqueue(
                    worker.ident, tip["sha"], snapshot=snapshot, retry_from=data.get("retry_from"))
            if options or "sha" in data or "retry_from" in data or worker.queue_policy == "manual":
                raise ValueError("Wait for the first branch sync")
            # Compatibility with older dashboards before the first successful sync.
            entry["request"] = secrets.token_hex(10)
        elif action in ("pause", "resume"):
            entry.update(paused=action == "pause", request=secrets.token_hex(10))
        else:
            raise ValueError("未知操作")
    keys = {(p["repo"].lower(), p["branch"]) for p in entries}
    if len(keys) != len(entries):
        raise ValueError("该仓库的这个分支已在列表中")
    new_key = ""
    try:
        if action in ("add", "edit"):
            token = data.get("github_token", "")
            clear = data.get("clear_token", False)
            if not isinstance(token, str) or type(clear) is not bool or (token.strip() and clear):
                raise ValueError("令牌设置无效")
            if clear or (action == "edit" and previous_repo.lower() != entry["repo"].lower()):
                entry.pop("_credential", None)
                entry["no_legacy"] = True
            if token.strip():
                new_key = credentials.create(token.strip())
                entry["_credential"] = new_key
                entry["no_legacy"] = True
        save(entries)
    except baseline_revisions.RegistryPublishedError:
        raise
    except BaseException:
        # An unsaved replacement must never destroy the active credential.
        credentials.discard(new_key)
        raise
    if action == "remove" or old_key != entry.get("_credential", ""):
        credentials.discard(old_key)
    if action != "add" and (action in ("remove", "pause") or previous_id != entry["id"]):
        Journal().cancel_requests(previous_id)
    return {"id": entry["id"]}


def baseline_project(entries, project_id):
    entry = next((e for e in entries if e.get("id") == project_id), None)
    if not entry or not project_id:
        raise ValueError("Invalid baseline request")
    intake.require_trusted_project(entry)
    return entry


def change_baseline(data):
    with baseline_revisions.registry_lock(REGISTRY):
        entries = projects(REGISTRY)
        entry = baseline_project(entries, data.get("id"))
        active = baseline_revisions.prepare(REGISTRY, entry, data, Journal())
        save(entries)
        return dict(id=entry["id"], proof_baseline=proof_guard.metadata(active),
                    baseline_parent=baseline_revisions.parent(entry, active))


def log_tail(path, limit=MAX_LOG):
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            size = f.seek(0, 2)
            f.seek(max(0, size - limit))
            return f.read(limit).decode(errors="replace"), size > limit
    except OSError:
        return "", False


_last_cpu = None


def metrics():
    """Linux host counters and the filesystem backing the reports volume."""
    global _last_cpu
    try:
        counters = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
        total, busy = sum(counters), sum(counters) - counters[3] - counters[4]
        previous = _last_cpu
        _last_cpu = (total, busy)
        load = None
        if previous and total > previous[0]:
            load = round(100 * (busy - previous[1]) / (total - previous[0]), 1)
        memory = {line.split(":")[0]: int(line.split()[1]) * 1024
                  for line in Path("/proc/meminfo").read_text().splitlines()}
        disk = shutil.disk_usage(os.getenv("REPORT_ROOT", "/"))
        return dict(cpu_percent=load, memory_total=memory["MemTotal"],
                    memory_used=memory["MemTotal"] - memory["MemAvailable"],
                    disk_total=disk.total, disk_used=disk.used, timestamp=int(time.time()))
    except (OSError, KeyError, IndexError, ValueError):
        return None


def queue_worker(project_id):
    for entry in projects(REGISTRY):
        if not intake.trusted_project(entry):
            continue
        worker = from_project(entry)
        if worker.ident == project_id:
            return worker
    raise ValueError("Unknown project")


def queue_status(project_id):
    worker = queue_worker(project_id)
    jobs = worker.journal.queue(worker.ident)
    for job in jobs:
        if job["state"] != "RUNNING" and not job.get("job_id"):
            job["options"] = worker.resolve_options(job.get("options"))
    return {"jobs": jobs}


def queue_control(data):
    worker = queue_worker(data.get("id"))
    seq, run_id = data.get("seq"), data.get("run_id")
    if seq is not None and (type(seq) is not int or not 0 < seq < 2**63):
        raise ValueError("Invalid job number")
    if run_id is not None and (not isinstance(run_id, str) or not re.fullmatch("[a-f0-9]{32}", run_id)):
        raise ValueError("Invalid run ID")
    if data.get("action") not in ("top", "up", "down", "cancel", "clear"):
        raise ValueError("Unknown queue operation")
    return worker.journal.control(worker.ident, data["action"], seq=seq, run_id=run_id)


def request_options(worker, data, commit=None):
    options = {key: data[key] for key in ("mode", "targets", "fail_fast") if key in data}
    targets = options.get("targets", "")
    if (not isinstance(targets, str) or len(targets) > 512 or any(ord(c) < 32 for c in targets)
            or re.search(r"(github_pat_|ghp_)[A-Za-z0-9_]{20,}", targets, re.I)):
        raise ValueError("Invalid Lake targets")
    if not isinstance(options.get("mode", ""), str) or type(options.get("fail_fast", True)) is not bool:
        raise ValueError("Invalid verification options")
    resolved = worker.resolve_options(options)
    if commit:
        validate_commit_target(parse_targets(resolved["targets"]), commit)
    return options


def verify_request(data):
    sha = data.get("sha")
    if not isinstance(sha, str) or not re.fullmatch("[a-fA-F0-9]{40}", sha):
        raise ValueError("A full 40-character commit SHA is required")
    if data.keys() - {"repo", "branch", "sha", "mode", "targets", "fail_fast"}:
        raise ValueError("Invalid verification fields")
    with baseline_revisions.registry_lock(REGISTRY, exclusive=False):
        for entry in projects(REGISTRY):
            if entry.get("repo") == data.get("repo") and entry.get("branch") == data.get("branch"):
                if entry.get("paused"):
                    raise ValueError("Branch is paused")
                worker = from_project(entry)
                baseline_revisions.read(entry, REGISTRY)
                snapshot = worker.freeze_job(sha.lower(), request_options(worker, data, sha), origin="api")
                return worker.journal.enqueue(worker.ident, sha.lower(), snapshot=snapshot)
    raise ValueError("Add this trusted repository and branch in the dashboard first")


# Keep just one immutable graph on memory-limited NAS installations. Every lookup
# checks the journal first, including cache hits after a history cleanup.
_GRAPH_LOCK = threading.Lock()
_graph = None


def compare_page(query):
    """Read both attempts from one journal snapshot, without loading any build logs."""
    global _graph
    fields = parse_qs(query, keep_blank_values=True, max_num_fields=6, errors="strict")
    if (fields.keys() - {"base", "head", "q", "status", "offset", "limit"}
            or any(len(v) != 1 for v in fields.values())):
        raise ValueError("Invalid comparison query")
    options = {k: v[0] for k, v in fields.items()}
    ids = [options.pop(k, "") for k in ("base", "head")]
    if ids[0] == ids[1] or not all(re.fullmatch("[0-9a-f]{32}", k) for k in ids):
        raise ValueError("Select two distinct run IDs")
    for key in ("offset", "limit"):
        if key in options:
            if not re.fullmatch("[0-9]{1,10}", options[key]):
                raise ValueError("Invalid comparison page")
            options[key] = int(options[key])
    if (not 1 <= options.get("limit", 50) <= 100 or options.get("offset", 0) > 2147483647
            or len(options.get("q", "")) > 256 or options.get("status", "all") not in proof_diff.STATUSES):
        raise ValueError("Invalid comparison filter")
    # The web container may have only 256 MiB. Avoid retaining an unrelated
    # theorem index alongside two decoded inventories or building multiple pairs.
    with _GRAPH_LOCK:
        _graph = None
        pair = Journal().comparison_pair(*ids)
        if pair is None:
            return None
        return proof_diff.compare(*pair, **options)


def theorem_page(query):
    global _graph
    args = parse_qs(query, keep_blank_values=True, max_num_fields=9, errors="strict")
    keys = {"id", "q", "module", "status", "offset", "limit", "name", "direction", "depth"}
    if args.keys() - keys or any(len(items) != 1 for items in args.values()):
        raise ValueError("Invalid theorem query")
    options = {k: items[0] for k, items in args.items()}
    run_id = options.pop("id", "")
    if not re.fullmatch("[0-9a-f]{32}", run_id):
        raise ValueError("Invalid run ID")
    for field in ("offset", "limit", "depth"):
        if field in options:
            if not re.fullmatch("[0-9]{1,10}", options[field]):
                raise ValueError("Invalid " + field)
            options[field] = int(options[field])
    if not 1 <= options.get("depth", 3) <= 6 or not 1 <= options.get("limit", 50) <= 100:
        raise ValueError("Invalid theorem page or depth")
    journal = Journal()
    key = (journal.path, run_id)
    with _GRAPH_LOCK:
        cached = _graph is not None and _graph[0] == key
        row = journal.audit_record(run_id, include_audit=not cached)
        if row is None:
            if cached:
                _graph = None
            return None
        if not cached:
            _graph = None
            _graph = (key, theorem_browser.Index(row.pop("audit")))
        page = _graph[1].browse(**options)
    if selected := page.get("selected"):
        url = github_source_url(row["repo"], row["sha"], selected.get("source"), selected.get("line"))
        page["selected"] = dict(selected, source_url=url)
    return row | page


def live_memory(run, memory):
    """Use the dashboard snapshot only for live views. Keep checker samples on disk."""
    progress = run.get("audit_progress")
    if run.get("state") != "RUNNING" or not progress:
        return
    key = "replay" if progress.get("phase") == "replay" else "resources"
    replay = progress.get(key)
    if isinstance(replay, dict):
        snapshot = memory or {}
        progress[key] = dict(replay, memory_bytes=snapshot.get("memory_bytes"),
                                  memory_limit_bytes=snapshot.get("memory_limit_bytes"),
                                  memory_sampled_at=snapshot.get("timestamp"),
                                  limit_status=snapshot.get("limit_status"))


def report(run_id):
    result = Journal().detail(run_id)
    if result:
        audit.enrich_replay(result)
        if not result.get("failure"):
            result["failure"] = failure.legacy_replay(result)
    if result and result["state"] == "RUNNING":
        worker = from_project(result)
        result["now"] = int(time.time())
        live = read(worker.result)
        if live.get("run_id") == run_id:
            log, clipped = log_tail(worker.logfile, 2 * 1024 * 1024 + 16384)
            if read(worker.result).get("run_id") == run_id:
                result["log"] = log
                result["log_truncated"] |= clipped
                prior = next(iter(result["diagnostics"]), None)
                items = merge_diagnostics(log, prior, worker.work)
                result["diagnostics"] = source_links(items, result["repo"], result["sha"])
                if live.get("state") == "RUNNING" and live.get("stage") == result["stage"]:
                    if live.get("execution") is not None:
                        result["execution"] = live["execution"]
                    result["audit_progress"] = live.get("audit_progress")
                    result["replay_status"] = live.get("replay_status")
                    live_memory(result, verifier_memory())
    if result:
        result["verification"] = verification_records.result(result)
    return result


def change_deadline(data):
    entry = next((p for p in projects(REGISTRY) if p["id"] == data.get("id")), None)
    if not entry:
        raise ValueError("仓库已移除，请刷新页面")
    worker = from_project(entry)
    run = read(worker.result)
    timing = run.get("timing")
    if (run.get("state") != "RUNNING" or not timing or run["run_id"] != data.get("run_id")
            or timing["revision"] != data.get("revision")):
        raise ValueError("Run changed. Refresh and try again.")
    total, cap = data.get("timeout_seconds"), data.get("replay_timeout_seconds")
    if "replay_timeout_seconds" not in data or not valid_duration(total) or (cap is not None and not valid_duration(cap)):
        raise ValueError("Use 60 to 604800 seconds.")
    now = time.time()
    if (timing["started"] + total < now + 10 or
            (run["stage"] == "replay" and cap and timing["replay_started"] + cap < now + 10)):
        raise ValueError("Leave at least 10 seconds remaining.")
    path = REGISTRY.with_name(f"{worker.ident}.deadline.json")
    previous = read(path)
    revision = timing["revision"] + 1
    if previous.get("run_id") == run["run_id"] and previous.get("revision") == revision:
        raise ValueError("Awaiting verifier confirmation.")
    record(path, "REQUESTED", run_id=run["run_id"], revision=revision,
           timeout_seconds=total, replay_timeout_seconds=cap)
    return dict(run_id=run["run_id"], revision=revision)


def verifier_memory():
    sample = read(Path(os.getenv("REPORT_ROOT", "/reports")) / "verifier-memory.json")
    if not isinstance(sample, dict) or type(sample.get("timestamp")) is not int:
        return None
    timestamp = sample["timestamp"]
    if not 0 <= int(time.time()) - timestamp <= 8:
        return None
    status = sample.get("limit_status")
    used, limit = sample.get("memory_bytes"), sample.get("memory_limit_bytes")
    if status not in ("limited", "unlimited", "unknown"):
        return None
    if used is not None and (type(used) is not int or used < 0):
        return None
    if status == "limited" and (type(limit) is not int or limit <= 0):
        return None
    return dict(timestamp=timestamp, memory_bytes=used, limit_status=status,
                memory_limit_bytes=limit if status == "limited" else None)


def dashboard(selected):
    rows = []
    selected_log, clipped = "", False
    memory = verifier_memory()
    for project in projects(REGISTRY):
        if not intake.trusted_project(project):
            continue
        worker = from_project(project)
        result = worker.status()
        live_memory(result["result"], memory)
        if project.get("paused"):
            result["state"] = "PAUSED"
        row = run_defaults() | scheduling.DEFAULTS | project | result | proof_guard.settings(project)
        row.setdefault("warning_policy", worker.warning_policy)
        row.setdefault("checkpoint_mode", "off")
        row["schedule"] = scheduling.decide(project)
        if result["state"] == "PENDING":
            wait = read(worker.result.with_suffix(".schedule.json"))
            if (isinstance(wait, dict) and wait.get("state") == "WAITING"
                    and wait.get("settings") == worker.schedule_settings
                    and type(wait.get("timestamp")) is int and 0 <= time.time() - wait["timestamp"] <= 9
                    and isinstance(wait.get("decision"), dict)):
                row["schedule"] = wait["decision"]
        row.pop("_baseline_history", None)
        active = project.get("proof_baseline")
        if active and "revision_id" not in active:
            active = baseline_revisions.read(project)
        row["proof_baseline"] = proof_guard.metadata(active)
        row["baseline_parent"] = baseline_revisions.parent(project, active)
        row["baseline_protection"] = active["protection"] if active else None
        row["verifier_memory"] = memory
        row.setdefault("leanchecker", "inherit")
        row["has_token"] = bool(row.pop("_credential", ""))
        row.pop("no_legacy", None)
        trial = read(worker.upgrade_path)
        row["upgrade"] = trial if trial["state"] != "WAIT" else None
        if row["upgrade"] and worker.ident == selected:
            text, trial_clipped = log_tail(worker.upgrade_path.with_suffix(".log"), 16384)
            current = read(worker.upgrade_path)
            if all(current.get(k) == trial.get(k) for k in ("sha", "target", "started", "request")):
                items = diagnostics(text)
                if len(items) > 40:
                    items.sort(key=lambda d: d["level"] != "error")
                trial.update(log=text, log_truncated=trial_clipped, diagnostics=items[:40])
        rows.append(row)
        if worker.ident == selected and (rid := result["result"].get("run_id")):
            tail, truncated = log_tail(worker.logfile)
            if read(worker.result).get("run_id") == rid and worker.journal.has_run(worker.ident, rid):
                selected_log, clipped = tail, truncated
    about = versions.about(MIRROR_ROOT) | {"api_version": api_v1.VERSION, "checking": bool(update_pending(REGISTRY, MIRROR_ROOT))}
    return {"verifier_memory": memory, "projects": rows, "log": selected_log, "log_truncated": clipped, "now": int(time.time()), "metrics": metrics(), "about": about}


class Handler(BaseHTTPRequestHandler):
    server_version = "LeanHarbor"

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def respond(self, status, data, mime="application/json", cookie=None, *, document=False,
                filename=None, redacted=False):
        if self.versioned and status >= 400:
            data = {"error": data["error"], "code": api_v1.ERRORS[status]}
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        if self.versioned:
            self.send_header("X-LeanHarbor-API-Version", api_v1.VERSION)
            if status == 401:
                self.send_header("WWW-Authenticate", "Bearer")
            if status == 405:
                self.send_header("Allow", self.allowed_method)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        policy = ("default-src 'none'; style-src 'unsafe-inline'; sandbox; form-action 'none'"
                  if document else "default-src 'self'; form-action 'self'")
        self.send_header("Content-Security-Policy", policy + "; frame-ancestors 'none'; base-uri 'none'")
        if document:
            self.send_header("X-Robots-Tag", "noindex, nofollow, noarchive")
            self.send_header("X-Content-SHA256", hashlib.sha256(body).hexdigest())
            self.send_header("X-LeanHarbor-Redacted", "1" if redacted else "0")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        if cookie:
            self.send_header("Set-Cookie", cookie + "; HttpOnly; Path=/; SameSite=Strict")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def session(self):
        cookie = SimpleCookie(self.headers.get("Cookie", "")).get("lh_session")
        return cookie.value if cookie else ""

    def authenticated(self):
        return SESSIONS.get(self.session(), 0) > time.monotonic()

    def bearer(self):
        value = self.headers.get("Authorization", "")
        return len(API_TOKEN) >= 32 and hmac.compare_digest(
            value.encode(), ("Bearer " + API_TOKEN).encode())

    def export(self, run_id, query):
        fields = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=2)
        if set(fields) - {"format", "redacted"} or any(len(v) != 1 for v in fields.values()):
            raise ValueError("Invalid report parameters")
        fmt, scope = fields.get("format", ["html"])[0], fields.get("redacted", ["1"])[0]
        types = {"html": "text/html", "md": "text/markdown", "json": "application/json", "svg": "image/svg+xml"}
        if fmt not in types or scope not in ("0", "1"):
            raise ValueError("Invalid report parameters")
        journal = Journal()
        run = sharing.terminal(journal, run_id)
        if not run:
            return self.respond(404, {"error": "Record not found"})
        redacted = scope == "1"
        if not redacted:
            run["evidence"] = journal.evidence(run_id)
        body = reports.render(run, fmt, redacted=redacted)
        label = "redacted" if redacted else run_id
        return self.respond(200, body, types[fmt], document=True, redacted=redacted,
                            filename=f"LeanHarbor-{label}.{fmt}")

    def do_GET(self):
        url = urlsplit(self.path)
        if self.versioned:
            return self.machine(url)
        if url.path.startswith("/s/"):
            match = re.fullmatch(r"/s/([a-zA-Z0-9_-]{43})(/badge\.svg)?", url.path)
            if match and not url.query:
                badge = bool(match[2])
                body = sharing.resolve(Journal(), match[1], badge)
                if body:
                    return self.respond(200, body, "image/svg+xml" if badge else "text/html",
                                        document=True, redacted=True)
            return self.respond(404, {"error": "Link unavailable"})
        assets = {"/": ("index.html", "text/html"), "/ui.css": ("ui.css", "text/css"),
                  "/theme.js": ("theme.js", "text/javascript"),
                  "/i18n.js": ("i18n.js", "text/javascript"),
                  "/ui.js": ("ui.js", "text/javascript"), "/harbor.svg": ("harbor.svg", "image/svg+xml")}
        if url.path in assets:
            name, mime = assets[url.path]
            return self.respond(200, (STATIC / name).read_bytes(), mime)
        if not self.bearer():
            if len(PASSWORD) < 12:
                return self.respond(503, {"error": "请在 .env 中设置至少 12 位的 WEB_PASSWORD，然后重新创建 web 容器。"})
            if not self.authenticated():
                return self.respond(401, {"error": "Authentication required"})
        try:
            params = {key: values[0] for key, values in parse_qs(url.query).items()}
            self.read_api(url.path, url.query, params)
        except sharing.NotFinished as exc:
            self.respond(409, {"error": str(exc)})
        except ValueError as exc:
            self.respond(400, {"error": str(exc)})

    def read_api(self, path, query, params):
        if path == "/api/openapi.json":
            return self.respond(200, api_v1.SPEC.read_bytes(), filename="leanharbor-v1.json")
        if path == "/api/state":
            result = dashboard(params.get("id", ""))
        elif path == "/api/baseline":
            if self.headers.get_all("Authorization") or not self.authenticated():
                return self.respond(403, {"error": "Dashboard session required"})
            entry = baseline_project(projects(REGISTRY), params.get("id"))
            result = baseline_revisions.history(REGISTRY, entry, params.get("revision"))
        elif path == "/api/queue":
            result = queue_status(params.get("id"))
        elif path.startswith("/api/export/"):
            return self.export(path.removeprefix("/api/export/"), query)
        elif path.startswith("/api/shares/"):
            if self.bearer() or not self.authenticated():
                return self.respond(403, {"error": "Dashboard session required"})
            result = sharing.active(Journal(), path.removeprefix("/api/shares/"))
        elif path == "/api/compare":
            result = compare_page(query)
        elif path == "/api/theorems":
            result = theorem_page(query)
        elif path == "/api/history":
            result = Journal().history(params)
        elif path.startswith("/api/history/"):
            result = report(path.removeprefix("/api/history/"))
            if params.get("summary") == "1" and result and result.get("audit"):
                result["audit"].pop("theorems", None)
        elif path.startswith("/api/requests/"):
            result = Journal().ticket(path.removeprefix("/api/requests/"),
                                      resolve_run=self.headers.get("X-LeanHarbor-Resolve") == "run")
        else:
            result = None
        if result is None:
            return self.respond(404, {"error": "Record not found"})
        self.respond(200, result)

    def login(self, data):
        now = time.monotonic()
        while ATTEMPTS and ATTEMPTS[0] < now - 60:
            ATTEMPTS.popleft()
        if len(ATTEMPTS) >= 10:
            return self.respond(429, {"error": "尝试次数过多，请一分钟后再试"})
        password = data.get("password")
        if len(PASSWORD) < 12 or not isinstance(password, str) or not hmac.compare_digest(
                password.encode(), PASSWORD.encode()):
            ATTEMPTS.append(now)
            return self.respond(401, {"error": "管理密码不正确"})
        for token, expiry in list(SESSIONS.items()):
            if expiry <= now:
                del SESSIONS[token]
        token = secrets.token_urlsafe(32)
        SESSIONS[token] = now + 12 * 3600
        self.respond(200, {}, cookie="lh_session=" + token)

    def history_cleanup(self, data):
        confirm = self.path == "/api/history/clear"
        fields = {"filters", "token"} if confirm else {"filters"}
        if data.keys() != fields or (confirm and (not isinstance(data["token"], str)
                                                  or not re.fullmatch("[a-f0-9]{64}", data["token"]))):
            raise ValueError("Invalid history cleanup request")
        key = hmac.digest(HISTORY_SECRET, self.session().encode(), "sha256")
        try:
            result = Journal().clear_history(data["filters"], key, data.get("token"))
        except sqlite3.Error:
            return self.respond(500, {"error": "Could not update verification history"})
        return self.respond(200, result)

    @property
    def versioned(self):
        return self.path.startswith(api_v1.PREFIX) or self.path.partition("?")[0] == "/api/v1"

    def machine(self, url):
        # Never use administrator cookies or dispatch to a session-only POST.
        if len(API_TOKEN) < 32:
            return self.respond(503, {"error": "Machine API is disabled"})
        if len(self.headers.get_all("Authorization", [])) != 1 or not self.bearer():
            return self.respond(401, {"error": "Bearer token required"})
        try:
            route = api_v1.route(url.path)
            if not route:
                return self.respond(404, {"error": "Unknown endpoint"})
            self.allowed_method = "POST" if route == "verify" else "GET"
            if self.command != self.allowed_method:
                return self.respond(405, {"error": "Unsupported method"})
            params = api_v1.parameters(route, url.query)
            if route == "capabilities":
                return self.respond(200, api_v1.capabilities())
            if route != "verify":
                path = "/api/" + url.path.removeprefix(api_v1.PREFIX)
                return self.read_api(path, url.query, params)
            if self.headers.get_content_type() != "application/json":
                return self.respond(415, {"error": "Expected application/json"})
            if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) != 1:
                raise ValueError("A single Content-Length is required")
            size = int(self.headers["Content-Length"])
            if size > 65536:
                return self.respond(413, {"error": "Maximum request size is 65536 bytes"})
            if size <= 0:
                raise ValueError("Expected a JSON object")
            body = self.rfile.read(size)
            if len(body) != size:
                raise ValueError("Incomplete request")
            data = api_v1.verification(body)
            with LOCK:
                result = verify_request(data)
            self.respond(202, result)
        except sharing.NotFinished as exc:
            self.respond(409, {"error": str(exc)})
        except (ValueError, RecursionError) as exc:
            self.respond(400, {"error": str(exc) or "Invalid request"})
        except (ConnectionError, TimeoutError):
            raise
        except (sqlite3.Error, OSError):
            self.respond(500, {"error": "Unable to access verification data"})

    def unsupported(self):
        if self.versioned:
            return self.machine(urlsplit(self.path))
        self.send_error(501, "Unsupported method")

    do_HEAD = do_DELETE = do_PATCH = do_PUT = do_OPTIONS = unsupported

    def do_POST(self):
        if self.versioned:
            return self.machine(urlsplit(self.path))
        api = (self.path == "/api/verify" and len(self.headers.get_all("Authorization", [])) == 1
               and self.bearer())
        if self.headers.get_content_type() != "application/json" or (
                not api and self.headers.get_all("X-LeanHarbor") != ["1"]):
            return self.respond(403, {"error": "Expected a JSON request with X-LeanHarbor: 1"})
        try:
            if "Transfer-Encoding" in self.headers or len(self.headers.get_all("Content-Length", [])) != 1:
                raise ValueError("A single Content-Length is required")
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 65536:
                return self.respond(413, {})
            body = self.rfile.read(size)
            if len(body) != size:
                raise ValueError("Incomplete request")
            data = json.loads(body.decode("utf-8"), object_pairs_hook=api_v1.unique_fields)
            if not isinstance(data, dict):
                raise ValueError("请求格式无效")
            with LOCK:
                if self.path == "/api/login":
                    return self.login(data)
                if not api and not self.authenticated():
                    return self.respond(401, {"error": "Authentication required"})
                # Never combine machine credentials with an ambient admin cookie.
                # This gate also covers future management actions dispatched below.
                if not api and "Authorization" in self.headers:
                    return self.respond(403, {"error": "Use a dashboard session without an API token"})
                if self.path == "/api/intake/preview":
                    return self.respond(200, intake.preview(data))
                if self.path == "/api/cache":
                    worker = queue_worker(data.get("id"))
                    key = hmac.digest(HISTORY_SECRET, self.session().encode(), "sha256")
                    result = work_cache.dashboard(data, REGISTRY.parent, worker.result.parent, key)
                    return self.respond(200, result)
                if self.path in ("/api/history/preview", "/api/history/clear"):
                    return self.history_cleanup(data)
                if self.path in ("/api/share", "/api/revoke"):
                    action = sharing.create if self.path == "/api/share" else sharing.revoke
                    result = action(Journal(), data)
                    if not result:
                        return self.respond(404, {"error": "Record not found"})
                    return self.respond(200, result)
                if self.path == "/api/baseline":
                    return self.respond(200, change_baseline(data))
                if self.path == "/api/queue":
                    return self.respond(200, queue_control(data))
                if self.path == "/api/deadline":
                    return self.respond(202, change_deadline(data))
                if self.path == "/api/verify":
                    return self.respond(202, verify_request(data))
                if self.path == "/api/check-updates":
                    if not update_pending(REGISTRY, MIRROR_ROOT):
                        REGISTRY.with_name("check-updates").touch(mode=0o600)
                    return self.respond(202, {"checking": True})
                if self.path == "/api/logout":
                    SESSIONS.pop(self.session(), None)
                    return self.respond(200, {}, cookie="lh_session=; Max-Age=0")
                if not self.path.startswith("/api/"):
                    return self.respond(404, {})
                result = update(self.path[5:], data)
            self.respond(200, result)
        except OSError:
            self.respond(500, {"error": "配置或凭据写入失败，请检查 registry 和 credentials 数据卷的挂载与权限。"})
        except sharing.NotFinished as exc:
            self.respond(409, {"error": str(exc)})
        except (ValueError, RecursionError) as exc:
            self.respond(400, {"error": str(exc)})

    def log_message(self, fmt, *args):
        # Never log a bearer URL, including failed, expired or malformed requests.
        if "/s/" in getattr(self, "requestline", "") or any("/s/" in str(a) for a in args):
            return
        if args and len(args) > 1 and str(args[1]) != "200":
            super().log_message(fmt, *args)


if __name__ == "__main__":
    if len(PASSWORD) < 12:
        print("Dashboard locked. Set WEB_PASSWORD to at least 12 characters.", flush=True)
    if len(PASSWORD) >= 12 or len(API_TOKEN) >= 32:
        with baseline_revisions.registry_lock(REGISTRY):
            if not REGISTRY.exists():
                save([normalize(p) for p in projects()])
    ThreadingHTTPServer(("0.0.0.0", 8787), Handler).serve_forever()
