"""Expiring, revocable access to a fixed pair of anonymous report snapshots."""
import hashlib
import re
import secrets
import time

import reports


def _digest(secret):
    return hashlib.sha256(secret.encode("ascii")).hexdigest()


class NotFinished(ValueError):
    pass


def terminal(journal, run_id):
    if not isinstance(run_id, str) or not re.fullmatch("[0-9a-f]{32}", run_id):
        raise ValueError("Invalid run ID")
    run = journal.detail(run_id)
    if not run:
        return None
    if run["state"] == "RUNNING" or run["finished"] is None:
        raise NotFinished("Wait for verification to finish")
    return run


def create(journal, data):
    hours = data.get("hours")
    if set(data) != {"run_id", "hours"} or type(hours) is not int or not 1 <= hours <= 720:
        raise ValueError("Expected a lifetime of 1 to 720 hours")
    run = terminal(journal, data["run_id"])
    if not run:
        return None
    html = reports.render(run, "html", redacted=True)
    svg = reports.render(run, "svg", redacted=True)
    secret, ident = secrets.token_urlsafe(32), secrets.token_hex(16)
    now = int(time.time())
    expires = now + hours * 3600
    with journal.db(True) as db:
        db.execute("DELETE FROM shares WHERE expires<=?", (now,))
        if not db.execute("SELECT 1 FROM runs WHERE id=?", (run["id"],)).fetchone():
            return None
        if db.execute("SELECT count(*) FROM shares WHERE run_id=?", (run["id"],)).fetchone()[0] >= 32:
            raise ValueError("Revoke an existing link before creating another")
        db.execute("INSERT INTO shares(id,run_id,digest,created,expires,html,svg) VALUES(?,?,?,?,?,?,?)",
                   (ident, run["id"], _digest(secret), now, expires, html, svg))
    path = "/s/" + secret
    return dict(id=ident, expires=expires, path=path, badge_path=path + "/badge.svg")


def active(journal, run_id):
    with journal.db() as db:
        if not db.execute("SELECT 1 FROM runs WHERE id=? AND finished IS NOT NULL", (run_id,)).fetchone():
            return None
        return {"shares": [dict(row) for row in db.execute(
            "SELECT id,created,expires FROM shares WHERE run_id=? AND expires>? ORDER BY created DESC",
            (run_id, int(time.time())))]}


def revoke(journal, data):
    if set(data) != {"run_id", "id"} or any(not isinstance(v, str) or not re.fullmatch("[a-f0-9]{32}", v)
                                            for v in data.values()):
        raise ValueError("Invalid share identifiers")
    with journal.db(True) as db:
        changed = db.execute("DELETE FROM shares WHERE id=? AND run_id=?", (data["id"], data["run_id"]))
        return {"ok": True} if changed.rowcount else None


def resolve(journal, secret, badge):
    with journal.db() as db:
        column = "svg" if badge else "html"
        row = db.execute(f"SELECT {column} FROM shares JOIN runs ON runs.id=shares.run_id "
                         "WHERE digest=? AND expires>?", (_digest(secret), int(time.time()))).fetchone()
        return row[0] if row else None
