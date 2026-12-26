"""Check the published v1 contract against real HTTP responses without external packages."""
import http.client
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import unittest
from unittest.mock import patch

import api_v1
import dashboard
import harbor
import proof_diff
import versions


SPEC = json.loads(api_v1.SPEC.read_text(encoding="utf-8"))


def resolve(obj):
    if "$ref" in obj:
        _, components, kind, name = obj["$ref"].split("/")
        return SPEC[components][kind][name]
    return obj


class OpenAPIContract(unittest.TestCase):
    def check_shape(self, obj, schema, path="$"):
        """Exercise the JSON Schema subset used by these response fixtures."""
        schema = resolve(schema)
        for part in schema.get("allOf", []):
            self.check_shape(obj, part, path)
        types = {dict: "object", list: "array", str: "string", int: "integer",
                 float: "number", bool: "boolean", type(None): "null"}
        expected = schema.get("type")
        if expected:
            self.assertIn(types[type(obj)], expected if isinstance(expected, list) else [expected], path)
        if "enum" in schema:
            self.assertIn(obj, schema["enum"], path)
        if "const" in schema:
            self.assertEqual(obj, schema["const"], path)
        if isinstance(obj, dict):
            self.assertFalse(set(schema.get("required", [])) - obj.keys(), path)
            for key, value in obj.items():
                field = schema.get("properties", {}).get(key, schema.get("additionalProperties", True))
                self.assertIsNot(field, False, path + "." + key)
                if field is not True:
                    self.check_shape(value, field, path + "." + key)
        elif isinstance(obj, list) and "items" in schema:
            for idx, value in enumerate(obj):
                self.check_shape(value, schema["items"], f"{path}[{idx}]")
        elif isinstance(obj, str) and "pattern" in schema:
            self.assertRegex(obj, schema["pattern"], path)

    def test_operations_track_server(self):
        self.assertEqual(SPEC["openapi"], "3.1.0")
        self.assertEqual(SPEC["info"]["version"], versions.VERSION)
        self.assertEqual(SPEC["servers"], [{"url": api_v1.PREFIX.rstrip("/")}])
        self.assertEqual(SPEC["security"], [{"bearerAuth": []}])
        self.assertEqual(SPEC["components"]["securitySchemes"]["bearerAuth"]["scheme"], "bearer")
        queries = {}
        for path, methods in SPEC["paths"].items():
            route = api_v1.route(api_v1.PREFIX + re.sub(r"\{\w+\}", "a" * 32, path[1:]))
            self.assertIsNotNone(route, path)
            method = "post" if route == "verify" else "get"
            self.assertEqual(list(methods), [method])
            params = methods[method]["parameters"]
            queries[route] = {p["name"] for p in params if p["in"] == "query"}
            self.assertEqual({p["name"] for p in params if p["in"] == "path" and p["required"]},
                             set(re.findall(r"\{(\w+)\}", path)))
            for code, response in methods[method]["responses"].items():
                response = resolve(response)
                version = response["headers"]["X-LeanHarbor-API-Version"]
                self.assertEqual(version["schema"]["const"], api_v1.VERSION)
                if int(code) >= 400:
                    self.check_shape(dict(error="detail", code=api_v1.ERRORS[int(code)]),
                                     response["content"]["application/json"]["schema"])
        self.assertEqual(queries, {k: set(v) for k, v in api_v1.QUERIES.items()})
        self.assertEqual(set(SPEC["components"]["responses"]), set(api_v1.ERRORS.values()))
        fields = SPEC["components"]["schemas"]["VerifyRequest"]["properties"]
        self.assertEqual(fields["mode"]["enum"], list(harbor.VERIFY_MODES))
        filters = SPEC["paths"]["/compare"]["get"]["parameters"]
        self.assertEqual(next(f for f in filters if f["name"] == "status")["schema"]["enum"],
                         list(proof_diff.STATUSES))

    def test_live_responses(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, REPORT_ROOT=str(root), JOURNAL_ROOT=str(root)))
        self.enterContext(patch.object(dashboard, "REGISTRY", root / "projects.json"))
        self.enterContext(patch.object(dashboard, "API_TOKEN", "t"*40))
        self.enterContext(patch.object(dashboard, "_graph", None))
        post = SPEC["paths"]["/verify"]["post"]["requestBody"]["content"]["application/json"]
        data = post["example"]
        self.check_shape(data, post["schema"])
        project = dashboard.normalize(data)
        dashboard.save([project])
        worker = dashboard.from_project(project)
        server = dashboard.ThreadingHTTPServer(("127.0.0.1", 0), dashboard.Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        visited = set()

        def send(path, *, body=None, query="", **params):
            visited.add(path)
            method, code = ("GET", 200) if body is None else ("POST", 202)
            headers = {"Authorization": "Bearer " + dashboard.API_TOKEN, "Content-Type": "application/json"}
            conn = http.client.HTTPConnection(*server.server_address, timeout=5)
            try:
                conn.request(method, api_v1.PREFIX.rstrip("/") + path.format(**params) + query,
                             json.dumps(body) if body else None, headers)
                response = conn.getresponse()
                content = response.read()
                self.assertEqual(response.status, code, (path, content[:200]))
                spec = SPEC["paths"][path][method.lower()]["responses"][str(code)]
                for key, field in spec["headers"].items():
                    self.check_shape(response.getheader(key), field["schema"], key)
                mime = response.headers.get_content_type()
                value = json.loads(content) if mime == "application/json" else content.decode()
                self.check_shape(value, spec["content"][mime]["schema"], path)
                return value
            finally:
                conn.close()

        self.assertEqual(send("/openapi.json"), SPEC)
        send("/capabilities")
        project_id = send("/state")["projects"][0]["id"]
        journal = worker.journal
        ids = []
        for n in ("1", "2"):
            sha = n * 40
            journal.publish(worker.ident, sha, "", [(sha, "Commit")], [])
            rid, _, _ = journal.claim(worker, sha)
            send("/history/{id}", id=rid)
            audit = dict(theorems=[dict(name="Lemma" + n, module="Demo", axioms=[], dependencies=[])],
                         leanchecker="passed", declarations_complete=True, theorem_count=1)
            journal.finish(rid, "PASS", 1, "", audit, "")
            ids.append(rid)
        send("/history")
        send("/history/{id}", id=rid, query="?summary=1")
        send("/theorems", query=f"?id={rid}")
        send("/compare", query=f"?base={ids[0]}&head={rid}")
        for fmt in ("json", "html", "md", "svg"):
            send("/export/{id}", id=rid, query=f"?format={fmt}")
        ticket = send("/verify", body=data)
        send("/queue", query=f"?id={project_id}")
        send("/requests/{request}", request=ticket["request"])
        self.assertEqual(visited, set(SPEC["paths"]))
