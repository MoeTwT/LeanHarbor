"""Offline run snapshots. Public views are projected from aggregate evidence only."""
from datetime import datetime, timezone
import hashlib
from html import escape
import json
import re
import shlex

from audit import _roots
import checks
import proof_policy
import verification_records


_STATES = ("PASS", "FAIL", "CANCELLED", "INTERRUPTED")
_MODES = ("quick", "daily", "full", "paper", "inherit")
_REPLAYS = ("passed", "failed", "cancelled", "not_run", "unavailable", "disabled")
_LIMITS = ("timeout_seconds", "lean_num_threads", "replay_threads", "replay_timeout_seconds",
           "replay_warn_seconds")
# Omit suspicious private input instead of printing a partially masked credential.
_SECRET = re.compile(r"(?i)(?:\b(?:github_pat_|gh[pousr]_)[\w-]+|://[^/\s]+@|"
                     r"(?:password|passwd|api[_-]?key|token|secret|authorization|credential|private[_-]?key)[\s:=]+\S|"
                     r"(?:^|[\s\"'=])(?:[A-Z]:[\\/]|/(?:home|var|tmp|root|data|opt|Users|run)/))")


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode()


def _count(n):
    return n if type(n) is int and n >= 0 else None


def _size(items):
    return len(items) if isinstance(items, list) else None


def _enum(value, allowed):
    return value if value in allowed else "unknown"


def _aggregate(run):
    """Never interpolate arbitrary branch, failure or theorem text into a shared view."""
    audit = run.get("audit") or {}
    options = run.get("options") or audit.get("options") or {}
    policy = audit.get("policy") or {}
    cov = policy.get("coverage") or {}
    axioms = policy.get("axioms") or {}
    execution = run.get("execution") or {}
    mode = _enum(options.get("mode"), _MODES)
    complete = mode != "quick" and audit.get("declarations_complete") is True
    replay = _enum(audit.get("leanchecker"), _REPLAYS) if complete else "not_run"
    reused = [phase for phase in ("audit", "replay") if phase in (execution.get("reused") or [])]
    state = _enum(run.get("state"), _STATES)
    summary = dict(state=state, mode=mode, targeted=bool(options.get("targets")),
                   strict=options.get("strict") is True, declarations_complete=complete,
                   kernel_replay=replay, reused=reused, provenance_known="reused" in execution,
                   theorem_count=_count(audit.get("theorem_count")) if complete else None,
                   unfinished_theorems=_count(audit.get("unfinished_count")) if complete else None,
                   unfinished_definitions=_size(audit.get("unfinished_definitions")) if complete else None,
                   declared_axioms=_size(audit.get("declared_axioms")) if complete else None,
                   blocked_axioms=_size(axioms.get("blocked")) if complete else None,
                   axiom_policy=_enum(axioms.get("policy"), ("off", "main", "all")),
                   policy_violations=_size(policy.get("violations")),
                   source_count=_count(cov.get("source_count")),
                   audited_sources=_count(cov.get("audited_count")) if complete else None,
                   excluded_sources=_size(cov.get("excluded")),
                   build=("passed" if state == "PASS" or complete else
                          "failed" if state == "FAIL" and run.get("stage") == "build" else "unknown"))
    summary["label"] = _label(summary)
    return summary


def _label(s):
    if s["state"] != "PASS":
        return s["state"].lower()
    if s["mode"] == "quick":
        return "target build only" if s["targeted"] else "build only"
    if not s["declarations_complete"]:
        return "audit unconfirmed"
    if s["unfinished_theorems"] or s["unfinished_definitions"]:
        return "unfinished proofs"
    if s["policy_violations"] or s["blocked_axioms"]:
        return "policy issues"
    if s["kernel_replay"] != "passed":
        return "replay unconfirmed"
    if s["targeted"]:
        return "targeted replay"
    if not s["source_count"] or s["source_count"] != s["audited_sources"] or s["excluded_sources"] != 0:
        return "limited coverage"
    if not s["strict"] or None in (s["unfinished_theorems"], s["unfinished_definitions"],
                                  s["policy_violations"]):
        return "replay only"
    return "replay passed"


def _badge(s):
    label = s["label"]
    color = "#ae3434" if s["state"] == "FAIL" else "#946112"
    if label == "replay passed":
        color = "#087761" if s["provenance_known"] and not s["reused"] else "#20618a"
    if s["reused"]:
        label += " · reused"
    elif not s["provenance_known"] and s["state"] == "PASS":
        label += " · legacy"
    width = 108 + 8 * len(label)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="24" role="img" '
            f'aria-label="LeanHarbor: {label}"><title>LeanHarbor: {label}</title>'
            f'<rect width="{width}" height="24" fill="{color}" rx="4"/>'
            '<path fill="#243b50" d="M4 0H90V24H4Q0 24 0 20V4Q0 0 4 0Z"/>'
            '<g fill="white" font-family="Verdana,sans-serif" font-size="12" text-anchor="middle">'
            f'<text x="45" y="16">LeanHarbor</text><text x="{(width+90)/2}" y="16">{label}</text>'
            '</g></svg>').encode()


def _safe(value):
    if isinstance(value, str):
        return "[omitted]" if _SECRET.search(value) else value
    if isinstance(value, list):
        return [_safe(v) for v in value]
    if isinstance(value, dict):
        return {k: _safe(v) for k, v in value.items()}
    return value


def _pick(obj, keys):
    return {k: _safe(obj[k]) for k in keys if k in obj}


def _scripts(commands):
    if commands is None:
        return None
    result = []
    for argv in commands:
        try:
            text = " ".join(argv)
            if checks.parse(text) == [tuple(argv)] and not _SECRET.search(text):
                result.append(list(argv))
                continue
        except (TypeError, ValueError):
            pass
        result.append(None)
    return result


def _private(run):
    audit = run.get("audit") or {}
    evidence = run.get("evidence") or {}
    policy = audit.get("policy") or {}
    execution = run.get("execution") or {}
    options = run.get("options") or audit.get("options") or {}
    watched = []
    statements = audit.get("statements") or []
    main = {s.get("name") for s in statements if s.get("kind") == "theorem"}
    index = {t.get("name"): t for t in audit.get("theorems", []) if t.get("name") in main}
    for row in statements:
        statement = _pick(row, ("name", "kind", "type", "value", "fingerprint"))
        if row.get("kind") == "theorem":
            statement.update(_pick(index.get(row.get("name"), {}), ("axioms", "module", "proof_fingerprint")))
        watched.append(statement)
    env = _pick(evidence, ("version", "toolchain", "mathlib_cache", "image_digest", "manifest_status"))
    env.setdefault("manifest_status", "unrecorded")
    env["manifest"] = None
    if env["manifest_status"] == "complete":
        raw = evidence.get("manifest")
        if isinstance(raw, str) and not _SECRET.search(raw):
            digest = hashlib.sha256(raw.encode()).hexdigest()
            if evidence.get("manifest_sha256", digest) == digest:
                env.update(manifest=raw, manifest_sha256=digest)
            else:
                env["manifest_status"] = "invalid"
        else:
            env["manifest_status"] = "redacted"
    if not env.get("toolchain"):
        env["lean_version_hint"] = _safe(audit.get("toolchain"))
    env["proof_settings"] = _pick(evidence.get("proof_settings") or {}, proof_policy.DEFAULTS)
    env["baseline"] = _pick(evidence.get("baseline") or {}, ("run_id", "sha"))
    env["checks"] = _scripts(evidence.get("checks"))
    return dict(run=_pick(run, ("id", "repo", "branch", "sha", "started", "finished", "duration_ms", "stage")),
                options=_pick(options, ("mode", "targets", "strict", "fail_fast", "leanchecker")),
                limits=_pick(run.get("limits") or {}, _LIMITS),
                provenance=_pick(execution, ("resumed_from", "replay_from", "recovered_from", "checkpoint_mode"))
                           | _pick(run, ("retry_from", "admission")),
                verification=_safe(verification_records.result(run)),
                warnings=_pick(audit.get("warnings") or {}, ("policy", "project", "dependency", "unknown", "blocking")),
                environment=env, statements=watched, modules=_safe(audit.get("modules")),
                axioms=_pick(audit, ("axioms", "declared_axioms")),
                axiom_review=_pick(policy.get("axioms") or {}, ("allowed", "blocked", "missing_theorems")),
                coverage=_pick(policy.get("coverage") or {}, ("policy", "excluded", "missing", "ambiguous",
                                                           "required", "missing_required")))


def _commands(data):
    run, env, opts = data["run"], data["environment"], data["options"]
    repo, sha = run.get("repo"), run.get("sha")
    if (not re.fullmatch(r"[\w.-]+/[\w.-]+", repo or "", re.ASCII)
            or not re.fullmatch("[0-9a-f]{40}", sha or "") or "targets" not in opts):
        return []
    try:
        targets = shlex.split(opts["targets"])
    except ValueError:
        return []
    if any(not t or t.startswith("-") or not t.isprintable() or "[omitted]" in t for t in targets):
        return []
    cmd = ["set -eu", "mkdir leanharbor-review", "cd leanharbor-review", "git init -q",
           f"git fetch --no-tags https://github.com/{repo}.git {sha}",
           f"git checkout --detach {sha}", f'test "$(git rev-parse HEAD)" = {sha}']
    if env.get("manifest"):
        cmd.extend(["# Save the JSON export as report.json beside leanharbor-review.",
                    """python3 -c 'import json,pathlib; pathlib.Path("lake-manifest.json").write_bytes(json.load(open("../report.json",encoding="utf-8"))["report"]["environment"]["manifest"].encode())'""",
                    f"echo '{env['manifest_sha256']}  lake-manifest.json' | sha256sum -c -"])
    cmd.append("lean --version")
    if not targets:
        cmd.append("lake check-build")
    cmd.append(shlex.join(["lake", "build", *targets]))
    modules = data["modules"]
    if opts.get("leanchecker") in ("yes", "auto") and modules:
        if all(m and not m.startswith("-") and m.isprintable() and "[omitted]" not in m for m in modules):
            cmd.append(shlex.join(["lake", "env", "leanchecker", "--verbose", *_roots(modules)]))
    if opts.get("strict"):
        if data.get("warnings", {}).get("policy") == "project":
            cmd.append("# This independent check is stricter: Lake also fails on dependency warnings.")
        cmd.append(shlex.join(["lake", "--wfail", "build", *targets]))
    for argv in env.get("checks") or []:
        if argv is None:
            cmd.append("# A custom check was omitted. Review its original configuration.")
        else:
            cmd.append(shlex.join(argv))
    return cmd


def _value(v):
    if v is None:
        return "unknown"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False, indent=2, sort_keys=True)
    return str(v)


def _rows(items):
    return "\n".join(f"{k.replace('_', ' ').capitalize()}  {_value(v)}" for k, v in items.items())


def _sections(data):
    s = data["summary"]
    yield "Recorded outcome", _rows(s)
    if data["scope"] == "redacted":
        yield "Scope", "Aggregate snapshot only. Identity, timestamps, statements and reproduction inputs are withheld."
        return
    run = dict(data["run"])
    for key in ("started", "finished"):
        if run.get(key) is not None:
            run[key] = datetime.fromtimestamp(run[key], timezone.utc).isoformat()
    yield "Revision and timing", _rows(run)
    yield "Verification settings", _rows(data["options"] | data["limits"] | data["provenance"])
    env = dict(data["environment"])
    manifest = env.pop("manifest")
    env["image_digest (operator supplied)"] = env.pop("image_digest", None)
    yield "Environment", _rows(env)
    if data["statements"]:
        for row in data["statements"]:
            yield "Protected declaration", _rows(row)
    else:
        yield "Protected declarations", "No protected statements recorded."
    yield "Project axioms and policy", _rows(data["axioms"] | data["axiom_review"]) or "Unknown"
    yield "Source coverage", _rows(data["coverage"]) or "Unknown"
    yield "Project modules", "\n".join(data["modules"] or []) or "Unknown"
    yield "Independent replay", (
        "Review the repository and scripts before running any command in an isolated environment.\n"
        "Install Git, Python 3, elan and the recorded toolchain. Use an empty directory.\n"
        "These commands exercise the build and requested replay where inputs are available.\n"
        "To repeat the declaration and policy checks, use the recorded LeanHarbor version,\n"
        "settings and baseline on the same revision. Missing evidence limits reproducibility.\n\n"
        + ("\n".join(data["commands"]) or "Insufficient safe inputs to generate commands."))
    if manifest:
        yield "lake-manifest.json", manifest


def _markdown(sections):
    # Repository text may itself contain Markdown and arbitrarily long code fences.
    parts = ["# LeanHarbor verification report"]
    for heading, value in sections:
        fence = "`" * max(3, 1 + max((len(m) for m in re.findall(r"`+", value)), default=0))
        parts.append(f"## {heading}\n\n{fence}\n{value}\n{fence}")
    return ("\n\n".join(parts) + "\n").encode()


def _html(sections, summary):
    # All summary fields come from the same aggregate projection as the badge.
    coverage = f"{_value(summary['audited_sources'])} / {_value(summary['source_count'])}"
    cards = (("Theorems", summary["theorem_count"]), ("Unfinished theorems", summary["unfinished_theorems"]),
             ("Audited sources", coverage), ("Kernel replay", summary["kernel_replay"]))
    metrics = "".join(f"<div><dt>{label}</dt><dd>{escape(_value(value))}</dd></div>"
                      for label, value in cards)
    status = escape(summary["label"].capitalize())
    if summary["reused"]:
        status += " · Reused " + " and ".join(summary["reused"])
    elif not summary["provenance_known"]:
        status += " · Reuse unknown"
    verdict = escape(summary["state"])
    headline = f'<p><strong>{verdict}</strong> {status}</p><dl>{metrics}</dl>'

    start = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LeanHarbor verification report</title>
<style>
body{margin:2rem auto;padding:0 5%;max-width:60rem;color:#173243;background:#fff;font:16px/1.5 system-ui,sans-serif}
h1{font-size:clamp(1.6rem,4vw,2.35rem);border-top:5px solid #087761;padding-top:1rem}
p{font-size:1.15rem}strong{font-size:.85em;padding:.3rem .65rem;margin-right:.4rem;border:1px solid;border-radius:.4rem}
dl{display:grid;gap:.75rem;grid-template-columns:repeat(auto-fit,minmax(min(12rem,100%),1fr))}
dl div{border:1px solid #b7cece;padding:.8rem;border-radius:.5rem;break-inside:avoid}
dd{font-size:1.25rem;font-weight:650;margin:0;overflow-wrap:anywhere}dt{color:#476270;font-size:.85rem}
h2{font-size:1.1rem;margin:1.8rem 0 .5rem;color:#056656;break-after:avoid}
pre{white-space:pre-wrap;overflow-wrap:anywhere;padding:1rem;background:#f1f6f8;border-radius:.5rem;margin:0;font:14px/1.55 monospace}
@media print{body{padding:0;margin:0}pre{padding:0;font-size:9pt;background:none}h2{margin-top:1rem}}
</style></head><body><main><h1>LeanHarbor verification report</h1>"""
    return (start + headline + "".join(f"<section><h2>{heading}</h2><pre>{escape(value)}</pre></section>"
                            for heading, value in sections) + "</main></body></html>\n").encode()


def render(run, fmt, redacted=False):
    """Return deterministic UTF-8 bytes. No checkout, network, clock or current configuration."""
    if run.get("state") not in _STATES or fmt not in ("html", "md", "json", "svg"):
        raise ValueError("Expected a completed run and html, md, json or svg")
    summary = _aggregate(run)
    if fmt == "svg":
        return _badge(summary)
    data = dict(schema="leanharbor.report.v1", scope="redacted" if redacted else "private", summary=summary)
    if not redacted:
        data.update(_private(run))
        data["commands"] = _commands(data)
    checksum = hashlib.sha256(_canonical(data)).hexdigest()
    if fmt == "json":
        return _canonical(dict(report=data, sha256=checksum)) + b"\n"
    sections = list(_sections(data))
    sections.append(("Integrity", f"SHA-256  {checksum}\n"
                     "Digest of the matching JSON export’s report object. This is not a signature.\n"
                     "Check report.json with Python 3.\n"
                     "import hashlib, json\n"
                     "d = json.load(open('report.json', encoding='utf-8'))\n"
                     "b = json.dumps(d['report'], ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()\n"
                     "assert hashlib.sha256(b).hexdigest() == d['sha256']"))
    return _html(sections, summary) if fmt == "html" else _markdown(sections)
