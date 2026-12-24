"""Private LAN dashboard. Only this service can modify the project registry."""
from collections import deque
import hmac
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import subprocess
import threading
import time
from urllib.parse import urlsplit, parse_qs

from harbor import REGISTRY, from_project, projects

STATIC = Path(__file__).with_name("web")
PASSWORD = os.getenv("WEB_PASSWORD", "")
LOCK = threading.Lock()
SESSIONS = {}
ATTEMPTS = deque()
MAX_LOG = 128 * 1024


def normalize(data):
    def field(name, fallback="", limit=160):
        value = data.get(name, fallback)
        if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 for c in value):
            raise ValueError("字段无效或过长")
        return value.strip()

    project = dict(repo=field("repo"), branch=field("branch", "main"),
                   targets=field("targets", os.getenv("TARGETS", ""), 512),
                   strict=field("strict", os.getenv("STRICT", "yes")),
                   mathlib_cache=field("mathlib_cache", os.getenv("MATHLIB_CACHE", "auto")),
                   poll_seconds=field("poll_seconds", os.getenv("POLL_SECONDS", "300"), 6),
                   request=secrets.token_hex(10), paused=False)
    if not project["poll_seconds"].isdigit():
        raise ValueError("轮询间隔必须是正整数")
    try:
        project["id"] = from_project(project).ident
    except subprocess.CalledProcessError:
        raise ValueError("分支名称无效") from None
    return project


def save(entries):
    tmp = REGISTRY.with_suffix(".tmp")
    tmp.write_text(json.dumps(entries, ensure_ascii=False, indent=2))
    tmp.replace(REGISTRY)


def update(action, data):
    entries = projects(REGISTRY)
    if action == "add":
        entry = normalize(data)
        entries.append(entry)
    else:
        entry = next((p for p in entries if p["id"] == data.get("id")), None)
        if not entry:
            raise ValueError("仓库已移除，请刷新页面")
        if action == "remove":
            entries.remove(entry)
        elif action == "edit":
            entry.update(normalize(data), paused=entry["paused"])
        elif action in ("pause", "resume", "run"):
            entry.update(paused=action == "pause", request=secrets.token_hex(10))
        else:
            raise ValueError("未知操作")
    keys = {(p["repo"].lower(), p["branch"]) for p in entries}
    if len(keys) != len(entries):
        raise ValueError("该仓库的这个分支已在列表中")
    save(entries)
    return {"id": entry["id"]}


def tail(path):
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            size = f.seek(0, 2)
            f.seek(max(0, size - MAX_LOG))
            return f.read(MAX_LOG).decode(errors="replace")
    except OSError:
        return ""


def dashboard(selected):
    rows = []
    selected_log = ""
    for project in projects(REGISTRY):
        worker = from_project(project)
        result = worker.status()
        if project["paused"]:
            result["state"] = "PAUSED"
        rows.append(project | result)
        if worker.ident == selected:
            selected_log = tail(worker.logfile)
    return {"projects": rows, "log": selected_log, "now": int(time.time())}


class Handler(BaseHTTPRequestHandler):
    server_version = "LeanHarbor"

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def respond(self, status, data, mime="application/json", cookie=None):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if cookie:
            self.send_header("Set-Cookie", cookie + "; HttpOnly; Path=/; SameSite=Strict")
        self.end_headers()
        self.wfile.write(body)

    def session(self):
        cookie = SimpleCookie(self.headers.get("Cookie", "")).get("lh_session")
        return cookie.value if cookie else ""

    def authenticated(self):
        return SESSIONS.get(self.session(), 0) > time.monotonic()

    def do_GET(self):
        url = urlsplit(self.path)
        assets = {"/": ("index.html", "text/html"), "/ui.css": ("ui.css", "text/css"),
                  "/ui.js": ("ui.js", "text/javascript"), "/harbor.svg": ("harbor.svg", "image/svg+xml")}
        if url.path in assets:
            name, mime = assets[url.path]
            return self.respond(200, (STATIC / name).read_bytes(), mime)
        if url.path != "/api/state":
            return self.respond(404, {})
        if len(PASSWORD) < 12:
            return self.respond(503, {"error": "请在 .env 中设置至少 12 位的 WEB_PASSWORD，然后重新创建 web 容器。"})
        if not self.authenticated():
            return self.respond(401, {})
        selected = parse_qs(url.query).get("id", [""])[0]
        self.respond(200, dashboard(selected))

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

    def do_POST(self):
        if self.headers.get("X-LeanHarbor") != "1" or self.headers.get_content_type() != "application/json":
            return self.respond(403, {})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 8192:
                return self.respond(413, {})
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError("请求格式无效")
            with LOCK:
                if self.path == "/api/login":
                    return self.login(data)
                if not self.authenticated():
                    return self.respond(401, {})
                if self.path == "/api/logout":
                    SESSIONS.pop(self.session(), None)
                    return self.respond(200, {}, cookie="lh_session=; Max-Age=0")
                if not self.path.startswith("/api/"):
                    return self.respond(404, {})
                result = update(self.path[5:], data)
            self.respond(200, result)
        except (ValueError, RecursionError) as exc:
            self.respond(400, {"error": str(exc)})

    def log_message(self, fmt, *args):
        if args and len(args) > 1 and str(args[1]) != "200":
            super().log_message(fmt, *args)


if __name__ == "__main__":
    if len(PASSWORD) < 12:
        print("Dashboard locked. Set WEB_PASSWORD to at least 12 characters.", flush=True)
    elif not REGISTRY.exists():
        save([normalize(p) for p in projects()])
    ThreadingHTTPServer(("0.0.0.0", 8787), Handler).serve_forever()
