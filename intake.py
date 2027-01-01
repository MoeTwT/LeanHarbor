"""Admission for the trusted worker and data-only intake on the web host.

Only the administrator's branch registry (including legacy environment settings)
can authorize execution. A preview is never a registry entry or a job ticket.
"""
import hashlib
import unicodedata

MAX_FILES = 64
MAX_FILE_BYTES = 32 * 1024
MAX_TOTAL_BYTES = 48 * 1024
MAX_PATH_BYTES = 256
SOURCES = ("upload", "paste", "github", "download", "fork", "pr", "archive", "kit", "project", "run")


def project_trust(project):
    """Read a server-side branch configuration. No remote input inherits trust."""
    if not isinstance(project, dict) or not isinstance(project.get("repo"), str) or not project["repo"]:
        return "unknown"
    if project.get("trust") == "team":
        return "team"
    # Even a claimed trusted origin cannot convert a draft to an approved branch.
    if project.keys() & {"source", "files", "draft", "archive", "text"}:
        return "unknown"
    # Before 1.2, registering a branch meant trusting its authors and dependencies.
    return "trusted" if project.get("trust", "trusted") == "trusted" else "unknown"


def trusted_project(project):
    return project_trust(project) == "trusted"


def require_trusted_project(project):
    if not trusted_project(project):
        raise ValueError("Only trusted branches can use this worker. Separate isolation is required.")


def _path_key(path):
    if not isinstance(path, str) or not 0 < len(path) <= MAX_PATH_BYTES:
        raise ValueError("Invalid intake path")
    if (any(unicodedata.category(c).startswith("C") for c in path)
            or len(path.encode("utf-8")) > MAX_PATH_BYTES):
        raise ValueError("Invalid intake path")
    # Compare as portable, relative names, even though we never open these paths.
    key = unicodedata.normalize("NFKC", path).casefold()
    if (any(c in key for c in "\\:") or key.startswith("~")
            or any(not part or part.endswith((".", " ")) or part.startswith(" ")
                   for part in key.split("/"))):
        raise ValueError("Unsafe intake path")
    return key


def preview(data):
    """Inspect an ordered list of inline UTF-8 text files only.

    Source labels describe provenance, never approval. No URLs, host paths,
    archive containers or link entries are resolved. Archive/kit inputs must
    already be presented as plain files and obey the same expanded byte limit.
    Return only counts and digests in input order, never names or source text.
    """
    if (not isinstance(data, dict) or data.keys() != {"source", "files"}
            or data["source"] not in SOURCES):
        raise ValueError("Expected an intake source and inline files")
    files = data["files"]
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES:
        raise ValueError("Invalid intake file count")
    paths = set()
    summaries = []
    total = 0
    for item in files:
        if not isinstance(item, dict) or item.keys() != {"path", "text"}:
            raise ValueError("Only inline text files are supported")
        key = _path_key(item["path"])
        if any(key == other or key.startswith(other + "/") or other.startswith(key + "/") for other in paths):
            raise ValueError("Conflicting intake paths")
        paths.add(key)
        text = item["text"]
        if (not isinstance(text, str) or len(text) > MAX_FILE_BYTES
                or any(c not in "\r\n\t" and unicodedata.category(c) in ("Cc", "Cs") for c in text)):
            raise ValueError("Expected bounded UTF-8 text")
        raw = text.encode("utf-8")
        total += len(raw)
        if len(raw) > MAX_FILE_BYTES or total > MAX_TOTAL_BYTES:
            raise ValueError("Intake byte limit exceeded")
        summaries.append({"size_bytes": len(raw), "lines": len(text.splitlines()),
                          "sha256": hashlib.sha256(raw).hexdigest()})
    return {"state": "draft", "trust": "unknown", "source": data["source"], "execution_allowed": False,
            "reason": "isolation_unavailable", "size_bytes": total, "files": summaries}
