import http.client
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import dashboard
from harbor import Scheduler, run


class TestDashboard(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(tmp) / "projects.json"
        self.enterContext(patch.object(dashboard, "REGISTRY", self.path))
        self.enterContext(patch.object(dashboard, "PASSWORD", "temporary-test-pass"))
        self.enterContext(patch.dict(os.environ, {"REPO": "OWNER/REPO", "REPORT_ROOT": tmp}))
        self.server = dashboard.ThreadingHTTPServer(("127.0.0.1", 0), dashboard.Handler)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.cookie = ""

    def test_sha_in_inherited_target_is_rejected_before_enqueue(self):
        sha = "51ba7cb0" + "a" * 32
        worker = dashboard.from_project(dashboard.normalize(dict(repo="Example/Proof", targets="51ba7cb0")))
        with self.assertRaisesRegex(ValueError, "Lake target"):
            dashboard.request_options(worker, {}, sha)
        self.assertEqual(dashboard.request_options(worker, {"targets": "Demo"}, sha), {"targets": "Demo"})

    def request(self, action, data=None, code=200, csrf=True):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=3)
        headers = {"Cookie": self.cookie, "Content-Type": "application/json"}
        if getattr(self, "token", None):
            headers["Authorization"] = "Bearer " + self.token
        if csrf:
            headers["X-LeanHarbor"] = "1"
        conn.request("GET" if data is None else "POST", "/api/" + action,
                     json.dumps(data) if data is not None else None, headers)
        response = conn.getresponse()
        body = json.loads(response.read())
        conn.close()
        self.assertEqual(response.status, code, body)
        if response.getheader("Set-Cookie"):
            self.cookie = response.getheader("Set-Cookie").split(";")[0]
        return body

    def login(self):
        self.request("login", {"password": dashboard.PASSWORD})

    def test_cache_is_session_only_and_executed_by_idle_verifier(self):
        import work_cache
        data = dict(id="0" * 20, action="scan")
        self.request("cache", data, code=401)
        self.login()
        self.request("cache", data, csrf=False, code=403)
        self.request("cache", data, code=400)
        project = self.request("add", {"repo": "Example/Cache"})
        data.update(id=project["id"])
        self.token = "x" * 32
        with patch.object(dashboard, "API_TOKEN", self.token):
            self.request("cache", data, code=403)
            self.request("v1/cache", data, code=404)
        self.token = ""
        self.assertEqual(self.request("cache", data)["state"], "offline")
        base = self.path.parent
        worker = work_cache.Worker(base, base, base / "data")
        item = worker.root / data["id"] / ".lake/build"
        item.mkdir(parents=True)
        (item / "test.olean").write_bytes(b"test")
        worker.poll([data["id"]])
        dashboard.record(base / "verifier-memory.json", "LIVE", cache_epoch=worker.heartbeat())
        scan = self.request("cache", data)
        worker.poll([data["id"]])
        result = self.request("cache", dict(data, action="status", request=scan["request"]))
        self.assertEqual(result["state"], "ready")
        self.assertGreater(result["usage"]["build"], 0)
        job = self.request("cache", dict(data, action="clear", scope="build", token=result["token"]))
        self.assertTrue(item.exists())
        worker.poll([data["id"]])
        self.assertFalse(item.exists())
        self.assertEqual(self.request("cache", dict(data, action="status", request=job["request"]))["state"], "done")
        self.assertTrue(self.path.is_file())

    def test_deadline_requires_session_and_current_run(self):
        self.request("deadline", {}, code=401)
        self.login()
        self.request("deadline", {}, code=403, csrf=False)
        entry = self.request("add", {"repo": "test/demo"})
        self.request("deadline", entry, code=400)
        from harbor import record
        import time
        worker = dashboard.from_project(dashboard.projects(self.path)[0])
        record(worker.result, "RUNNING", run_id="a"*32, stage="replay",
               timing=dict(revision=0, started=time.time()-300, replay_started=time.time()-100))
        data = dict(id=worker.ident, run_id="a"*32, revision=0, timeout_seconds=900,
                    replay_timeout_seconds=None)
        self.request("deadline", data | {"timeout_seconds": 120}, code=400)
        self.request("deadline", data | {"replay_timeout_seconds": 60}, code=400)
        self.assertEqual(self.request("deadline", data, code=202)["revision"], 1)
        self.request("deadline", data, code=400)

    def test_public_snapshots_and_private_reports(self):
        import hashlib
        from journal import Journal
        from unittest.mock import patch
        import time

        self.enterContext(patch.dict(os.environ, JOURNAL_ROOT=str(self.path.parent)))
        self.login()
        self.request("add", {"repo": "Private/Research"})
        worker = dashboard.from_project(dashboard.projects(self.path)[0])
        journal, sha = worker.journal, "a"*40
        journal.publish(worker.ident, sha, "", [(sha, "secret subject")], [])
        rid, _, _ = journal.claim(worker, sha)
        data = dict(run_id=rid, hours=1)
        self.request("share", data, code=409)
        self.request("export/" + rid, code=409)
        journal.finish(rid, "FAIL", 123, "LOG_SECRET", None, "FAIL_SECRET")
        journal.save_evidence(rid, {"version": "0.9.0", "toolchain": "leanprover/lean4:v4.37.1"})

        def get(path, code=200, auth=None):
            conn = http.client.HTTPConnection(*self.server.server_address, timeout=4)
            conn.request("GET", path, headers=auth or {})
            response = conn.getresponse()
            body = response.read()
            conn.close()
            self.assertEqual(response.status, code, body[:200])
            if code == 200:
                self.assertEqual(response.getheader("X-Content-SHA256"), hashlib.sha256(body).hexdigest())
                self.assertIn("sandbox", response.getheader("Content-Security-Policy"))
                self.assertEqual(response.getheader("Referrer-Policy"), "no-referrer")
                self.assertEqual(response.getheader("Cache-Control"), "no-store")
            return body

        base = "/api/export/" + rid
        get(base, 401)
        self.enterContext(patch.object(dashboard, "API_TOKEN", "x"*40))
        token = {"Authorization": "Bearer " + dashboard.API_TOKEN}
        for fmt in ("html", "md", "json", "svg"):
            output = get(base+"?format="+fmt, auth=token)
            for secret in (sha, rid, "Research", "LOG_SECRET", "FAIL_SECRET"):
                self.assertNotIn(secret.encode(), output)
        private = get(base+"?format=json&redacted=0", auth=token)
        self.assertIn(sha.encode(), private)
        self.assertNotIn(b"LOG_SECRET", private)
        self.assertEqual(json.loads(private)["report"]["environment"]["version"], "0.9.0")
        self.assertEqual(get(base+"?format=json&redacted=0", auth=token), private)
        for bad in ("?format=js", "?redacted=false", "?redacted=0&redacted=1"):
            get(base+bad, 400, token)
        get("/api/shares/"+rid, 403, token)
        self.token = dashboard.API_TOKEN
        self.request("share", data, code=403)
        self.token = None
        self.request("share", data, csrf=False, code=403)
        for bad in (0, True, "12", 721):
            self.request("share", dict(data, hours=bad), code=400)
        self.request("share", data | {"redacted": False}, code=400)
        link = self.request("share", data)
        secret = link["path"].split("/")[-1]
        listing = self.request("shares/"+rid)["shares"]
        self.assertEqual(listing[0]["id"], link["id"])
        self.assertNotIn(secret, json.dumps(listing))
        with journal.db() as db:
            self.assertNotIn(secret, str(tuple(db.execute("SELECT * FROM shares").fetchone())))
        self.assertEqual(get(link["path"]), get(base+"?format=html", auth=token))
        self.assertTrue(get(link["badge_path"]).startswith(b"<svg"))
        get(link["path"]+"?redacted=0", 404)
        with patch.object(time, "time", return_value=link["expires"]):
            get(link["badge_path"], 404)
            self.assertFalse(self.request("shares/"+rid)["shares"])
        revoke = dict(run_id=rid, id=link["id"])
        self.request("revoke", revoke | {"run_id": "b"*32}, code=404)
        self.request("revoke", revoke)
        get(link["path"], 404)
        get(link["badge_path"], 404)
        new = self.request("share", data)
        filters = {"sha": sha}
        preview = journal.clear_history(filters, b"key")
        journal.clear_history(filters, b"key", preview["token"])
        get(new["path"], 404)
        self.assertIsNone(Journal().evidence(rid))
        with journal.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM shares").fetchone()[0], 0)

    def test_idle_verifier_memory(self):
        from harbor import record
        self.login()
        self.assertIsNone(self.request("state")["verifier_memory"])
        path = self.path.with_name("verifier-memory.json")
        record(path, "LIVE", memory_bytes=123, memory_limit_bytes=12<<30, limit_status="limited")
        self.assertEqual(self.request("state")["verifier_memory"]["memory_limit_bytes"], 12<<30)
        self.request("add", {"repo": "test/demo"})
        data = self.request("state")
        self.assertEqual(data["projects"][0]["verifier_memory"], data["verifier_memory"])
        with patch.object(dashboard.time, "time", return_value=data["verifier_memory"]["timestamp"]+36):
            self.assertIsNone(dashboard.verifier_memory())
        path.write_text("[]")
        self.assertIsNone(dashboard.verifier_memory())

    def test_live_replay_uses_shared_memory_and_keeps_history(self):
        from harbor import record
        self.login()
        self.enterContext(patch.dict(os.environ, JOURNAL_ROOT=str(self.path.parent)))
        self.request("add", {"repo": "Example/Memory"})
        worker = dashboard.from_project(dashboard.projects(self.path)[0])
        sha = "c"*40
        worker.journal.publish(worker.ident, sha, "", [(sha, "Replay")], [])
        rid, _, _ = worker.journal.claim(worker, sha)
        worker.journal.stage(rid, "replay")
        old = dict(memory_bytes=round(9.9*2**30), memory_limit_bytes=12<<30,
                   sampled_at=1234, rss_bytes=7<<30)
        execution = dict(reused=["audit"], resumed_from="ad"*16, stage_seconds={"build": 1})
        record(worker.result, "RUNNING", sha, run_id=rid, stage="replay", execution=execution,
               audit_progress=dict(phase="replay", replay=old))
        path = self.path.with_name("verifier-memory.json")
        record(path, "LIVE", memory_bytes=round(9.3*2**30), memory_limit_bytes=12<<30,
               limit_status="limited")
        state = self.request("state")
        snapshot = state["verifier_memory"]
        for run in (state["projects"][0]["result"], self.request("history/" + rid)):
            self.assertEqual(run["execution"], execution)
            replay = run["audit_progress"]["replay"]
            self.assertEqual(replay["memory_bytes"], snapshot["memory_bytes"])
            self.assertEqual(replay["memory_sampled_at"], snapshot["timestamp"])
            self.assertEqual(replay["sampled_at"], 1234)
            self.assertEqual(replay["rss_bytes"], old["rss_bytes"])
        with patch.object(dashboard.time, "time", return_value=snapshot["timestamp"]+9):
            stale = self.request("state")
            self.assertIsNone(stale["verifier_memory"])
            self.assertIsNone(stale["projects"][0]["result"]["audit_progress"]["replay"]["memory_bytes"])
        worker.journal.finish(rid, "PASS", 1, "", {"replay": old}, "")
        self.assertEqual(self.request("history/" + rid)["audit"]["replay"]["memory_bytes"], old["memory_bytes"])

    def test_about_and_version_policy(self):
        self.request("check-updates", {}, code=401)
        self.login()
        with patch.object(dashboard, "MIRROR_ROOT", self.path.parent):
            self.assertEqual(self.request("state")["about"]["version"], "1.1.4")
            self.request("check-updates", {}, code=403, csrf=False)
            self.request("check-updates", {}, code=202)
            self.assertTrue(self.request("state")["about"]["checking"])
            from harbor import record
            stamp = self.path.with_name("check-updates").stat().st_mtime_ns
            record(self.path.with_name("updates.json"), "DONE", requested=stamp)
            self.assertFalse(self.request("state")["about"]["checking"])
        data = {"repo": "test/demo"}
        item = self.request("add", data)
        row = self.request("state")["projects"][0]
        self.assertEqual(row["version_policy"], "pinned")
        self.request("edit", data | item | {"version_policy": "stable"})
        self.request("edit", data | item)
        updated = self.request("state")["projects"][0]
        self.assertEqual(updated["request"], row["request"])
        self.assertEqual(updated["version_policy"], "stable")
        self.request("edit", data | item | {"version_policy": "invalid"}, code=400)

    def test_resource_controls_and_legacy_edits(self):
        self.login()
        config = dict(repo="Example/Schedule")
        ident = self.request("add", config)
        old = self.request("state")["projects"][0]
        self.assertEqual(old["checkpoint_mode"], "off")
        self.assertTrue(old["schedule"]["allowed"])
        settings = dict(checkpoint_mode="reuse", schedule_timezone="Asia/Taipei",
                        day_build_threads="2", night_replay_threads="1",
                        min_memory_mib="4096", max_cpu_percent="80",
                        schedule_start="22:00", schedule_end="07:00")
        self.request("edit", config | ident | settings)
        self.request("edit", config | ident)
        current = self.request("state")["projects"][0]
        self.assertEqual({key: current[key] for key in settings}, settings)
        self.assertEqual(current["request"], old["request"])
        self.assertEqual(current["schedule"]["timezone"], "Asia/Taipei")
        for invalid in (dict(checkpoint_mode="always"), dict(schedule_timezone="Bad/Zone"),
                        dict(schedule_end=""), dict(day_build_threads=4), dict(max_cpu_percent="102")):
            self.request("edit", config | ident | invalid, code=400)
        self.assertEqual(dashboard.projects(self.path)[0]["checkpoint_mode"], "reuse")
        self.request("edit", config | ident | dashboard.scheduling.DEFAULTS | {"checkpoint_mode": "off"})
        self.assertTrue(self.request("state")["projects"][0]["schedule"]["allowed"])

    def test_theme_available_before_login(self):
        def asset(path):
            conn = http.client.HTTPConnection(*self.server.server_address, timeout=3)
            self.addCleanup(conn.close)
            conn.request("GET", path)
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            return response.read().decode()
        html = asset("/")
        self.assertLess(html.index('src="/theme.js"'), html.index('href="/ui.css"'))
        self.assertIn("prefers-color-scheme", asset("/theme.js"))
        self.assertIn('id="theme"', html)

    def test_access(self):
        self.request("state", code=401)
        self.request("add", {"repo": "Test/A"}, code=401)
        self.request("login", {"password": "incorrect"}, code=401)
        self.login()
        self.request("add", {"repo": "Test/A"}, code=403, csrf=False)
        token = self.cookie
        self.request("logout", {})
        self.cookie = token
        self.request("state", code=401)
        with patch.object(dashboard, "PASSWORD", ""):
            self.request("state", code=503)

    def test_history_cleanup_requires_browser_session_and_explicit_scope(self):
        self.enterContext(patch.dict(os.environ, JOURNAL_ROOT=str(self.path.parent)))
        self.token = "test-" * 10
        self.enterContext(patch.object(dashboard, "API_TOKEN", self.token))
        preview = {"filters": {}}
        clear = preview | {"token": "a" * 64}
        for path, body in (("history/preview", preview), ("history/clear", clear)):
            self.request(path, body, code=401)
        self.login()
        for path, body in (("history/preview", preview), ("history/clear", clear)):
            self.request(path, body, code=403)
            self.request(path, body, code=403, csrf=False)
        self.token = None
        self.request("history/preview", preview, code=403, csrf=False)
        self.request("history/clear", clear, code=403, csrf=False)
        for filters in (None, [], {"reop": "Test/One"}, {"offset": 2}, {"state": "BAD"},
                        {"branch": ""}, {"repo": False}, {"sha": "*"}, {"sha": ["a"]}):
            self.request("history/preview", {"filters": filters}, code=400)
            self.request("history/clear", clear | {"filters": filters}, code=400)
        self.request("history/preview", {}, code=400)
        self.request("history/clear", preview, code=400)
        self.request("history/clear", preview | {"token": None}, code=400)
        token = self.request("history/preview", preview)["token"]
        self.login()
        self.request("history/clear", preview | {"token": token}, code=400)

    def test_cleared_snapshot_hidden_before_verifier_cleanup(self):
        from harbor import purge_cleared_reports, record
        from leanharbor_client import Client, ClientError

        self.enterContext(patch.dict(os.environ, JOURNAL_ROOT=str(self.path.parent)))
        self.enterContext(patch.object(dashboard, "API_TOKEN", "x"*40))
        self.login()
        self.request("add", {"repo": "Example/Proof"})
        worker = dashboard.from_project(dashboard.projects(self.path)[0])
        journal, sha = worker.journal, "a"*40
        journal.publish(worker.ident, sha, "", [(sha, "first"), (sha, "next")], [])
        rid = journal.claim(worker, sha)[0]
        journal.finish(rid, "FAIL", 10, "old log", None, "failure")
        record(worker.result, "FAIL", sha, run_id=rid, stage="replay", audit_progress={"idle": 123})
        worker.logfile.write_text("old log")
        client = Client(("http://127.0.0.1:" + str(self.server.server_port), dashboard.API_TOKEN))
        endpoint = "state?id=" + worker.ident
        self.assertEqual(client.api(endpoint)["log"], "old log")
        self.assertEqual(client.projects()[0]["result"]["run_id"], rid)
        token = self.request("history/preview", {"filters": {}})["token"]
        self.request("history/clear", {"filters": {}, "token": token})
        self.assertEqual(client.history()["total"], 0)
        with self.assertRaises(ClientError):
            client.report(rid)
        self.assertEqual(client.projects()[0]["result"], {"state": "WAIT", "sha": None})
        self.assertEqual(client.api(endpoint)["log"], "")
        purge_cleared_reports(worker.result.parent, journal)
        self.assertFalse(worker.result.exists())
        self.assertFalse(worker.logfile.exists())
        new = journal.claim(worker, sha)[0]
        record(worker.result, "RUNNING", sha, run_id=new)
        worker.logfile.write_text("current log")
        purge_cleared_reports(worker.result.parent, journal)
        self.assertEqual(client.api(endpoint)["log"], "current log")

    def test_history_clear_across_pages_preserves_live_work(self):
        self.enterContext(patch.dict(os.environ, JOURNAL_ROOT=str(self.path.parent)))
        self.login()
        worker = dashboard.from_project({"repo": "Test/One"})
        journal = worker.journal
        sha = "ab" * 20
        journal.publish(worker.ident, sha, "gen", [(sha, "Proof")] * 25, [])
        for state in ["PASS"] * 21 + ["FAIL", "INTERRUPTED", "RUNNING"]:
            run, _, _ = journal.claim(worker, sha)
            journal.dependencies(run, {"lean": "v4.37.1"})
            if state != "RUNNING":
                journal.finish(run, state, 5, "log", {"ok": True}, "summary")
        worker.result.write_text(json.dumps({"state": "RUNNING", "run_id": run}))
        worker.logfile.write_text("live log")
        self.assertEqual(len(self.request("history")["runs"]), 20)
        self.assertEqual(self.request("history/preview", {"filters": {"state": "RUNNING"}})["count"], 0)
        filters = {"repo": worker.repo, "branch": worker.branch, "sha": "AB", "state": "PASS"}
        preview = self.request("history/preview", {"filters": filters})
        self.assertEqual(preview["count"], 21)
        confirm = {"filters": filters, "token": preview["token"]}
        # Even another filter yielding the same IDs requires its own preview.
        self.request("history/clear", confirm | {"filters": {"state": "PASS"}}, code=400)
        self.assertEqual(self.request("history/clear", confirm), {"deleted": 21})
        self.request("history/clear", confirm, code=400)
        preview = self.request("history/preview", {"filters": {}})
        self.assertEqual(preview["count"], 2)
        self.assertEqual(self.request("history/clear", {"filters": {}, "token": preview["token"]}),
                         {"deleted": 2})
        self.assertEqual(self.request("history")["total"], 1)
        self.assertEqual(self.request("history/" + run)["log"], "live log")
        with journal.db() as db:
            for table in ("run_limits", "run_dependencies"):
                self.assertEqual([r[0] for r in db.execute("SELECT run_id FROM " + table)], [run])
        self.assertEqual(journal.pending(worker.ident), 2)
        self.assertEqual(tuple(journal.tip(worker.ident)), (sha, "gen"))

    def test_history_cleanup_snapshot_rollback_and_ticket(self):
        self.enterContext(patch.dict(os.environ, JOURNAL_ROOT=str(self.path.parent)))
        self.login()
        worker = dashboard.from_project({"repo": "Test/One"})
        journal = worker.journal
        sha = "a" * 40
        ticket = journal.enqueue(worker.ident, sha)["request"]
        seq = journal.requested(worker.ident)[0]["seq"]
        journal.publish(worker.ident, sha, "g", [], [("Proof", seq)])
        run, _, _ = journal.claim(worker, sha)
        journal.finish(run, "PASS", 5, "log", {"ok": True}, "summary")
        preview = self.request("history/preview", {"filters": {}})
        confirm = {"filters": {}, "token": preview["token"]}
        with journal.db(True) as db:
            db.execute("""CREATE TRIGGER abort_delete BEFORE DELETE ON runs
                          BEGIN SELECT RAISE(ABORT, 'test rollback'); END""")
        self.request("history/clear", confirm, code=500)
        self.assertEqual(journal.ticket(ticket)["run_id"], run)
        self.assertIsNotNone(journal.detail(run)["limits"])
        with journal.db(True) as db:
            db.execute("DROP TRIGGER abort_delete")
        self.request("history/clear", confirm)
        self.request("history/" + run, code=404)
        self.request("requests/" + ticket, code=404)
        journal.publish(worker.ident, sha, "g", [(sha, "Proof")], [])
        new_run, _, _ = journal.claim(worker, sha)
        journal.finish(new_run, "FAIL", 5, "log", None, "summary")
        # Same count, different run. The old preview cannot clear the new failure.
        self.request("history/clear", confirm, code=400)
        token = self.request("history/preview", {"filters": {}})["token"]
        self.request("history/clear", {"filters": {}, "token": token})
        self.assertIsNone(journal.claim(worker, sha))
        with journal.db(True) as db:
            db.execute("UPDATE jobs SET due=0 WHERE state='FAIL'")
        self.assertEqual(journal.claim(worker, sha)[2], 2)

    def test_queue_scoping_cancellation_and_legacy_editor(self):
        self.request("queue?id=test", code=401)
        self.request("queue", {}, code=401)
        self.login()
        self.request("queue", {}, code=403, csrf=False)
        config = dict(repo="Test/One", verify_mode="full", fail_fast="no", queue_policy="hybrid")
        first = self.request("add", config)
        other = self.request("add", {"repo": "Test/Two"})
        self.request("edit", first | {"repo": "Test/One"})
        self.assertEqual({k: dashboard.projects(self.path)[0][k] for k in config}, config)
        worker = dashboard.from_project(dashboard.projects(self.path)[0])
        sha = "b"*40
        journal = worker.journal
        journal.publish(worker.ident, sha, worker.request, [("a"*40, "old"), (sha, "tip")], [], policy="hybrid")
        url = "queue?id=" + first["id"]
        old, tip = self.request(url)["jobs"]
        self.assertEqual([old["options"]["mode"], tip["options"]["mode"]], ["quick", "full"])
        self.assertFalse(tip["options"]["fail_fast"])
        move = dict(action="top", seq=tip["seq"])
        self.request("queue", other | move, code=400)
        self.request("queue", first | move)
        self.assertEqual(self.request(url)["jobs"][0]["sha"], sha)
        run, _, _ = journal.claim(worker, sha)
        cancel = first | dict(action="cancel", seq=tip["seq"])
        self.request("queue", cancel, code=400)
        self.request("queue", cancel | {"run_id": "a"*32}, code=400)
        self.assertFalse(journal.cancelled(run))
        self.request("queue", cancel | {"run_id": run})
        self.assertTrue(self.request(url)["jobs"][0]["cancel_requested"])
        self.assertEqual(self.request("queue", first | {"action": "clear"})["affected"], 1)
        self.assertEqual(journal.finish(run, "PASS", 25, "", None, ""), "CANCELLED")
        self.assertFalse(self.request(url)["jobs"])
        self.assertEqual(self.request("history?state=CANCELLED")["runs"][0]["id"], run)

    def test_one_off_settings_do_not_change_branch(self):
        self.login()
        for key in ("verify_mode", "queue_policy", "fail_fast"):
            self.request("add", {"repo": "Test/Demo", key: "invalid"}, code=400)
        entry = self.request("add", dict(repo="Test/Demo", queue_policy="manual", verify_mode="daily"))
        original = self.path.read_bytes()
        self.request("run", entry, code=400)
        sha = "d"*40
        journal = dashboard.Journal()
        journal.publish(entry["id"], sha, "", [], [], policy="manual")
        for invalid in ({"sha": "e"*40}, {"mode": []}, {"mode": "fake"}, {"targets": "--help"},
                        {"targets": "x\ny"}, {"targets": 12}, {"fail_fast": "yes"}):
            self.request("run", entry | invalid, code=400)
        ticket = self.request("run", entry | dict(sha=sha, targets="Mini", mode="full", fail_fast=False))
        self.assertEqual(ticket["sha"], sha)
        waiting, = self.request("queue?id=" + entry["id"])["jobs"]
        self.assertEqual(waiting["options"], dict(targets="Mini", mode="full", strict=True,
                                                  leanchecker="yes", fail_fast=False))
        self.assertEqual(self.path.read_bytes(), original)
        self.request("queue", entry | dict(action="cancel", seq=waiting["seq"]))
        self.assertEqual(self.request("requests/" + ticket["request"])["state"], "CANCELLED")
        self.request("pause", entry)
        self.request("run", entry, code=400)

    def test_branch_baseline_lifecycle(self):
        self.enterContext(patch.dict(os.environ, JOURNAL_ROOT=str(self.path.parent)))
        self.request("baseline", {}, code=401)
        self.login()
        self.request("baseline", {}, code=403, csrf=False)
        self.request("add", dict(repo="Demo/Proofs", main_theorems="Demo.main",
                                 protected_definitions="Demo.main"), code=400)
        entry = self.request("add", dict(repo="Demo/Proofs", main_theorems="Demo.main",
                                         proof_baseline={"sha": "fake"}))
        self.assertIsNone(self.request("state")["projects"][0]["proof_baseline"])
        worker = dashboard.from_project(dashboard.projects(self.path)[0])
        journal, sha = worker.journal, "a"*40
        audit = dict(ok=True, statements=[dict(name="Demo.main", kind="theorem",
                                               type="True", fingerprint="b"*64)])
        journal.publish(worker.ident, sha, "", [(sha, "Demo")]*2, [])
        for state in ("FAIL", "PASS"):
            rid, _, _ = journal.claim(worker, sha)
            journal.finish(rid, state, 30, "", audit, "")
            lock = dict(id=worker.ident, action="lock", run_id=rid)
            if state == "FAIL":
                self.request("baseline", lock, code=400)
        original = journal.detail(rid)
        for changes in (dict(branch="other"), dict(repo="Other/Proofs"),
                        dict(options={"mode": "quick"}), dict(audit={"ok": True})):
            with patch.object(dashboard.Journal, "detail", return_value=original | changes):
                self.request("baseline", lock, code=400)
        expected = dict(sha=sha, run_id=rid)
        self.assertEqual(self.request("baseline", lock)["proof_baseline"], expected)
        self.request("baseline", lock, code=400)
        edit = entry | dict(repo=worker.repo)
        self.request("edit", edit | dict(main_theorems="Demo.other"), code=400)
        self.request("edit", edit | dict(branch="other"), code=400)
        self.request("edit", edit | dict(proof_baseline=None))
        token = self.request("history/preview", {"filters": {}})["token"]
        self.request("history/clear", {"filters": {}, "token": token})
        self.assertIsNone(journal.detail(rid))
        self.assertEqual(self.request("state")["projects"][0]["proof_baseline"], expected)
        self.assertEqual(dashboard.projects(self.path)[0]["proof_baseline"]["statements"],
                         audit["statements"])
        self.request("baseline", lock | dict(action="unlock", run_id="0"*32), code=400)
        self.assertIsNone(self.request("baseline", lock | dict(action="unlock"))["proof_baseline"])

    def test_theorem_browser_reads_one_audit_without_logs(self):
        self.enterContext(patch.dict(os.environ, JOURNAL_ROOT=str(self.path.parent)))
        self.request("theorems", code=401)
        self.login()
        worker = dashboard.from_project({"repo": "Example/Proofs"})
        journal, sha = worker.journal, "b"*40
        journal.publish(worker.ident, sha, "", [(sha, "Demo")]*2, [])
        quick, _, _ = journal.claim(worker, sha)
        journal.finish(quick, "PASS", 10, "", None, "")
        self.request("theorems?id=" + quick, code=400)
        rid, _, _ = journal.claim(worker, sha)
        audit = dict(theorem_count=2, theorems=[
            dict(name="Demo.target", module="Demo", type="∀ n, n = n", source="src/Demo.lean",
                 line=7, dependencies=["Demo.gap"], axioms=["sorryAx"], direct_axioms=[]),
            dict(name="Demo.gap", module="Demo", source="../extra.lean", line=3,
                 dependencies=[], axioms=["sorryAx"], direct_axioms=["sorryAx"])])
        journal.finish(rid, "FAIL", 10, "private build output", audit, "")
        url = "theorems?id=" + rid
        for query in ("", "?id=bad", "?id=" + rid + "&depth=7", "?id=" + rid + "&limit=-1",
                      "?id=" + rid + "&offset=abc", "?id=" + rid + "&q=a&q=b", "?id=" + rid + "&x=1"):
            self.request("theorems" + query, code=400)
        self.request("theorems?id=" + "0"*32, code=404)
        with patch.object(dashboard.Journal, "detail", side_effect=AssertionError("loaded logs")), \
                patch.object(dashboard.theorem_browser, "Index", wraps=dashboard.theorem_browser.Index) as index:
            page = self.request(url + "&name=Demo.target&depth=1&limit=1")
            self.assertEqual((page["id"], page["sha"], page["state"]), (rid, sha, "FAIL"))
            self.assertNotIn("log", page)
            self.assertEqual(page["selected"]["source_url"],
                             f"https://github.com/Example/Proofs/blob/{sha}/src/Demo.lean#L7")
            self.assertEqual(page["blockers"][0]["path"], ["Demo.target", "Demo.gap"])
            self.assertEqual(page["tree"]["children"][0]["name"], "Demo.gap")
            with patch.object(dashboard, "API_TOKEN", "x"*40):
                cookie, self.cookie, self.token = self.cookie, "", dashboard.API_TOKEN
                reverse = self.request(url + "&direction=dependents&status=direct")
                self.cookie, self.token = cookie, None
            self.assertIsNone(reverse["selected"]["source_url"])
            self.assertEqual(reverse["tree"]["children"][0]["name"], "Demo.target")
            self.assertEqual(index.call_count, 1)
        summary = self.request("history/" + rid + "?summary=1")
        self.assertNotIn("theorems", summary["audit"])
        self.assertEqual(summary["audit"]["theorem_count"], 2)
        self.assertEqual(self.request("history/" + rid)["audit"]["theorems"], audit["theorems"])
        token = self.request("history/preview", {"filters": {}})["token"]
        self.request("history/clear", {"filters": {}, "token": token})
        self.request(url, code=404)

    def test_compare_history_requires_two_audits_from_one_branch(self):
        self.enterContext(patch.dict(os.environ, JOURNAL_ROOT=str(self.path.parent)))
        self.request("compare", code=401)
        self.login()

        def store(branch, name, audit=True):
            worker = dashboard.from_project(dict(repo="Example/Proofs", branch=branch))
            sha = "a"*40
            worker.journal.publish(worker.ident, sha, "", [(sha, "Test")], [])
            rid, _, _ = worker.journal.claim(worker, sha)
            report = dict(theorems=[dict(name=name, module="Demo", axioms=[], dependencies=[])])
            worker.journal.finish(rid, "PASS", 100, "sensitive log", report if audit else None, "")
            return rid

        base = store("main", "Demo.original")
        head = store("main", "Demo.current")
        other = store("topic", "Demo.original")
        quick = store("topic", "Demo.quick", False)
        flags = {r["id"]: r["has_audit"] for r in self.request("history")["runs"]}
        self.assertTrue(flags[head])
        self.assertFalse(flags[quick])
        query = f"compare?base={base}&head={head}"
        for suffix in ("&q=a&q=b", "&base=bad", "&offset=-1", "&limit=101",
                       "&status=unsupported", "&x=1", "&q="+"a"*257):
            self.request(query + suffix, code=400)
        for left, right in ((base, base), (base, other), (other, quick), ("bad", base)):
            self.request(f"compare?base={left}&head={right}", code=400)
        self.request("compare?base=" + "0"*32 + "&head=" + head, code=404)
        with patch.object(dashboard.Journal, "detail", side_effect=AssertionError("log read")), \
                patch.object(dashboard, "API_TOKEN", "x"*40):
            self.cookie, self.token = "", dashboard.API_TOKEN
            page = self.request(query + "&status=added")
            self.assertEqual(page["base"]["id"], base)
            self.assertEqual(page["head"]["id"], head)
            self.assertEqual([item["name"] for item in page["items"]], ["Demo.current"])
            self.assertNotIn("sensitive log", json.dumps(page))
            inverse = self.request(f"compare?base={head}&head={base}&status=removed")
            self.assertEqual(inverse["items"][0]["name"], "Demo.current")

    def test_management(self):
        self.login()
        first = self.request("add", {"repo": "Test/One"})
        second = self.request("add", {"repo": "Test/Two", "branch": "feature/foo"})
        self.request("add", {"repo": "test/one"}, code=400)
        for invalid in ({"repo": "/etc/passwd"}, {"repo": "Test/B", "branch": ".."},
                        {"repo": "Test/B", "targets": "--help"}):
            self.request("add", invalid, code=400)
        rows = self.request("state")["projects"]
        self.assertEqual(len(rows), 2)
        self.request("pause", first)
        self.assertEqual(self.request("state")["projects"][0]["state"], "PAUSED")
        self.request("resume", first)
        self.request("run", first)
        changed = self.request("state")["projects"][0]
        self.assertNotEqual(changed["request"], rows[0]["request"])
        self.assertEqual(changed["state"], "WAIT")
        self.request("edit", second | {"repo": "Test/Two", "targets": "Foo"})
        self.request("remove", first)
        self.assertEqual(self.request("state")["projects"][0]["targets"], "Foo")
        self.assertEqual(len(json.loads(self.path.read_text())), 1)

    def test_checker_overrides(self):
        self.login()
        first = self.request("add", {"repo": "Test/A", "leanchecker": "no"})
        self.request("add", {"repo": "Test/A", "branch": "dev", "leanchecker": "yes"})
        self.request("add", {"repo": "Test/B", "leanchecker": "invalid"}, code=400)
        self.request("edit", first | {"repo": "Test/A", "targets": "Lib"})
        rows = self.request("state")["projects"]
        self.assertEqual([r["leanchecker"] for r in rows], ["no", "yes"])
        entries = json.loads(self.path.read_text())
        with patch.dict(os.environ, LEANCHECKER="yes"):
            self.assertEqual(dashboard.from_project(entries[0]).checker, "no")
            self.assertEqual(dashboard.from_project(entries[0] | {"leanchecker": "auto"}).checker, "auto")
            del entries[0]["leanchecker"]
            self.path.write_text(json.dumps(entries))
            self.assertEqual(self.request("state")["projects"][0]["leanchecker"], "inherit")
            self.assertEqual(dashboard.from_project(entries[0]).checker, "yes")

    def test_log_scope_and_limits(self):
        self.login()
        first = self.request("add", {"repo": "Test/One"})["id"]
        second = self.request("add", {"repo": "Test/Two"})["id"]
        log = self.path.parent / (first + ".log")
        log.write_text("x" * dashboard.MAX_LOG + "end")
        self.assertEqual(self.request("state?id=" + second)["log"], "")
        # A bare log must never be returned without an existing matching run.
        self.assertEqual(self.request("state?id=" + first)["log"], "")
        from harbor import record
        worker = dashboard.from_project({"repo": "Test/One"})
        sha = "b" * 40
        worker.journal.publish(first, sha, "", [(sha, "live")], [])
        rid = worker.journal.claim(worker, sha)[0]
        record(worker.result, "RUNNING", sha, run_id=rid)
        data = self.request("state?id=" + first)["log"]
        self.assertTrue(data.endswith("end"))
        self.assertEqual(len(data), dashboard.MAX_LOG)
        log.unlink()
        log.symlink_to(self.path)
        self.assertEqual(self.request("state?id=" + first)["log"], "")

    def test_token_is_scoped_to_history_and_exact_verification(self):
        token = "temporary-test-token-" * 2
        self.enterContext(patch.object(dashboard, "API_TOKEN", token))
        self.login()
        project = self.request("add", {"repo": "Test/One"})
        self.request("logout", {})
        self.request("history", code=401)
        self.token = token
        self.request("add", {"repo": "Test/Other"}, code=401)
        self.assertEqual(self.request("history")["total"], 0)
        self.request("history?sha=invalid", code=400)
        self.request("history/unknown", code=404)
        data = {"repo": "Test/One", "branch": "main", "sha": "b" * 40}
        self.request("verify", data | {"branch": "other"}, code=400)
        self.request("verify", data | {"sha": "bad"}, code=400)
        ticket = self.request("verify", data, code=202, csrf=False)
        lookup = "requests/" + ticket["request"]
        self.assertEqual(self.request(lookup)["state"], "QUEUED")
        self.login()
        self.request("pause", project, code=403)
        self.assertEqual(self.request(lookup)["state"], "QUEUED")
        self.token = None
        self.request("pause", project)
        self.assertEqual(self.request(lookup)["state"], "ERROR")

    def test_write_only_credentials_and_checks(self):
        import credentials
        import secrets
        keydir = self.path.parent / "keys"
        keydir.mkdir()
        self.enterContext(patch.object(credentials, "ROOT", keydir))
        private = "github_pat_" + secrets.token_hex(32)
        self.login()
        data = {"repo": "Test/Private", "checks": "scripts/verify.sh", "github_token": private}
        item = self.request("add", data)
        row = self.request("state")["projects"][0]
        self.assertTrue(row["has_token"])
        self.assertNotIn(private, json.dumps(row))
        self.assertEqual(row["checks"], "bash scripts/verify.sh")
        self.request("edit", item | {"repo": data["repo"]})
        self.assertEqual(self.request("state")["projects"][0]["checks"], row["checks"])
        self.request("edit", item | data | {"checks": "test.sh " + private}, code=400)
        self.request("edit", item | data | {"checks": "bash -c nope"}, code=400)
        self.request("logout", {})
        self.token = "a" * 48
        self.enterContext(patch.object(dashboard, "API_TOKEN", self.token))
        self.request("edit", item | data, code=401)
        self.assertNotIn(private, json.dumps(self.request("state")))

    def test_queue(self):
        queue = Scheduler("sync")
        first, second = (Mock(interval=300), Mock(interval=300))
        first.journal.requested.return_value = second.journal.requested.return_value = []
        a = {"repo": "Test/One", "branch": "main"}
        b = {"repo": "Test/Two", "branch": "main"}
        with patch("harbor.from_project", side_effect=[first, second]):
            queue.tick([a, b])
            queue.tick([a, b])
            self.assertFalse(queue.tick([a, b]))
            self.assertFalse(queue.tick([a | {"paused": True}]))
        first.sync_once.assert_called_once()
        second.sync_once.assert_called_once()
        self.assertFalse(queue.active)

    def test_streaming_timeout(self):
        output = []
        with self.assertRaises(subprocess.TimeoutExpired):
            run("sh", "-c", "printf progress; printf error >&2; sleep 4",
                timeout=0.5, output=output.append)
        self.assertEqual("".join(output), "progresserror")
