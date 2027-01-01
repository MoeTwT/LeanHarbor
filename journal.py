"""Durable commit queue, exact-SHA requests and per-attempt verification reports."""
from contextlib import contextmanager
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
import zlib

import verification_records
from warning_policy import Sources
from lean_diagnostics import MAX_ITEMS, diagnostic_priority, diagnostics, github_source_url


SCHEMA = """
CREATE TABLE IF NOT EXISTS tips (
    project TEXT PRIMARY KEY, sha TEXT NOT NULL, generation TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    seq INTEGER PRIMARY KEY, project TEXT NOT NULL, sha TEXT NOT NULL,
    subject TEXT DEFAULT '', state TEXT NOT NULL, attempt INTEGER DEFAULT 0,
    request TEXT UNIQUE, run_id TEXT, error TEXT, due REAL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ready ON jobs(project, state, seq);
CREATE INDEX IF NOT EXISTS by_job_sha ON jobs(project, sha, seq);
CREATE INDEX IF NOT EXISTS by_job_run ON jobs(run_id);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, project TEXT NOT NULL, repo TEXT NOT NULL, branch TEXT NOT NULL,
    sha TEXT NOT NULL, subject TEXT NOT NULL, request TEXT, attempt INTEGER NOT NULL,
    state TEXT NOT NULL, started INTEGER NOT NULL, finished INTEGER, duration_ms INTEGER,
    stage TEXT NOT NULL, summary TEXT DEFAULT '', log BLOB, audit BLOB, diagnostics TEXT
);
CREATE INDEX IF NOT EXISTS by_branch ON runs(repo,branch,started);
CREATE INDEX IF NOT EXISTS by_commit ON runs(sha);
CREATE TABLE IF NOT EXISTS evidence (run_id TEXT PRIMARY KEY, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS shares (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL, digest TEXT UNIQUE NOT NULL,
    created INTEGER NOT NULL, expires INTEGER NOT NULL, html BLOB NOT NULL, svg BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS active_shares ON shares(run_id,expires);
CREATE INDEX IF NOT EXISTS share_expiry ON shares(expires);
CREATE TABLE IF NOT EXISTS run_limits (run_id TEXT PRIMARY KEY, settings TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS run_dependencies (run_id TEXT PRIMARY KEY, snapshot TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS job_snapshots (
    job_id TEXT PRIMARY KEY, scope_digest TEXT NOT NULL, checksum BLOB NOT NULL, payload BLOB NOT NULL
) WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS immutable_job_snapshot BEFORE UPDATE ON job_snapshots
BEGIN SELECT RAISE(ABORT, 'Job snapshots are immutable'); END;
"""
FIELDS = ("id,repo,branch,sha,subject,request,attempt,state,started,finished,"
          "duration_ms,stage,summary,options,failure,log_truncated,execution")
# Manual requests normally precede automatic commits. Explicit moves transfer
# ordering keys rather than changing seq (which is also a sync ticket ID).
# Shift positive SQLite rowids into the nonpositive range for manual tickets.
ORDER = f"COALESCE(position,CASE WHEN request IS NULL THEN seq ELSE seq-{2**63 - 1} END)"
DEFAULT_OPTIONS = {"mode": "inherit", "targets": "", "fail_fast": True}


def _validate_snapshot(snapshot, project, sha):
    if (not isinstance(snapshot, dict) or snapshot.get("schema") != "leanharbor.job/v1"
            or snapshot.get("project") != project or snapshot.get("sha") != sha
            or not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{40}", sha)
            or not isinstance(snapshot.get("options"), dict)
            or snapshot["options"].keys() != {"mode", "targets", "strict", "fail_fast", "leanchecker"}
            or not isinstance(snapshot.get("job_id"), str)
            or not re.fullmatch("[0-9a-f]{32}", snapshot["job_id"])
            or not isinstance(snapshot.get("scope_digest"), str)
            or not re.fullmatch("[0-9a-f]{64}", snapshot["scope_digest"])):
        raise ValueError("Invalid job snapshot")


def _store_snapshot(db, snapshot):
    # Keep potentially large proof inputs out of queue/history reads. This digest
    # detects damaged records, not independent authentication of a database.
    payload = zlib.compress(json.dumps(snapshot, allow_nan=False, separators=(",", ":")).encode())
    db.execute("INSERT INTO job_snapshots(job_id,scope_digest,checksum,payload) VALUES(?,?,?,?)",
               (snapshot["job_id"], snapshot["scope_digest"], hashlib.sha256(payload).digest(), payload))


def _load_snapshot(db, record):
    if record["job_id"] is None:
        return None  # A legacy job has no known admission policy.
    row = db.execute("SELECT scope_digest,checksum,payload FROM job_snapshots WHERE job_id=?",
                     (record["job_id"],)).fetchone()
    if (not row or not isinstance(row["payload"], bytes)
            or hashlib.sha256(row["payload"]).digest() != row["checksum"]):
        raise ValueError("Missing or damaged job snapshot")
    try:
        snapshot = json.loads(zlib.decompress(row["payload"]))
    except (ValueError, RecursionError, zlib.error) as exc:
        raise ValueError("Unreadable job snapshot") from exc
    _validate_snapshot(snapshot, record["project"], record["sha"])
    if snapshot["job_id"] != record["job_id"] or snapshot["scope_digest"] != row["scope_digest"]:
        raise ValueError("Inconsistent job snapshot")
    return snapshot


def merge_diagnostics(text, first_error=None, work_root=None):
    annotate = Sources(work_root).annotate if work_root else None
    items = diagnostics(text, annotate)
    if first_error and annotate:
        first_error = dict(first_error)
        annotate(first_error)
    if first_error and first_error not in items:
        items.insert(0, dict(first_error))
        if len(items) > MAX_ITEMS:
            drop = max(reversed(range(len(items))), key=lambda i: diagnostic_priority(items[i]))
            items.pop(drop)
    return items


def source_links(items, repo, sha):
    for item in items:
        if item.get("source_unresolved"):
            continue
        url = github_source_url(repo, sha, item["file"], item["line"])
        if url:
            item["source_url"] = url
    return items


def timed(row, *, detail=False):
    result = dict(row)
    result["execution"] = json.loads(result["execution"] or "null")
    if not detail and isinstance(result["execution"], dict):
        # The fold index is only useful alongside actual log text.
        result["execution"].pop("dependency_warning_files", None)
    result["options"] = json.loads(result["options"]) if result["options"] else None
    result["failure"] = json.loads(result["failure"]) if result["failure"] else None
    result["log_truncated"] = bool(result["log_truncated"])
    if result["finished"] is None:
        result["duration_ms"] = max(0, int((time.time() - result["started"]) * 1000))
    return result


class Journal:
    def __init__(self, root=None):
        root = root or os.getenv("JOURNAL_ROOT") or os.getenv("REPORT_ROOT", "/journal")
        self.path = Path(root) / "history.sqlite3"

    @contextmanager
    def db(self, write=False):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            if conn.execute("PRAGMA user_version").fetchone()[0] < 8:
                # Web, sync and verify may start simultaneously. Serialize DDL and
                # inspect columns inside the lock, including restored v1 journals.
                conn.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
                for table, additions in (
                    ("jobs", {"options": "TEXT", "position": "INTEGER",
                              "cancel_requested": "INTEGER NOT NULL DEFAULT 0",
                              "job_id": "TEXT", "retry_from": "TEXT"}),
                    ("runs", {"execution": "TEXT", "options": "TEXT", "failure": "TEXT",
                              "log_truncated": "INTEGER DEFAULT 0", "job_id": "TEXT", "retry_from": "TEXT"}),
                ):
                    columns = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
                    for name, spec in additions.items():
                        if name not in columns:
                            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {spec}")
                conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS by_job_id ON jobs(job_id) WHERE job_id IS NOT NULL")
                conn.execute("CREATE INDEX IF NOT EXISTS by_run_job ON runs(job_id) WHERE job_id IS NOT NULL")
                # A refused request or superseded queue entry has no run for history cleanup.
                conn.execute("""CREATE TRIGGER IF NOT EXISTS release_unused_job AFTER UPDATE OF state ON jobs
                                WHEN NEW.job_id IS NOT NULL AND NEW.attempt=0
                                     AND NEW.state IN ('CANCELLED','ERROR')
                                BEGIN DELETE FROM job_snapshots WHERE job_id=NEW.job_id; END""")
                conn.execute("PRAGMA user_version=8")
                conn.commit()
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        finally:
            conn.close()

    def tip(self, project):
        with self.db() as db:
            return db.execute("SELECT sha,generation FROM tips WHERE project=?", (project,)).fetchone()

    def enqueue(self, project, sha, options=None, *, snapshot=None, retry_from=None):
        ticket = secrets.token_hex(16)
        with self.db(True) as db:
            if retry_from is not None and (not isinstance(retry_from, str) or not db.execute(
                    "SELECT 1 FROM runs WHERE id=? AND project=? AND sha=? AND finished IS NOT NULL",
                    (retry_from, project, sha)).fetchone()):
                raise ValueError("Select a completed run for this project and commit")
            job_id = None
            if snapshot is not None:
                _validate_snapshot(snapshot, project, sha)
                _store_snapshot(db, snapshot)
                job_id, options = snapshot["job_id"], snapshot["options"]
            db.execute("""INSERT INTO jobs(project,sha,state,request,options,job_id,retry_from)
                          VALUES(?,?,'REQUESTED',?,?,?,?)""",
                       (project, sha, ticket, json.dumps(options or {}), job_id, retry_from))
        return {"request": ticket, "sha": sha}

    def ticket(self, ticket, *, resolve_run=False):
        with self.db() as db:
            row = db.execute("SELECT state,sha,run_id,error FROM jobs WHERE request=?", (ticket,)).fetchone()
            if not row:
                if resolve_run:
                    run = db.execute("SELECT id AS run_id,sha,state,request FROM runs WHERE id=?",
                                     (ticket,)).fetchone()
                    if run:
                        return dict(run) | {"kind": "run"}
                return None
            result = dict(row)
            if result["state"] == "REQUESTED":
                result["state"] = "QUEUED"
            elif result["run_id"] is None and (
                    result["state"] in ("PASS", "FAIL", "INTERRUPTED") or
                    result["error"] == "Verification history was cleared"):
                # Retain scheduling state internally without exposing the old SHA.
                return None
            return result

    def requested(self, project):
        with self.db() as db:
            return db.execute("""SELECT seq,sha,options,scope_digest FROM jobs
                                 LEFT JOIN job_snapshots USING(job_id)
                                 WHERE project=? AND state='REQUESTED' ORDER BY seq""",
                              (project,)).fetchall()

    def reject(self, ids, error):
        if ids:
            with self.db(True) as db:
                db.executemany("UPDATE jobs SET state='ERROR',error=? WHERE seq=? AND state='REQUESTED'",
                               [(error, seq) for seq in ids])

    def cancel_requests(self, project):
        with self.db(True) as db:
            db.execute("""UPDATE jobs SET state='ERROR',error='Monitoring paused or removed'
                          WHERE project=? AND request IS NOT NULL AND state IN ('REQUESTED','QUEUED')""",
                       (project,))

    def publish(self, project, sha, generation, commits, requests, policy="all", *, snapshot=None):
        """Advance the observed ref and publish all jobs together, after Git pins them."""
        if policy not in ("all", "latest", "hybrid", "manual"):
            raise ValueError("Unknown queue policy")
        with self.db(True) as db:
            db.execute("INSERT OR REPLACE INTO tips VALUES(?,?,?)", (project, sha, generation))
            # Resolve equivalence in this transaction. A request cancelled while
            # Git was fetching can no longer stand in for the automatic check.
            accepted = set()
            for subject, seq in requests:
                changed = db.execute("""UPDATE jobs SET subject=?,state='QUEUED'
                                        WHERE seq=? AND project=? AND state='REQUESTED'""",
                                     (subject, seq, project)).rowcount
                if changed and snapshot is not None:
                    row = db.execute("""SELECT sha,scope_digest FROM jobs
                                        JOIN job_snapshots USING(job_id) WHERE seq=?""", (seq,)).fetchone()
                    if row:
                        accepted.add((row["sha"], row["scope_digest"]))
            if policy == "manual":
                db.execute("""UPDATE jobs SET state='CANCELLED',error='Manual queue policy'
                              WHERE project=? AND state='QUEUED' AND request IS NULL""", (project,))
                return
            if policy == "latest":
                db.execute("""UPDATE jobs SET state='CANCELLED',error='Superseded by new tip'
                              WHERE project=? AND state='QUEUED' AND request IS NULL AND sha<>?""",
                           (project, sha))
                commits = [(c, title) for c, title in commits if c == sha][:1]
            for commit, subject in commits:
                options = {"mode": "quick"} if policy == "hybrid" and commit != sha else {}
                job_id = scope = None
                if snapshot is not None:
                    frozen = snapshot(commit, options)
                    _validate_snapshot(frozen, project, commit)
                    job_id, scope, options = frozen["job_id"], frozen["scope_digest"], frozen["options"]
                    if (commit, scope) in accepted:
                        continue
                # Repeated syncs can coalesce only jobs with the same policy and scope.
                if policy == "latest" and db.execute("""
                        SELECT 1 FROM jobs LEFT JOIN job_snapshots USING(job_id)
                        WHERE project=? AND state='QUEUED' AND request IS NULL
                        AND sha=? AND scope_digest IS ? LIMIT 1""", (project, commit, scope)).fetchone():
                    continue
                if snapshot is not None:
                    _store_snapshot(db, frozen)
                db.execute("""INSERT INTO jobs(project,sha,subject,state,options,job_id)
                              VALUES(?,?,?,'QUEUED',?,?)""",
                           (project, commit, subject, json.dumps(options), job_id))
            # Preserve pre-upgrade scheduling semantics only for legacy rows.
            db.execute("""UPDATE jobs SET options=CASE WHEN sha=? THEN NULL ELSE ? END
                          WHERE project=? AND state='QUEUED' AND request IS NULL AND job_id IS NULL""",
                       (sha, json.dumps({"mode": "quick"}) if policy == "hybrid" else None, project))

    def queue(self, project):
        with self.db() as db:
            rows = db.execute(f"""SELECT seq,sha,subject,state,request,run_id,job_id,cancel_requested,
                              CASE WHEN state='RUNNING' THEN (SELECT options FROM runs WHERE id=jobs.run_id)
                                   ELSE options END AS options
                              FROM jobs WHERE project=? AND state IN ('REQUESTED','QUEUED','RUNNING')
                              ORDER BY (state='RUNNING') DESC,{ORDER}""", (project,))
            return [dict(row) | {"options": json.loads(row["options"] or "{}"),
                                 "cancel_requested": bool(row["cancel_requested"])} for row in rows]

    def control(self, project, action, seq=None, run_id=None):
        """Mutations are scoped to one project and guarded against stale browser data."""
        if seq is not None and (type(seq) is not int or not 0 < seq < 2**63):
            raise ValueError("Invalid queue item")
        with self.db(True) as db:
            if action == "clear" and seq is None and run_id is None:
                count = db.execute("""UPDATE jobs SET state='CANCELLED',error='Cancelled by user'
                                      WHERE project=? AND state IN ('REQUESTED','QUEUED')""",
                                   (project,)).rowcount
                return {"ok": True, "affected": count}
            if action == "cancel" and run_id is not None:
                if not isinstance(run_id, str) or not run_id:
                    raise ValueError("Invalid run ID")
                count = db.execute("""UPDATE jobs SET cancel_requested=1
                                      WHERE project=? AND state='RUNNING' AND run_id=?
                                      AND (? IS NULL OR seq=?)""", (project, run_id, seq, seq)).rowcount
            elif action == "cancel":
                count = db.execute("""UPDATE jobs SET state='CANCELLED',error='Cancelled by user'
                                      WHERE project=? AND seq=? AND state IN ('REQUESTED','QUEUED')""",
                                   (project, seq)).rowcount
            elif action in ("top", "up", "down") and run_id is None:
                rows = db.execute(f"""SELECT seq,{ORDER} AS rank FROM jobs
                                      WHERE project=? AND state IN ('REQUESTED','QUEUED')
                                      ORDER BY rank""", (project,)).fetchall()
                ids = [r["seq"] for r in rows]
                if seq not in ids:
                    raise ValueError("Queue item is no longer waiting")
                src = ids.index(seq)
                dst = {"top": 0, "up": max(0, src - 1), "down": min(len(ids) - 1, src + 1)}[action]
                ids.insert(dst, ids.pop(src))
                db.executemany("UPDATE jobs SET position=? WHERE seq=?",
                               [(r["rank"], key) for r, key in zip(rows, ids) if key != r["seq"]])
                return {"ok": True, "affected": int(src != dst)}
            else:
                raise ValueError("Invalid queue action")
            if not count:
                raise ValueError("Queue item changed or already finished")
            return {"ok": True, "affected": count}

    def cancelled(self, run_id):
        with self.db() as db:
            return bool(db.execute("SELECT 1 FROM jobs WHERE run_id=? AND cancel_requested=1",
                                   (run_id,)).fetchone())

    def pending(self, project):
        with self.db() as db:
            return db.execute("""SELECT COUNT(*) FROM jobs WHERE project=?
                AND state IN ('QUEUED','RUNNING','REQUESTED')""", (project,)).fetchone()[0]

    def recover(self, reports=None):
        """There is one verifier. A surviving RUNNING row belongs to a stopped process."""
        now = int(time.time())
        with self.db(True) as db:
            cancelled = {row[0] for row in db.execute(
                "SELECT run_id FROM jobs WHERE state='RUNNING' AND cancel_requested=1")}
            if reports:
                for row in db.execute("SELECT id,project,diagnostics FROM runs WHERE state='RUNNING'"):
                    # Recover the last available lines if they still belong to this run.
                    if not re.fullmatch("[0-9a-f]{20}", row["project"]):
                        continue
                    base = Path(reports) / row["project"]
                    try:
                        status = json.loads(base.with_suffix(".json").read_text())
                        if status.get("run_id") != row["id"]:
                            continue
                        status.update(state="CANCELLED" if row["id"] in cancelled else "INTERRUPTED",
                                      timestamp=now)
                        tmp = base.with_suffix(".tmp")
                        tmp.write_text(json.dumps(status))
                        tmp.replace(base.with_suffix(".json"))
                        text = base.with_suffix(".log").read_text(errors="replace")
                    except (OSError, ValueError):
                        continue
                    first = next(iter(json.loads(row["diagnostics"] or "[]")), None)
                    details = merge_diagnostics(text, first)
                    db.execute("UPDATE runs SET log=?,diagnostics=? WHERE id=?",
                               (zlib.compress(text.encode()), json.dumps(details), row["id"]))
            db.executemany("""UPDATE runs SET state='CANCELLED',finished=?,duration_ms=max(0,?-started)*1000,
                               summary='Cancelled by user' WHERE id=? AND state='RUNNING'""",
                            [(now, now, rid) for rid in cancelled])
            db.execute("""UPDATE runs SET state='INTERRUPTED',finished=?,duration_ms=max(0,?-started)*1000,
                          summary='Verifier restarted before completion' WHERE state='RUNNING'""",
                       (now, now))
            db.execute("""UPDATE jobs SET state=CASE WHEN cancel_requested=1 THEN 'CANCELLED'
                          WHEN request IS NULL THEN 'QUEUED'
                          ELSE 'INTERRUPTED' END WHERE state='RUNNING'""")

    @staticmethod
    def _next_job(db, worker, tip):
        manual = getattr(worker, "queue_policy", "all") == "manual"
        job = db.execute(f"""SELECT * FROM jobs WHERE project=? AND state='QUEUED'
                             AND (NOT ? OR request IS NOT NULL)
                             ORDER BY {ORDER} LIMIT 1""", (worker.ident, manual)).fetchone()
        if job or manual:
            return job
        # Only retry the newest failed automatic check while it is still the branch tip.
        job = db.execute("""SELECT * FROM jobs WHERE project=? AND sha=?
                            ORDER BY seq DESC LIMIT 1""", (worker.ident, tip)).fetchone()
        if (not job or job["request"] or job["state"] != "FAIL" or job["attempt"] >= 3
                or job["due"] < 0 or job["due"] > time.time()):
            return None
        return job

    def claim(self, worker, tip):
        with self.db(True) as db:
            while True:
                job = self._next_job(db, worker, tip)
                if not job:
                    return None
                try:
                    worker.job_snapshot = _load_snapshot(db, job)
                    if worker.job_snapshot is None:
                        options = json.loads(job["options"] or "{}")
                        worker.job_options = (worker.resolve_options(options) if hasattr(worker, "resolve_options")
                                              else DEFAULT_OPTIONS | options)
                    else:
                        worker.job_options = worker.job_snapshot["options"].copy()
                    if hasattr(worker, "apply_job_snapshot"):
                        worker.apply_job_snapshot(worker.job_snapshot)
                    break
                except ValueError:
                    # Never downgrade a damaged snapshot to current branch defaults,
                    # or copy a private input from an exception into a ticket error.
                    worker.job_snapshot = None
                    db.execute("UPDATE jobs SET state='ERROR',error='Invalid job inputs' WHERE seq=?",
                               (job["seq"],))
            worker.retry_from = job["run_id"] or job["retry_from"]
            worker.recovered_from = None
            if job["run_id"] and db.execute(
                    "SELECT 1 FROM runs WHERE id=? AND state='INTERRUPTED'", (job["run_id"],)).fetchone():
                worker.recovered_from = job["run_id"]
            run_id = secrets.token_hex(16)
            db.execute("""UPDATE jobs SET state='RUNNING',attempt=attempt+1,run_id=? WHERE seq=?""",
                       (run_id, job["seq"]))
            db.execute("""INSERT INTO runs(id,project,repo,branch,sha,subject,request,attempt,
                          state,started,stage,options,job_id,retry_from)
                          VALUES(?,?,?,?,?,?,?,?,'RUNNING',?,'checkout',?,?,?)""",
                       (run_id, worker.ident, worker.repo, worker.branch, job["sha"], job["subject"],
                        job["request"], job["attempt"] + 1, int(time.time()), json.dumps(worker.job_options),
                        job["job_id"], worker.retry_from))
            db.execute("INSERT INTO run_limits VALUES(?,?)", (run_id, json.dumps(worker.limits)))
            return run_id, job["sha"], job["attempt"] + 1

    def job_snapshot(self, run_id):
        """Private inputs for local review only. Never serialize these into a report."""
        with self.db() as db:
            run = db.execute("SELECT job_id,project,sha FROM runs WHERE id=?", (run_id,)).fetchone()
            return _load_snapshot(db, run) if run else None

    def save_evidence(self, run_id, info):
        payload = zlib.compress(json.dumps(info).encode())
        with self.db(True) as db:
            db.execute("INSERT OR REPLACE INTO evidence VALUES(?,?)", (run_id, payload))

    def evidence(self, run_id):
        with self.db() as db:
            row = db.execute("SELECT data FROM evidence WHERE run_id=?", (run_id,)).fetchone()
            return json.loads(zlib.decompress(row[0])) if row else None

    def dependencies(self, run_id, info):
        with self.db(True) as db:
            db.execute("INSERT OR REPLACE INTO run_dependencies VALUES(?,?)", (run_id, json.dumps(info)))

    def update_limits(self, run_id, limits):
        with self.db(True) as db:
            db.execute("UPDATE run_limits SET settings=? WHERE run_id=?", (json.dumps(limits), run_id))

    def stage(self, run_id, stage, execution=None):
        with self.db(True) as db:
            db.execute("UPDATE runs SET stage=?,execution=COALESCE(?,execution) WHERE id=?",
                       (stage, json.dumps(execution) if execution is not None else None, run_id))

    def rotate_log(self, run_id, first_error):
        # Persist before discarding bytes, so verifier recovery retains the first error too.
        with self.db(True) as db:
            db.execute("""UPDATE runs SET log_truncated=1, diagnostics=?
                          WHERE id=? AND state='RUNNING'""",
                       (json.dumps([first_error] if first_error else []), run_id))

    def finish(self, run_id, state, elapsed, text, audit, summary, *, failure=None,
               first_error=None, work_root=None):
        log = zlib.compress(text.encode())
        report = zlib.compress(json.dumps(audit, ensure_ascii=False).encode()) if audit else None
        details = merge_diagnostics(text, first_error, work_root)
        first = next((d for d in details if d["level"] == "error"), None)
        if state == "FAIL" and first and (not failure or failure["kind"] == "lean_error"):
            summary = "{file}:{line}:{column} {message}".format(**first) if first["file"] else first["message"]
        with self.db(True) as db:
            # A cancellation accepted while the worker was finalizing wins.
            if state != "CANCELLED" and db.execute(
                    "SELECT 1 FROM jobs WHERE run_id=? AND cancel_requested=1", (run_id,)).fetchone():
                state, summary = "CANCELLED", "Cancelled by user"
                log = zlib.compress((text + "\nCANCELLED  Cancelled by user\n").encode())
            db.execute("""UPDATE runs SET state=?,finished=?,duration_ms=?,log=?,audit=?,
                          diagnostics=?,summary=?,failure=? WHERE id=?""",
                       (state, int(time.time()), elapsed, log, report, json.dumps(details),
                        summary[:500], json.dumps(failure) if state == "FAIL" and failure else None, run_id))
            # A checker crash is terminal for this job. A manual retry creates a new job.
            crashed = (audit or {}).get("leanchecker_exit_code") in (139, -11)
            policy_failed = (failure or {}).get("kind") == "policy"
            db.execute("UPDATE jobs SET state=?,due=? WHERE run_id=?",
                       (state, -1 if crashed or policy_failed or state == "CANCELLED" else time.time() + 300, run_id))
            return state

    @staticmethod
    def _history_where(params, *, finished=False):
        values, clauses = [], []
        if finished:
            clauses.extend(["state IN ('PASS','FAIL','INTERRUPTED','CANCELLED')", "finished IS NOT NULL"])
        for field in ("repo", "branch", "state"):
            if params.get(field):
                clauses.append(field + "=?")
                values.append(params[field])
        if params.get("sha"):
            if not re.fullmatch("[a-fA-F0-9]{1,40}", params["sha"]):
                raise ValueError("Invalid SHA prefix")
            clauses.append("sha GLOB ?")
            values.append(params["sha"].lower() + "*")
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        return where, values

    def has_run(self, project, run_id):
        if not isinstance(run_id, str) or not re.fullmatch("[0-9a-f]{32}", run_id):
            return False
        with self.db() as db:
            return db.execute("SELECT 1 FROM runs WHERE project=? AND id=?",
                              (project, run_id)).fetchone() is not None

    def clear_history(self, filters, key, token=None):
        """Preview completed runs or remove exactly the set previously confirmed."""
        if (not isinstance(filters, dict) or filters.keys() - {"repo", "branch", "state", "sha"}
                or any(not isinstance(v, str) or not v or v.strip() != v or len(v) > 160
                       or any(ord(c) < 32 for c in v) for v in filters.values())
                or ("repo" in filters and not re.fullmatch(r"[\w-]+/[\w.-]+", filters["repo"], re.ASCII))
                or ("state" in filters and filters["state"] not in
                    ("PASS", "FAIL", "INTERRUPTED", "RUNNING", "CANCELLED"))):
            raise ValueError("Invalid history filters")
        where, values = self._history_where(filters, finished=True)
        digest = hmac.new(key, json.dumps(filters, sort_keys=True).encode(), "sha256")
        # Confirmation takes the write lock before collecting IDs. The same
        # selection backs all statements, including histories larger than one page.
        with self.db(write=token is not None) as db:
            db.execute("CREATE TEMP TABLE selection (id TEXT PRIMARY KEY, job_id TEXT) WITHOUT ROWID")
            db.execute("INSERT INTO selection SELECT id,job_id FROM runs" + where, values)
            count = 0
            for row in db.execute("SELECT id FROM selection ORDER BY id"):
                digest.update(b"\0" + row["id"].encode())
                count += 1
            if token is None:
                return {"count": count, "token": digest.hexdigest()}
            if not hmac.compare_digest(token, digest.hexdigest()):
                raise ValueError("History changed or confirmation expired. Preview again.")
            db.execute("""UPDATE jobs SET run_id=NULL,error='Verification history was cleared'
                          WHERE run_id IN (SELECT id FROM selection)""")
            db.execute("DELETE FROM run_limits WHERE run_id IN (SELECT id FROM selection)")
            db.execute("DELETE FROM run_dependencies WHERE run_id IN (SELECT id FROM selection)")
            db.execute("DELETE FROM evidence WHERE run_id IN (SELECT id FROM selection)")
            db.execute("DELETE FROM shares WHERE run_id IN (SELECT id FROM selection)")
            db.execute("DELETE FROM runs WHERE id IN (SELECT id FROM selection)")
            # One snapshot serves every attempt. A restart or a pending automatic
            # retry may still need it even after the final visible run is cleared.
            # Leave the job ID intact so a missing payload can never mean legacy.
            db.execute("""DELETE FROM job_snapshots
                          WHERE job_id IN (SELECT job_id FROM selection WHERE job_id IS NOT NULL)
                            AND NOT EXISTS (SELECT 1 FROM runs WHERE runs.job_id=job_snapshots.job_id)
                            AND EXISTS (
                                SELECT 1 FROM jobs AS j WHERE j.job_id=job_snapshots.job_id
                                AND j.state IN ('PASS','FAIL','INTERRUPTED','CANCELLED','ERROR')
                                AND NOT (j.state='FAIL' AND j.request IS NULL AND j.attempt<3 AND j.due>=0
                                         AND NOT EXISTS (SELECT 1 FROM jobs AS newer
                                             WHERE newer.project=j.project AND newer.sha=j.sha AND newer.seq>j.seq))
                            )""")
            return {"deleted": count}

    def history(self, params):
        where, values = self._history_where(params)
        limit = max(1, min(100, int(params.get("limit", 20))))
        offset = max(0, min(2**31, int(params.get("offset", 0))))
        with self.db() as db:
            total = db.execute("SELECT count(*) FROM runs" + where, values).fetchone()[0]
            rows = db.execute("SELECT " + FIELDS + ",audit IS NOT NULL AS has_audit FROM runs" + where +
                              " ORDER BY rowid DESC LIMIT ? OFFSET ?", values + [limit, offset])
            branches = db.execute("SELECT DISTINCT repo,branch FROM runs ORDER BY repo,branch")
            return dict(runs=[timed(row) | {"has_audit": bool(row["has_audit"])} for row in rows],
                        total=total, branches=list(map(dict, branches)))

    def latest_full(self, project, sha):
        """A targeted or quick check cannot replace a full-project result."""
        with self.db() as db:
            for row in db.execute("SELECT " + FIELDS + " FROM runs WHERE project=? AND sha=? "
                                  "AND finished IS NOT NULL ORDER BY rowid DESC", (project, sha)):
                options = json.loads(row["options"] or "{}")
                if options.get("mode") in ("full", "paper") and not options.get("targets"):
                    return timed(row)
        return None

    def comparison_pair(self, base, head):
        with self.db() as db:
            rows = db.execute("SELECT id,sha,repo,branch,state,duration_ms,options,audit "
                              "FROM runs WHERE id IN (?,?)", (base, head))
            runs = {r["id"]: dict(r) for r in rows}
        if len(runs) != 2:
            return None
        if any(runs[base][key] != runs[head][key] for key in ("repo", "branch")):
            raise ValueError("Select runs from the same repository and branch")
        for run in runs.values():
            if not run["audit"] or run["state"] == "RUNNING":
                raise ValueError("No declaration audit for this run")
            run["options"] = json.loads(run["options"] or "{}")
            run["audit"] = json.loads(zlib.decompress(run["audit"]))
        return runs[base], runs[head]

    def audit_record(self, run_id, *, include_audit=True):
        """Read only theorem evidence, never inflate build logs on a browser query."""
        fields = "id,sha,repo,branch,state" + (",audit" if include_audit else "")
        with self.db() as db:
            row = db.execute("SELECT " + fields + " FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            return None
        result = dict(row)
        if include_audit:
            if not row["audit"]:
                raise ValueError("No declaration audit for this run")
            result["audit"] = json.loads(zlib.decompress(row["audit"]))
        return result

    def detail(self, run_id):
        with self.db() as db:
            row = db.execute("SELECT " + FIELDS + """,project,log,audit,diagnostics,job_id,retry_from,scope_digest
                             FROM runs LEFT JOIN job_snapshots USING(job_id) WHERE id=?""", (run_id,)).fetchone()
            if not row:
                return None
            detail = timed(row, detail=True)
            detail.pop("project")
            # Job input is authoritative. Never obtain scope from a mutable progress file.
            try:
                job = _load_snapshot(db, row)
                bound = verification_records.admission(job)
                if bound and (job["options"] != detail["options"] or job.get("repo") != detail["repo"]
                              or job.get("branch") != detail["branch"]):
                    bound = None
            except ValueError:
                bound = None  # Keep the old run readable without inventing missing evidence.
            limits = db.execute("SELECT settings FROM run_limits WHERE run_id=?", (run_id,)).fetchone()
            deps = db.execute("SELECT snapshot FROM run_dependencies WHERE run_id=?", (run_id,)).fetchone()
            log = zlib.decompress(row["log"]).decode() if row["log"] else ""
            items = json.loads(row["diagnostics"] or "[]")
            # Older releases stored just the header. Reconstruct only from retained output.
            if items and "context" not in items[0] and log:
                items = diagnostics(log) or items
            return detail | dict(admission=bound,
                dependencies_info=json.loads(deps[0]) if deps else None,
                limits=json.loads(limits[0]) if limits else None,
                log=log,
                audit=json.loads(zlib.decompress(row["audit"])) if row["audit"] else None,
                diagnostics=source_links(items, row["repo"], row["sha"]))
