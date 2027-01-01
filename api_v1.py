"""The v1 machine interface is an explicit subset of the dashboard routes."""
import json
from pathlib import Path
import re
from urllib.parse import parse_qs

import versions

PREFIX = "/api/v1/"
VERSION = "1"
SPEC = Path(__file__).with_name("docs") / "openapi.json"
ERRORS = {400: "invalid_request", 401: "unauthorized", 404: "not_found", 405: "method_not_allowed",
          409: "conflict", 413: "payload_too_large", 415: "unsupported_media_type",
          500: "internal_error", 503: "unavailable"}
QUERIES = {
    "capabilities": (), "openapi.json": (), "verify": (),
    "state": ("id",), "queue": ("id",),
    "history": ("repo", "branch", "sha", "state", "offset", "limit"),
    "history/id": ("summary",), "requests/id": (), "export/id": ("format", "redacted"),
    "compare": ("base", "head", "status", "q", "offset", "limit"),
    "theorems": ("id", "q", "module", "status", "offset", "limit", "name", "direction", "depth"),
}


def capabilities():
    return dict(api_version=VERSION, version=versions.VERSION,
                features=["queue", "theorems", "compare", "export", "verify", "resolve_run", "resource_plan"],
                report_schema="leanharbor.report.v1", openapi=PREFIX + "openapi.json")


def route(path):
    name = path.removeprefix(PREFIX)
    root, sep, ident = name.partition("/")
    if sep and root in ("history", "requests", "export") and "/" not in ident:
        if not re.fullmatch("[a-f0-9]{32}", ident):
            raise ValueError("Expected a 32-character lowercase hexadecimal ID")
        return root + "/id"
    return name if not sep and name in QUERIES else None


def parameters(name, query):
    if re.search(r"%(?![a-fA-F0-9]{2})", query):
        raise ValueError("Invalid query encoding")
    raw = parse_qs(query, keep_blank_values=True, strict_parsing=True, errors="strict", max_num_fields=9)
    if raw.keys() - set(QUERIES[name]) or any(len(v) != 1 for v in raw.values()):
        raise ValueError("Unknown or repeated query parameter")
    params = {k: v[0] for k, v in raw.items()}
    if name == "queue" or (name == "state" and "id" in params):
        if not re.fullmatch("[a-f0-9]{20}", params.get("id", "")):
            raise ValueError("Expected a project ID")
    if params.get("summary", "0") not in ("0", "1"):
        raise ValueError("Expected summary=0 or 1")
    if "offset" in params and (not re.fullmatch("[0-9]{1,10}", params["offset"])
                               or int(params["offset"]) > 2147483647):
        raise ValueError("Invalid offset")
    if name == "history":
        if "limit" in params and (not re.fullmatch("[0-9]{1,10}", params["limit"])
                                  or not 1 <= int(params["limit"]) <= 100):
            raise ValueError("Invalid history page")
        if "state" in params and params["state"] not in ("RUNNING", "PASS", "FAIL", "CANCELLED", "INTERRUPTED"):
            raise ValueError("Invalid run state")
        if any(not params[k] for k in params):
            raise ValueError("Empty history filter")
    return params


def unique_fields(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("Duplicate JSON field")
    return result


def verification(body):
    try:
        data = json.loads(body.decode("utf-8"), object_pairs_hook=unique_fields)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("Expected UTF-8 JSON") from None
    required = {"repo", "branch", "sha"}
    if (not isinstance(data, dict) or not required <= data.keys()
            or data.keys() - required - {"mode", "targets", "fail_fast"}
            or any(not isinstance(data[k], str) or not data[k] for k in required)):
        raise ValueError("Expected repo, branch, sha and optional mode, targets, fail_fast")
    for value in data.values():
        if isinstance(value, str):
            value.encode("utf-8")
    return data
