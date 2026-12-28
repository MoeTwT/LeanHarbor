"""Durable commit queue, exact-SHA requests and per-attempt verification reports."""
from contextlib import contextmanager
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
import zlib

from lake_sources import path_packages
from lean_diagnostics import MAX_ITEMS, diagnostics, github_source_url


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
"""
FIELDS = ("id,repo,branch,sha,subject,request,attempt,state,started,finished,"
          "duration_ms,stage,summary,options,failure,log_truncated,execution")
# Manual requests normally precede automatic commits. Explicit moves transfer
# ordering keys rather than changing seq (which is also a sync ticket ID).
# Shift positive SQLite rowids into the nonpositive range for manual tickets.
ORDER = f"COALESCE(position,CASE WHEN request IS NULL THEN seq ELSE seq-{2**63 - 1} END)"
DEFAULT_OPTIONS = {"mode": "inherit", "targets": "", "fail_fast": True}


def _package_source(work, roots, file):
    # Lake may report a path relative to the package that emitted the diagnostic.
    # Resolve only unambiguous, real sources inside this checkout.
    if not file.endswith(".lean") or Path(file).is_absolute() or ".." in Path(file).parts:
        return file
    matches = []
    for base in (work, *roots):
        path = base / file
        if path.is_file() and path.resolve() == work.resolve() / path.relative_to(work):
            matches.append(path.relative_to(work).as_posix())
            if len(matches) > 1:
                break
    return matches[0] if len(matches) == 1 else None


def merge_diagnostics(text, first_error=None, work_root=None):
    items = diagnostics(text)
    if first_error and first_error not in items:
        items.insert(0, dict(first_error))
        if len(items) > MAX_ITEMS:
            drop = next((i for i in reversed(range(len(items))) if items[i]["level"] != "error"), -1)
            items.pop(drop)
    if work_root and items:
        work = Path(work_root)
        try:
            roots = path_packages(work)
        except (OSError, ValueError, TypeError, RuntimeError):
            # A malformed manifest must not prevent recording the build failure.
            roots = []
        resolved = {}
        for item in items:
            original = item["file"]
            file = item["file"] = original.removeprefix(str(work) + "/")
            if not roots or original != file or not file:
                continue
            if file not in resolved:
                try:
                    resolved[file] = _package_source(work, roots, file)
                except (OSError, ValueError, RuntimeError):
                    resolved[file] = None
            if resolved[file] is None:
                item["source_unresolved"] = True
            else:
                item["file"] = resolved[file]
    return items


def source_links(items, repo, sha):
    for item in items:
        if item.get("source_unresolved"):
            continue
        url = github_source_url(repo, sha, item["file"], item["line"])
        if url:
            item["source_url"] = url
    return items


def timed(row):
    result = dict(row)
    result["execution"] = json.loads(result["execution"] or "null")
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
            if conn.execute("PRAGMA user_version").fetchone()[0] < 7:
                # Web, sync and verify may start simultaneously. Serialize DDL and
                # inspect columns inside the lock, including restored v1 journals.
                conn.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
                for table, additions in (
                    ("jobs", {"options": "TEXT", "position": "INTEGER",
                              "cancel_requested": "INTEGER NOT NULL DEFAULT 0"}),
                    ("runs", {"execution": "TEXT", "options": "TEXT", "failure": "TEXT", "log_truncated": "INTEGER DEFAULT 0"}),
                ):
                    columns = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
                    for name, spec in additions.items():
                        if name not in columns:
                            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {spec}")
                conn.execute("PRAGMA user_version=7")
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

    def enqueue(self, project, sha, options=None):
        ticket = secrets.token_hex(16)
        with self.db(True) as db:
            db.execute("INSERT INTO jobs(project,sha,state,request,options) VALUES(?,?,'REQUESTED',?,?)",
                       (project, sha, ticket, json.dumps(options or {})))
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
            return db.execute("SELECT seq,sha,options FROM jobs WHERE project=? AND state='REQUESTED' ORDER BY seq",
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

    def publish(self, project, sha, generation, commits, requests, policy="all"):
        """Advance the observed ref and publish all jobs together, after Git pins them."""
        if policy not in ("all", "latest", "hybrid", "manual"):
            raise ValueError("Unknown queue policy")
        with self.db(True) as db:
            db.execute("INSERT OR REPLACE INTO tips VALUES(?,?,?)", (project, sha, generation))
            db.executemany("""UPDATE jobs SET subject=?,state='QUEUED'
                              WHERE seq=? AND project=? AND state='REQUESTED'""",
                           [(subject, seq, project) for subject, seq in requests])
            if policy == "manual":
                db.execute("""UPDATE jobs SET state='CANCELLED',error='Manual queue policy'
                              WHERE project=? AND state='QUEUED' AND request IS NULL""", (project,))
                return
            if policy == "latest":
                db.execute("""UPDATE jobs SET state='CANCELLED',error='Superseded by new tip'
                              WHERE project=? AND state='QUEUED' AND request IS NULL AND sha<>?""",
                           (project, sha))
                # Repeated syncs (including a changed configuration generation)
                # must not enqueue the same pending branch tip twice.
                existing = db.execute("""SELECT 1 FROM jobs WHERE project=? AND state='QUEUED'
                                         AND request IS NULL AND sha=? LIMIT 1""", (project, sha)).fetchone()
                commits = [] if existing else [(c, title) for c, title in commits if c == sha][:1]
            db.executemany("INSERT INTO jobs(project,sha,subject,state) VALUES(?,?,?,'QUEUED')",
                           [(project, commit, subject) for commit, subject in commits])
            # Only automatic jobs carry policy overrides. Re-evaluate them even
            # when the branch policy changed without a new commit.
            db.execute("""UPDATE jobs SET options=CASE WHEN sha=? THEN NULL ELSE ? END
                          WHERE project=? AND state='QUEUED' AND request IS NULL""",
                       (sha, json.dumps({"mode": "quick"}) if policy == "hybrid" else None, project))

    def queue(self, project):
        with self.db() as db:
            rows = db.execute(f"""SELECT seq,sha,subject,state,request,run_id,cancel_requested,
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

    def claim(self, worker, tip):
        with self.db(True) as db:
            manual = getattr(worker, "queue_policy", "all") == "manual"
            job = db.execute(f"""SELECT * FROM jobs WHERE project=? AND state='QUEUED'
                                 AND (NOT ? OR request IS NOT NULL)
                                 ORDER BY {ORDER} LIMIT 1""", (worker.ident, manual)).fetchone()
            if not job and manual:
                return None
            if not job:
                # Only retry the newest failed automatic check while it is still the branch tip.
                job = db.execute("""SELECT * FROM jobs WHERE project=? AND sha=?
                                    ORDER BY seq DESC LIMIT 1""", (worker.ident, tip)).fetchone()
                if (not job or job["request"] or job["state"] != "FAIL" or job["attempt"] >= 3
                        or job["due"] < 0 or job["due"] > time.time()):
                    return None
            options = json.loads(job["options"] or "{}")
            worker.job_options = (worker.resolve_options(options) if hasattr(worker, "resolve_options")
                                  else DEFAULT_OPTIONS | options)
            worker.recovered_from = None
            if job["run_id"] and db.execute(
                    "SELECT 1 FROM runs WHERE id=? AND state='INTERRUPTED'", (job["run_id"],)).fetchone():
                worker.recovered_from = job["run_id"]
            run_id = secrets.token_hex(16)
            db.execute("""UPDATE jobs SET state='RUNNING',attempt=attempt+1,run_id=? WHERE seq=?""",
                       (run_id, job["seq"]))
            db.execute("""INSERT INTO runs(id,project,repo,branch,sha,subject,request,attempt,
                          state,started,stage,options) VALUES(?,?,?,?,?,?,?,?,'RUNNING',?,'checkout',?)""",
                       (run_id, worker.ident, worker.repo, worker.branch, job["sha"], job["subject"],
                        job["request"], job["attempt"] + 1, int(time.time()), json.dumps(worker.job_options)))
            db.execute("INSERT INTO run_limits VALUES(?,?)", (run_id, json.dumps(worker.limits)))
            return run_id, job["sha"], job["attempt"] + 1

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
            db.execute("CREATE TEMP TABLE selection (id TEXT PRIMARY KEY) WITHOUT ROWID")
            db.execute("INSERT INTO selection SELECT id FROM runs" + where, values)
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
            row = db.execute("SELECT " + FIELDS + ",log,audit,diagnostics FROM runs WHERE id=?",
                             (run_id,)).fetchone()
            if not row:
                return None
            limits = db.execute("SELECT settings FROM run_limits WHERE run_id=?", (run_id,)).fetchone()
            deps = db.execute("SELECT snapshot FROM run_dependencies WHERE run_id=?", (run_id,)).fetchone()
            log = zlib.decompress(row["log"]).decode() if row["log"] else ""
            items = json.loads(row["diagnostics"] or "[]")
            # Older releases stored just the header. Reconstruct only from retained output.
            if items and "context" not in items[0] and log:
                items = diagnostics(log) or items
            return timed(row) | dict(
                dependencies_info=json.loads(deps[0]) if deps else None,
                limits=json.loads(limits[0]) if limits else None,
                log=log,
                audit=json.loads(zlib.decompress(row["audit"])) if row["audit"] else None,
                diagnostics=source_links(items, row["repo"], row["sha"]))
