"""Versioned queue inputs and conservative, read-only projections of run evidence.

The job document is private. Only its scope and selected references may be
copied to an authenticated run report. A digest establishes consistency, not
the identity of an approver.
"""
from dataclasses import asdict, dataclass
from enum import Enum
import hashlib
import json
import re
import secrets
import shlex

import baseline_revisions
import checks
import proof_guard
import versions


JOB_SCHEMA = "leanharbor.job/v1"
RESULT_SCHEMA = "leanharbor.result/v1"


class Outcome(str, Enum):
    PASSED = "passed"
    PROOF_REJECTED = "proof_rejected"
    STATEMENT_CHANGED = "statement_changed"
    POLICY_VIOLATION = "policy_violation"
    PROOF_INCOMPLETE = "proof_incomplete"
    VERIFICATION_INCOMPLETE = "verification_incomplete"
    REVIEW_REQUIRED = "review_required"
    NOT_RUN = "not_run"


@dataclass(frozen=True)
class Scope:
    sha: str
    mode: str
    lake_targets: tuple[str, ...]
    required_theorems: tuple[str, ...]
    protected_definitions: tuple[str, ...]
    required_modules: tuple[str, ...]
    exclusions: tuple[str, ...]
    baseline_revision: str | None
    baseline_digest: str | None
    protection: str | None


@dataclass(frozen=True)
class TargetEvidence:
    run_id: str
    target: str
    scope_digest: str
    declaration: str
    outcome: Outcome
    reasons: tuple[str, ...]
    references: tuple[str, ...]
    # The existing explicit guard has no recursive closure witness.
    level: str | None = None


def _encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode()


def _scope(sha, options, policy, baseline):
    ref = baseline or {}
    return Scope(sha, options["mode"], tuple(shlex.split(options["targets"])),
                 *(tuple(policy[k].splitlines()) for k in
                   ("main_theorems", "protected_definitions", "required_modules", "exclude_paths")),
                 ref.get("revision_id"), ref.get("digest"), ref.get("protection"))


def freeze(worker, sha, options, origin):
    """Resolve inherited settings before enqueue. Never serialize a project or environment wholesale."""
    if origin not in ("automatic", "dashboard", "api") or not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("Invalid job source")
    policy = proof_guard.settings(worker.proof_settings)
    baseline = baseline_revisions.read({"proof_baseline": worker.proof_baseline})
    if baseline and not proof_guard.matches(proof_guard.watch(policy), baseline["statements"]):
        raise ValueError("Baseline does not cover the requested protected declarations")
    # A path in the pinned commit identifies the requested Lean toolchain.
    # Record the actual version separately after checkout, never from the web host.
    tools = dict(verifier=versions.VERSION, image_digest=worker.image_digest,
                 toolchain_source="lean-toolchain", leanchecker=options["leanchecker"])
    data = dict(schema=JOB_SCHEMA, project=worker.ident, repo=worker.repo, branch=worker.branch,
                sha=sha, options=options, policy=policy, baseline=baseline, tools=tools,
                scope=asdict(_scope(sha, options, policy, baseline)),
                checks=worker.checks, warning_policy=worker.warning_policy,
                checkpoint_mode=worker.checkpoint_mode, mathlib_cache=worker.cache,
                limits=worker.default_limits)
    encoded = _encode(data)
    return dict(json.loads(encoded), job_id=secrets.token_hex(16), origin=origin,
                scope_digest=hashlib.sha256(encoded).hexdigest())


def validate(worker, snapshot):
    """Recheck the worker binding and executable fields before launching any job command."""
    try:
        data = snapshot.copy()
        digest = data.pop("scope_digest")
        job_id, origin = data.pop("job_id"), data.pop("origin")
        options = data["options"]
        policy = proof_guard.settings(data["policy"])
        baseline = baseline_revisions.read({"proof_baseline": data["baseline"]})
        scope = _scope(data["sha"], options, policy, baseline)
        tools = data["tools"]
        mode, checker = options["mode"], options["leanchecker"]
        if (options.keys() != {"mode", "strict", "leanchecker", "targets", "fail_fast"}
                or mode not in ("inherit", "quick", "daily", "full", "paper")
                or type(options["fail_fast"]) is not bool or type(options["strict"]) is not bool
                or checker not in ("auto", "yes", "no")
                or (mode in ("quick", "daily") and checker != "no")
                or (mode == "quick" and options["strict"])
                or (mode in ("full", "paper") and (not options["strict"] or checker != "yes"))):
            raise ValueError
        if (data["schema"] != JOB_SCHEMA or not re.fullmatch("[0-9a-f]{32}", job_id)
                or origin not in ("automatic", "dashboard", "api")
                or hashlib.sha256(_encode(data)).hexdigest() != digest
                or (data["project"], data["repo"], data["branch"]) != (worker.ident, worker.repo, worker.branch)
                or not re.fullmatch("[0-9a-f]{40}", data["sha"])
                or policy != data["policy"] or baseline != data["baseline"]
                or (baseline and not proof_guard.matches(proof_guard.watch(policy), baseline["statements"]))
                or _encode(asdict(scope)) != _encode(data["scope"])
                or tools["verifier"] != versions.VERSION or tools["toolchain_source"] != "lean-toolchain"
                or (tools["image_digest"] is not None and tools["image_digest"] != worker.image_digest)
                or tools["leanchecker"] != options["leanchecker"]
                or data["warning_policy"] not in ("project", "all")
                or data["mathlib_cache"] not in ("yes", "no", "auto")
                or data["checkpoint_mode"] not in ("off", "reuse")
                or data["limits"].keys() != worker.default_limits.keys()
                or any(v is not None and (type(v) is not int or v <= 0) for v in data["limits"].values())
                or data["limits"]["timeout_seconds"] is None):
            raise ValueError
        # Reparse the stored argv, including the interpreter, using the original allowlist.
        commands = checks.parse("\n".join(" ".join(argv) for argv in data["checks"]))
        if _encode(commands) != _encode(data["checks"]):
            raise ValueError
        return commands
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, RecursionError) as exc:
        raise ValueError("Invalid or incompatible job snapshot") from exc


def admission(job):
    fields = ("job_id", "origin", "scope_digest", "scope", "tools", "limits")
    if not job or not all(k in job for k in fields):
        return None
    body = {k: v for k, v in job.items() if k not in ("job_id", "origin", "scope_digest")}
    if hashlib.sha256(_encode(body)).hexdigest() != job["scope_digest"]:
        return None
    return {k: job[k] for k in fields}


def _target(run, digest, name, row, change):
    audit = run.get("audit") or {}
    if (run.get("options") or {}).get("mode") == "quick":
        outcome, reason, presence = Outcome.NOT_RUN, "build_only", "not_run"
    elif not audit.get("declarations_complete"):
        outcome, reason, presence = Outcome.VERIFICATION_INCOMPLETE, "audit_incomplete", "unknown"
    elif not row:
        outcome, reason, presence = Outcome.POLICY_VIOLATION, "required_target_missing", "absent"
    elif change == "changed":
        outcome, reason, presence = Outcome.STATEMENT_CHANGED, "statement_changed", "present"
    elif row.get("unfinished"):
        outcome, reason, presence = Outcome.PROOF_INCOMPLETE, "unfinished", "present"
    else:
        # A clean row alone says nothing about its dependency closure.
        outcome, reason, presence = Outcome.VERIFICATION_INCOMPLETE, "closure_unverified", "present"
    evidence = TargetEvidence(run["id"], name, digest, presence, outcome, (reason,),
                              ("audit.theorems",) if row else ())
    return dict(asdict(evidence), outcome=evidence.outcome.value,
                reasons=list(evidence.reasons), references=list(evidence.references))


def result(run):
    """Supplement the old state without retroactively awarding a proof or an evidence level."""
    bound = run.get("admission")
    record = dict(schema=RESULT_SCHEMA, state=run["state"], scope=None, outcome=None, level=None,
                  original_status="unknown", target_results=[], missing_evidence=["job_snapshot"])
    if (not isinstance(bound, dict) or not isinstance(bound.get("scope"), dict)
            or bound["scope"].get("sha") != run.get("sha") or not run.get("job_id")
            or bound.get("job_id") != run.get("job_id") or bound.get("scope_digest") != run.get("scope_digest")):
        return record
    scope = bound["scope"]
    audit = run.get("audit") or {}
    policy = audit.get("policy") or {}
    guard = policy.get("guard") or {}
    required = scope["required_theorems"]
    rows = {row["name"]: row for row in audit.get("theorems", []) if row.get("name") in required}
    changes = {row["name"]: row.get("status") for row in guard.get("changes", [])}
    targets = [_target(run, bound["scope_digest"], name, rows.get(name), changes.get(name)) for name in required]
    missing = ["recursive_original" if scope["baseline_digest"] else "approved_original"]
    if not required:
        missing.append("required_theorems")
    if scope["mode"] == "quick" or not audit.get("declarations_complete"):
        missing.append("complete_audit")
    if audit.get("leanchecker") != "passed":
        missing.append("kernel_replay")
    kind = (run.get("failure") or {}).get("kind")
    outcome = Outcome.VERIFICATION_INCOMPLETE
    if "changed" in changes.values():
        outcome = Outcome.STATEMENT_CHANGED
    elif policy.get("violations") or any(t["declaration"] == "absent" for t in targets):
        outcome = Outcome.POLICY_VIOLATION
    elif kind == "replay_rejected":
        outcome = Outcome.PROOF_REJECTED
    elif audit.get("unfinished_count") or audit.get("unfinished_definitions"):
        outcome = Outcome.PROOF_INCOMPLETE
    elif run["state"] == "PASS" and (run.get("execution") or {}).get("build_passed") is True and (
            scope["mode"] == "quick" or
            (audit.get("declarations_complete") and audit.get("ok") and
             (bound["tools"]["leanchecker"] != "yes" or audit.get("leanchecker") == "passed"))):
        outcome = Outcome.PASSED
    # M1 can attest the build separately. M3 will evaluate higher cumulative levels.
    level = "L1" if (run.get("execution") or {}).get("build_passed") is True else None
    return dict(record, scope=scope, scope_digest=bound["scope_digest"], outcome=outcome.value,
                level=level, original_status="open" if required else "unknown",
                target_results=targets, missing_evidence=missing)
