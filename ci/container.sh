#!/usr/bin/env bash
# No host mounts, host ports, external secrets or outbound network.
set -euo pipefail
engine=${CONTAINER_ENGINE:-docker}
image=${1:-leanharbor:ci}
version=$(python3 -c 'from versions import VERSION; print(VERSION)')
name=leanharbor-test-$$
cleanup() {
    "$engine" logs "$name" || true
    "$engine" rm -f "$name" >/dev/null
}
"$engine" run --name "$name" --init --network none --cap-drop=ALL -d \
    -e JOURNAL_ROOT=/journal -e REPORT_ROOT=/reports -e REPO=Example/Proofs \
    -e WEB_PASSWORD=local-dashboard-test -e API_TOKEN=local-container-test-token-00000000000000 \
    --entrypoint python3 "$image" /opt/dashboard.py
trap cleanup EXIT
"$engine" exec -i "$name" python3 - "$version" <<'PY'
import json, os, sys, time, urllib.request
assert os.getuid() != 0
assert sys.version_info[:2] == (3, 15), sys.version
def get(path):
    request = urllib.request.Request("http://127.0.0.1:8787" + path,
        headers={"Authorization": "Bearer " + os.environ["API_TOKEN"]})
    return urllib.request.urlopen(request, timeout=3).read()
for i in range(30):
    try:
        state = json.loads(get("/api/state"))
        break
    except OSError:
        if i == 29:
            raise
        time.sleep(.3)
assert state["about"]["version"] == sys.argv[1]
caps = json.loads(get("/api/v1/capabilities"))
assert caps["version"] == sys.argv[1] and caps["api_version"] == "1"
assert json.loads(get(caps["openapi"]))["info"]["version"] == sys.argv[1]
assert json.loads(get("/api/v1/state"))["about"]["api_version"] == "1"
assert "verify" in caps["features"]
assert state["projects"][0]["checkpoint_mode"] == "off"
assert state["projects"][0]["schedule"]["allowed"]
from zoneinfo import ZoneInfo
assert ZoneInfo("Asia/Taipei")
assert b"reportDialog" in get("/")
assert b"resourceSettings" in get("/")
assert b'queueDialog' in get("/")
assert b'runMode' in get("/ui.js")
assert json.loads(get("/api/queue?id=" + state["projects"][0]["id"])) == {"jobs": []}
print("LeanHarbor", sys.argv[1], "dashboard OK")
PY

# Exercise the real verifier loop on disposable fixtures. No actual repository is fetched.
"$engine" exec -d "$name" python3 /opt/harbor.py verify
"$engine" exec -i "$name" python3 - <<'PY'
from http.cookiejar import CookieJar
import json, os, time, urllib.request
from pathlib import Path

client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
def api(path, data=None):
    body = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request("http://127.0.0.1:8787/api/" + path, body,
                                 {"Content-Type": "application/json", "X-LeanHarbor": "1"})
    with client.open(req, timeout=5) as response:
        return json.load(response)

api("login", {"password": os.environ["WEB_PASSWORD"]})
ident = api("state")["projects"][0]["id"]
def cache(action, **kwargs):
    return api("cache", dict(id=ident, action=action, **kwargs))

def wait(job):
    for _ in range(100):
        result = cache("status", request=job["request"])
        if result["state"] not in ("pending", "scanning", "clearing"):
            return result
        time.sleep(.25)
    raise AssertionError("Cache job failed to finish")

root = Path("/data") / ident
build = root / ".lake/build"
build.mkdir(parents=True)
(build / "fixture.olean").write_bytes(b"x" * 8192)
(root / "fixture.lean").write_text("example : True := trivial")
for _ in range(60):
    job = cache("scan")
    if job["state"] == "pending":
        break
    time.sleep(.25)
preview = wait(job)
assert preview["state"] == "ready" and preview["usage"]["build"] > 0
cleared = wait(cache("clear", token=preview["token"], scope="build"))
assert cleared["state"] == "done" and not build.exists() and (root / "fixture.lean").exists()
done = wait(cache("clear", token=cleared["token"], scope="project"))
assert done["state"] == "done" and done["usage"]["total"] == 0 and not root.exists()
print("Project cache scan and both cleanup scopes OK")
PY
