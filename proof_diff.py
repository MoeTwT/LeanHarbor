"""Compare two recorded declaration inventories, without reading the checkout or logs."""
import re
import shlex

from lean_diagnostics import github_source_url


STATUSES = ("all", "added", "removed", "changed", "type", "proof", "closed", "reopened",
            "axioms", "dependencies", "main", "unknown", "unchanged")
_DIGEST = re.compile("[a-f0-9]{64}")


def _names(values):
    if values is None:
        return None
    if not isinstance(values, list) or not all(isinstance(v, str) and v for v in values):
        raise ValueError("Invalid declaration list")
    return set(values)


def _delta(old, new):
    if old is None or new is None:
        return None
    return dict(added=sorted(new - old), removed=sorted(old - new))


def _index(rows):
    result = {}
    if not isinstance(rows, list):
        raise ValueError("No declaration audit for this run")
    for row in rows:
        name = row.get("name") if isinstance(row, dict) else None
        if not isinstance(name, str) or not name or name in result:
            raise ValueError("Invalid or duplicated declaration name")
        result[name] = row
    return result


def _unfinished(row):
    if "sorryAx" in (row.get("axioms") or []) or "sorryAx" in (row.get("direct_axioms") or []):
        return True
    if type(row.get("unfinished")) is bool:
        return row["unfinished"]
    return False if isinstance(row.get("axioms"), list) else None


def _digest(value):
    return value if isinstance(value, str) and _DIGEST.fullmatch(value) else None


def _different(a, b):
    return a != b if a and b else None


class _Inventory:
    def __init__(self, run):
        audit = run.get("audit")
        if run.get("state") == "RUNNING" or not isinstance(audit, dict):
            raise ValueError("No declaration audit for this run")
        options = audit.get("options") or run.get("options") or {}
        self.rows = _index(audit.get("theorems"))
        # Old reports preallocate an empty list before starting the inspector. A failed
        # scan must not look like a revision which deleted every theorem.
        complete = audit.get("declarations_complete")
        if (options.get("mode") == "quick" or complete is False
                or audit.get("theorem_count", len(self.rows)) != len(self.rows)
                or (not self.rows and complete is not True and audit.get("ok") is not True)):
            raise ValueError("Incomplete declaration audit")
        policy = audit.get("policy") or {}
        coverage = policy.get("coverage") or {}
        self.gaps = any(coverage.get(k) for k in ("missing", "ambiguous", "missing_required"))
        self.statements = {n: row for n, row in _index(audit.get("statements", [])).items()
                           if row.get("kind") == "theorem"}
        self.main = set(self.statements)
        for change in (policy.get("guard") or {}).get("changes", []):
            if change.get("kind") == "theorem":
                self.main.add(change["name"])
        self.modules = _names(audit.get("modules"))
        self.declared = _names(audit.get("declared_axioms"))
        targets = options.get("targets")
        if isinstance(targets, str):
            targets = shlex.split(targets)
        if targets is not None:
            targets = sorted(_names(targets))
        unfinished = [_unfinished(row) for row in self.rows.values()]
        count = sum(unfinished) if None not in unfinished else audit.get("unfinished_count")
        self.info = dict(id=run["id"], sha=run["sha"], repo=run["repo"], branch=run["branch"],
                         state=run.get("state"), duration_ms=run.get("duration_ms"),
                         peak_rss_bytes=(audit.get("replay") or {}).get("peak_rss_bytes"),
                         theorem_count=len(self.rows), unfinished_count=count,
                         declared_axiom_count=len(self.declared) if self.declared is not None else None,
                         module_count=len(self.modules) if self.modules is not None else None,
                         main_theorems=sorted(self.main), toolchain=audit.get("toolchain"),
                         targets=targets, mode=options.get("mode"))

    def type_key(self, name):
        # Both inspector versions use LeanHarbor.statement.v1 for theorem types.
        return (_digest(self.rows[name].get("type_fingerprint")) or
                _digest(self.statements.get(name, {}).get("fingerprint")))

    def text(self, name):
        return self.statements.get(name, {}).get("type") or self.rows.get(name, {}).get("type")

    def detail(self, name):
        row = self.rows.get(name)
        if not row:
            return None
        line, source = row.get("line"), row.get("source")
        return dict(module=row.get("module"), type=self.text(name),
                    type_truncated=bool(row.get("type_truncated") and name not in self.statements),
                    unfinished=_unfinished(row), dependencies=row.get("dependencies"),
                    axioms=row.get("axioms"), source=source, line=line,
                    source_url=github_source_url(self.info["repo"], self.info["sha"], source, line))


def _classify(old, new, name):
    left, right = old.rows.get(name), new.rows.get(name)
    if not left or not right:
        return ("added" if right else "removed"), [], None, None, False
    # Never compare pretty-printer output to infer changes in kernel expressions.
    typ = _different(old.type_key(name), new.type_key(name))
    proof = _different(_digest(left.get("proof_fingerprint")), _digest(right.get("proof_fingerprint")))
    changes = []
    if typ:
        changes.append("type")
    if proof:
        changes.append("proof")
    partial = typ is None or proof is None
    if not left.get("module") or not right.get("module"):
        partial = True
    elif left["module"] != right["module"]:
        changes.append("module")
    before, after = _unfinished(left), _unfinished(right)
    if before is None or after is None:
        partial = True
    elif before != after:
        changes.append("closed" if before else "reopened")
    for field in ("axioms", "dependencies"):
        a, b = _names(left.get(field)), _names(right.get(field))
        if a is None or b is None:
            partial = True
        elif a != b:
            changes.append(field)
    status = "changed" if changes else "unknown" if partial else "unchanged"
    return status, changes, typ, proof, partial


def compare(base, head, *, q="", status="all", offset=0, limit=50):
    """Diff by exact qualified name. Counts always describe the unfiltered comparison."""
    if (not isinstance(q, str) or len(q) > 256 or status not in STATUSES
            or type(offset) is not int or not 0 <= offset <= 2**31-1
            or type(limit) is not int or not 1 <= limit <= 100):
        raise ValueError("Invalid comparison query")
    if not base or not head or base["id"] == head["id"]:
        raise ValueError("Select two different runs")
    if base["repo"] != head["repo"] or base["branch"] != head["branch"]:
        raise ValueError("Select two runs from the same repository and branch")
    old, new = _Inventory(base), _Inventory(head)
    warnings = [code for key, code in (("targets", "scope"), ("mode", "mode"),
                                        ("toolchain", "toolchain"), ("main_theorems", "main"))
                if old.info[key] != new.info[key]]
    if old.modules != new.modules:
        warnings.append("modules")
    if old.gaps or new.gaps:
        warnings.append("coverage")

    counts = dict.fromkeys(STATUSES, 0)
    main = old.main | new.main
    needle = q.strip().casefold()
    matches, partial = [], False
    # Store names only until pagination. Old reports can have thousands of unknowns.
    for name in old.rows.keys() | new.rows.keys():
        kind, changes, _, _, missing = _classify(old, new, name)
        partial |= missing
        categories = [kind]
        if kind != "unchanged":
            categories.append("all")
        if name in main:
            categories.append("main")
        categories.extend(c for c in changes if c in counts)
        for category in categories:
            counts[category] += 1
        if status not in categories:
            continue
        if needle and needle not in name.casefold() and not any(
                needle in (value or "").casefold() for inv in (old, new)
                for value in (inv.rows.get(name, {}).get("module"), inv.text(name))):
            continue
        matches.append((kind == "unknown", name not in main, name))
    if partial:
        warnings.append("partial")
    matches.sort()
    items = []
    for _, _, name in matches[offset:offset+limit]:
        kind, changes, typ, proof, _ = _classify(old, new, name)
        before, after = old.detail(name), new.detail(name)
        deltas = {k: _delta(_names((before or {}).get(k)), _names((after or {}).get(k)))
                  for k in ("axioms", "dependencies")}
        items.append(dict(name=name, status=kind, is_main=name in main, before=before, after=after,
                          changes=changes, type_changed=typ, proof_changed=proof, **deltas))
    return dict(base=old.info, head=new.info, counts=counts, total=len(matches), offset=offset,
                limit=limit, items=items, warnings=warnings, modules=_delta(old.modules, new.modules),
                declared_axioms=_delta(old.declared, new.declared))
