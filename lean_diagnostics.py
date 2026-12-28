"""Extract bounded, Lean diagnostics from untrusted terminal output."""
from collections import defaultdict
import re
from urllib.parse import quote

# Keep resources bounded even when a large warning stream precedes the first error.
MAX_ITEMS = 200
MAX_TEXT = 256 * 1024
MAX_CONTEXT = 32 * 1024
MAX_MESSAGE = 4096
MAX_PATH = 2048
_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x1b\x07\r\n]*(?:\x07|\x1b\\))")
_LEVEL = re.compile(r"(error|warning|info)(?:\([^()\n]{1,128}\))?:[ \t]*", re.I)
_LOCATION = re.compile(r"(.+?\.lean):([0-9]{1,9}):([0-9]{1,9}):[ \t]*", re.I)
# Do not attach later Lake status lines or application commands to the last proof.
_BOUNDARY = re.compile(
    r"^(?:\$ |→ |\[(?:Audit|Replay|Run|Limits|Quick|Transfer|Cache|Strict|Check)\]"
    r"|(?:[✖✔⚠ℹ⠁-⣿]\ufe0f?\s*)?\[[0-9]+/[0-9]+\]|✖ |✔ |⚠ |ℹ "
    r"|(?:PASS|FAIL|CANCELLED|INTERRUPTED)\b|Audit: |trace: |fatal: "
    r"|Some required targets logged failures:|Build completed\b|Building \S+ \()")
PROOF_MARKER = re.compile(r"\b(?:sorry(?:Ax)?|admit)\b", re.I)
_GOAL = re.compile(r"^[ \t]*⊢[ \t]*(.*)$")


def github_source_url(repo, sha, file, line):
    """Link only project-relative Lean sources at a fixed GitHub commit."""
    if (not isinstance(repo, str) or not re.fullmatch(r"[\w-]+/[\w.-]+", repo, re.ASCII)
            or repo.split("/")[1] in (".", "..")
            or not isinstance(sha, str) or not re.fullmatch("[0-9a-fA-F]{40}", sha)
            or type(line) is not int or not 1 <= line <= 999999999
            or not isinstance(file, str) or len(file) > MAX_PATH or not file.endswith(".lean")
            or not file.isprintable() or "\\" in file or ":" in file):
        return None
    path = re.sub(r"^(?:\./)+", "", file)
    if any(part.lower() in ("", ".", "..", ".lake", ".git") for part in path.split("/")):
        return None
    return f"https://github.com/{repo}/blob/{sha}/{quote(path)}#L{line}"


def _header(line):
    # Lake prefixes severity, while plain lean prints it after the location.
    prefix = _LEVEL.match(line)
    # Runtime failures can have no Lean source location at all.
    message = line[prefix.end():] if prefix and prefix[1].lower() == "error" else line
    if message.lower().startswith("uncaught exception:"):
        return dict(file="", line=0, column=0, level="error",
                    message=message[:MAX_MESSAGE], truncated=len(message) > MAX_MESSAGE)
    location = _LOCATION.match(line, prefix.end() if prefix else 0)
    if not location:
        if prefix and prefix[1].lower() == "warning":
            message = line[prefix.end():]
            return dict(file="", line=0, column=0, level="warning",
                        message=message[:MAX_MESSAGE], truncated=len(message) > MAX_MESSAGE)
        return None
    file, row, column = location.groups()
    file = re.sub(r"^(?:\./)+", "", file)
    if len(file) > MAX_PATH:
        return None
    inner = _LEVEL.match(line, location.end())
    level = prefix or inner
    message = line[(inner or location).end():]
    return dict(file=file, line=int(row), column=int(column),
                level=level[1].lower() if level else "error",
                message=message[:MAX_MESSAGE], truncated=len(message) > MAX_MESSAGE)


def _goals(context):
    goals = []
    active = None
    for line in context.splitlines():
        match = _GOAL.match(line)
        if match:
            active = [match[1]]
            goals.append(active)
        elif active and line.startswith((" ", "\t")) and line.strip():
            active.append(line)
        else:
            active = None
    return ["\n".join(parts).strip() for parts in goals]


def diagnostic_priority(item):
    """Smallest first. Omit ordinary dependency warnings before proof warnings."""
    if item["level"] == "error":
        return 0
    if item["level"] != "warning":
        return 4
    if item.get("proof_sensitive"):
        return 1
    return 3 if item.get("origin") == "dependency" else 2


def diagnostics(text, annotate=None):
    """Keep multiline hypotheses and goals, reserving space for late errors.

    Prefer errors over warnings over informational messages when a limit is hit.
    Retained messages stay in source order. Context excludes the location line.
    """
    groups = defaultdict(list)
    sizes = defaultdict(int)
    current = None
    start = 0
    context = []
    size = 0

    def finish():
        if current is None:
            return
        if annotate:
            annotate(current)
        level = diagnostic_priority(current)
        if len(groups[level]) >= MAX_ITEMS or sizes[level] >= MAX_TEXT:
            return
        body = "\n".join(context).rstrip("\n")
        current.update(context=body, goals=_goals(body))
        cost = len(current["file"]) + len(current["message"]) + len(body)
        groups[level].append((start, cost, current))
        sizes[level] += cost

    for i, raw in enumerate(text.splitlines()):
        line = _ANSI.sub("", raw)
        stop = bool(_BOUNDARY.match(line))
        header = None if stop else _header(line)
        if header and header["level"] == "warning" and PROOF_MARKER.search(line):
            header["proof_sensitive"] = True
        if header or stop or _LEVEL.match(line):
            finish()
            current, start, context, size = header, i, [], 0
        elif current is not None:
            remaining = MAX_CONTEXT - size
            if remaining > 0:
                context.append(line[:remaining])
                size += len(line) + 1
            if len(line) > remaining:
                current["truncated"] = True
    finish()

    selected = []
    total = 0
    for level in sorted(groups):
        for index, cost, item in groups[level]:
            if len(selected) >= MAX_ITEMS or total + cost > MAX_TEXT:
                break
            selected.append((index, item))
            total += cost
    return [item for _, item in sorted(selected)]
