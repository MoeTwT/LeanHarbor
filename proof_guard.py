"""Bind an audited statement snapshot to a monitored branch, outside the repository."""
import re

import proof_policy
import theorem_lock


def settings(project):
    values = proof_policy.normalize(project)
    if values["protected_definitions"] and not values["main_theorems"]:
        raise ValueError("Protected definitions require a main theorem")
    if set(values["protected_definitions"].splitlines()) & set(values["main_theorems"].splitlines()):
        raise ValueError("A protected name cannot be both a theorem and a definition")
    return values


def watch(values):
    return {"theorems": values["main_theorems"].splitlines(),
            "definitions": values["protected_definitions"].splitlines()}


def enforced(values):
    return bool(values["main_theorems"] or values["axiom_policy"] != "off"
                or values["coverage_policy"] != "report")


def metadata(baseline):
    return {k: baseline[k] for k in ("sha", "run_id")} if baseline else None


def matches(names, rows):
    expected = {("theorem", name) for name in names["theorems"]}
    expected.update(("definition", name) for name in names["definitions"])
    return (bool(names["theorems"]) and isinstance(rows, list) and len(rows) == len(expected)
            and all(isinstance(row, dict) and isinstance(row.get("name"), str)
                    and row.get("kind") in ("theorem", "definition") and (row["kind"], row["name"]) in expected
                    and isinstance(row.get("type"), str) and row["type"]
                    and isinstance(row.get("fingerprint"), str)
                    and re.fullmatch("[a-f0-9]{64}", row["fingerprint"])
                    for row in rows)
            and theorem_lock.compare(names, rows, rows)["ok"])


def pin(project, run):
    names = watch(settings(project))
    run = run or {}
    audit = run.get("audit") or {}
    options = run.get("options") or {}
    if (run.get("state") != "PASS" or run.get("repo") != project["repo"]
            or run.get("branch") != project["branch"]
            or not isinstance(audit, dict) or audit.get("ok") is not True
            or audit.get("declarations_complete") is False
            or not isinstance(options, dict) or options.get("mode") == "quick"
            or not isinstance(run.get("sha"), str) or not re.fullmatch("[a-f0-9]{40}", run["sha"])
            or not isinstance(run.get("id"), str) or not re.fullmatch("[a-f0-9]{32}", run["id"])
            or not matches(names, audit.get("statements"))):
        raise ValueError("Select a passing audit with matching protected names")
    rows = audit["statements"]
    return dict(sha=run["sha"], run_id=run["id"], statements=rows)


def evaluate(work, report, values, baseline):
    policy = proof_policy.evaluate(work, report, values)
    names = watch(values)
    current = report.get("statements", [])
    guard = theorem_lock.compare(names, baseline["statements"] if baseline else [], current)
    guard["baseline_sha"] = baseline["sha"] if baseline else None
    guard["baseline_run_id"] = baseline["run_id"] if baseline else None
    # Before pinning, require all watched declarations to exist with the expected kind.
    # Never turn a missing or damaged pinned snapshot into an unprotected first run.
    if not baseline:
        guard["ok"] = not names["theorems"] or matches(names, current)
    elif not matches(names, baseline["statements"]):
        guard["ok"] = False
    policy["guard"] = guard
    if not guard["ok"]:
        for change in guard["changes"]:
            if change["status"] not in ("unchanged", "unbaselined"):
                policy["violations"].append(f"{change['kind']} {change['name']}: {change['status']}")
        if not policy["violations"]:
            policy["violations"].append("Protected declaration missing or invalid baseline")
    return policy
