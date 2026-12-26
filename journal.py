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
CREATE TABLE IF NOT EXISTS run_limits (run_id TEXT PRIMARY KEY, settings TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS run_dependencies (run_id TEXT PRIMARY KEY, snapshot TEXT NOT NULL);
PRAGMA user_version=3;
"""
FIELDS = ("id,repo,branch,sha,subject,request,attempt,state,started,finished,"
          "duration_ms,stage,summary")
DIAGNOSTIC = re.compile(
    r"^(?:(error|warning|info):\s*)?(?:\./)*(.+?\.lean):(\d+):(\d+):\s*"
    r"(?:(error|warning|info):\s*)?(.*)$", re.I)
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def diagnostics(text):
    items = []
    for line in ANSI.sub("", text).splitlines():
        match = DIAGNOSTIC.match(line)
        if match:
            level, path, row, column, inner, message = match.groups()
            items.append(dict(file=path, line=int(row), column=int(column),
                              level=(level or inner or "error").lower(), message=message))
    return items


def timed(row):
    result = dict(row)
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
            if conn.execute("PRAGMA user_version").fetchone()[0] < 3:
                conn.executescript(SCHEMA)
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        finally:
            conn.close()

    def tip(self, project):
        with self.db() as db:
            return db.execute("SELECT sha,generation FROM tips WHERE project=?", (project,)).fetchone()

    def enqueue(self, project, sha):
        ticket = secrets.token_hex(16)
        with self.db(True) as db:
            db.execute("INSERT INTO jobs(project,sha,state,request) VALUES(?,?,'REQUESTED',?)",
                       (project, sha, ticket))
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
            elif result["state"] in ("PASS", "FAIL", "INTERRUPTED") and result["run_id"] is None:
                # Keep the job's terminal state for scheduling, but a request
                # can no longer be resolved to a report after history cleanup.
                result.update(state="ERROR", error="Verification history was cleared")
            return result

    def requested(self, project):
        with self.db() as db:
            return db.execute("SELECT seq,sha FROM jobs WHERE project=? AND state='REQUESTED' ORDER BY seq",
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

    def publish(self, project, sha, generation, commits, requests):
        """Advance the observed ref and publish all jobs together, after Git pins them."""
        with self.db(True) as db:
            db.execute("INSERT OR REPLACE INTO tips VALUES(?,?,?)", (project, sha, generation))
            db.executemany("UPDATE jobs SET subject=?,state='QUEUED' WHERE seq=? AND state='REQUESTED'",
                           requests)
            db.executemany("INSERT INTO jobs(project,sha,subject,state) VALUES(?,?,?,'QUEUED')",
                           [(project, commit, subject) for commit, subject in commits])

    def pending(self, project):
        with self.db() as db:
            return db.execute("""SELECT COUNT(*) FROM jobs WHERE project=?
                AND state IN ('QUEUED','RUNNING','REQUESTED')""", (project,)).fetchone()[0]

    def recover(self, reports=None):
        """There is one verifier. A surviving RUNNING row belongs to a stopped process."""
        now = int(time.time())
        with self.db(True) as db:
            if reports:
                for row in db.execute("SELECT id,project FROM runs WHERE state='RUNNING'"):
                    # Recover the last available lines if they still belong to this run.
                    if not re.fullmatch("[0-9a-f]{20}", row["project"]):
                        continue
                    base = Path(reports) / row["project"]
                    try:
                        status = json.loads(base.with_suffix(".json").read_text())
                        if status.get("run_id") != row["id"]:
                            continue
                        status.update(state="INTERRUPTED", timestamp=now)
                        tmp = base.with_suffix(".tmp")
                        tmp.write_text(json.dumps(status))
                        tmp.replace(base.with_suffix(".json"))
                        text = base.with_suffix(".log").read_text(errors="replace")
                    except (OSError, ValueError):
                        continue
                    db.execute("UPDATE runs SET log=?,diagnostics=? WHERE id=?",
                               (zlib.compress(text.encode()), json.dumps(diagnostics(text)), row["id"]))
            db.execute("""UPDATE runs SET state='INTERRUPTED',finished=?,duration_ms=max(0,?-started)*1000,
                          summary='Verifier restarted before completion' WHERE state='RUNNING'""",
                       (now, now))
            db.execute("""UPDATE jobs SET state=CASE WHEN request IS NULL THEN 'QUEUED'
                          ELSE 'INTERRUPTED' END WHERE state='RUNNING'""")

    def claim(self, worker, tip):
        with self.db(True) as db:
            job = db.execute("""SELECT * FROM jobs WHERE project=? AND state='QUEUED'
                                ORDER BY (request IS NOT NULL) DESC,seq LIMIT 1""",
                             (worker.ident,)).fetchone()
            if not job:
                # Only retry the newest failed automatic check while it is still the branch tip.
                job = db.execute("""SELECT * FROM jobs WHERE project=? AND sha=?
                                    ORDER BY seq DESC LIMIT 1""", (worker.ident, tip)).fetchone()
                if (not job or job["request"] or job["state"] != "FAIL" or job["attempt"] >= 3
                        or job["due"] < 0 or job["due"] > time.time()):
                    return None
            run_id = secrets.token_hex(16)
            db.execute("""UPDATE jobs SET state='RUNNING',attempt=attempt+1,run_id=? WHERE seq=?""",
                       (run_id, job["seq"]))
            db.execute("""INSERT INTO runs(id,project,repo,branch,sha,subject,request,attempt,
                          state,started,stage) VALUES(?,?,?,?,?,?,?,?,'RUNNING',?,'checkout')""",
                       (run_id, worker.ident, worker.repo, worker.branch, job["sha"], job["subject"],
                        job["request"], job["attempt"] + 1, int(time.time())))
            db.execute("INSERT INTO run_limits VALUES(?,?)", (run_id, json.dumps(worker.limits)))
            return run_id, job["sha"], job["attempt"] + 1

    def dependencies(self, run_id, info):
        with self.db(True) as db:
            db.execute("INSERT OR REPLACE INTO run_dependencies VALUES(?,?)", (run_id, json.dumps(info)))

    def update_limits(self, run_id, limits):
        with self.db(True) as db:
            db.execute("UPDATE run_limits SET settings=? WHERE run_id=?", (json.dumps(limits), run_id))

    def stage(self, run_id, stage):
        with self.db(True) as db:
            db.execute("UPDATE runs SET stage=? WHERE id=?", (stage, run_id))

    def finish(self, run_id, state, elapsed, text, audit, summary):
        log = zlib.compress(text.encode())
        report = zlib.compress(json.dumps(audit, ensure_ascii=False).encode()) if audit else None
        details = diagnostics(text)
        first = next((d for d in details if d["level"] == "error"), None)
        if state == "FAIL" and first:
            summary = "{file}:{line}:{column} {message}".format(**first)
        with self.db(True) as db:
            db.execute("""UPDATE runs SET state=?,finished=?,duration_ms=?,log=?,audit=?,
                          diagnostics=?,summary=? WHERE id=?""",
                       (state, int(time.time()), elapsed, log, report, json.dumps(details),
                        summary[:500], run_id))
            # A checker crash is terminal for this job. A manual retry creates a new job.
            crashed = (audit or {}).get("leanchecker_exit_code") in (139, -11)
            db.execute("UPDATE jobs SET state=?,due=? WHERE run_id=?",
                       (state, -1 if crashed else time.time() + 300, run_id))

    @staticmethod
    def _history_where(params, *, finished=False):
        values, clauses = [], []
        if finished:
            clauses.extend(["state IN ('PASS','FAIL','INTERRUPTED')", "finished IS NOT NULL"])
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

    def clear_history(self, filters, key, token=None):
        """Preview completed runs or remove exactly the set previously confirmed."""
        if (not isinstance(filters, dict) or filters.keys() - {"repo", "branch", "state", "sha"}
                or any(not isinstance(v, str) or not v or v.strip() != v or len(v) > 160
                       or any(ord(c) < 32 for c in v) for v in filters.values())
                or ("repo" in filters and not re.fullmatch(r"[\w-]+/[\w.-]+", filters["repo"], re.ASCII))
                or ("state" in filters and filters["state"] not in ("PASS", "FAIL", "INTERRUPTED", "RUNNING"))):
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
            db.execute("UPDATE jobs SET run_id=NULL WHERE run_id IN (SELECT id FROM selection)")
            db.execute("DELETE FROM run_limits WHERE run_id IN (SELECT id FROM selection)")
            db.execute("DELETE FROM run_dependencies WHERE run_id IN (SELECT id FROM selection)")
            db.execute("DELETE FROM runs WHERE id IN (SELECT id FROM selection)")
            return {"deleted": count}

    def history(self, params):
        where, values = self._history_where(params)
        limit = max(1, min(100, int(params.get("limit", 20))))
        offset = max(0, min(2**31, int(params.get("offset", 0))))
        with self.db() as db:
            total = db.execute("SELECT count(*) FROM runs" + where, values).fetchone()[0]
            rows = db.execute("SELECT " + FIELDS + " FROM runs" + where +
                              " ORDER BY rowid DESC LIMIT ? OFFSET ?", values + [limit, offset])
            branches = db.execute("SELECT DISTINCT repo,branch FROM runs ORDER BY repo,branch")
            return dict(runs=[timed(row) for row in rows], total=total, branches=list(map(dict, branches)))

    def detail(self, run_id):
        with self.db() as db:
            row = db.execute("SELECT " + FIELDS + ",log,audit,diagnostics FROM runs WHERE id=?",
                             (run_id,)).fetchone()
            if not row:
                return None
            limits = db.execute("SELECT settings FROM run_limits WHERE run_id=?", (run_id,)).fetchone()
            deps = db.execute("SELECT snapshot FROM run_dependencies WHERE run_id=?", (run_id,)).fetchone()
            return timed(row) | dict(
                dependencies_info=json.loads(deps[0]) if deps else None,
                limits=json.loads(limits[0]) if limits else None,
                log=zlib.decompress(row["log"]).decode() if row["log"] else "",
                audit=json.loads(zlib.decompress(row["audit"])) if row["audit"] else None,
                diagnostics=json.loads(row["diagnostics"] or "[]"))
