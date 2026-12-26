"""Compare explicitly selected compiled declarations to a trusted prior snapshot."""
import hashlib
import json
import re


def fingerprint_statements(statements):
    """Hash the inspector's structural keys, never the display strings or proofs."""
    result = []
    seen = set()
    for row in statements:
        name, kind = row.get("name"), row.get("kind")
        if not name or name in seen or kind not in ("theorem", "definition"):
            raise ValueError("Ambiguous protected declaration")
        seen.add(name)
        snapshot = {"name": name, "kind": kind}
        keys = ["LeanHarbor.statement.v1", name, kind]
        for field in (("type", "value") if kind == "definition" else ("type",)):
            key = row.get(field + "_key")
            display = row.get(field)
            if (not isinstance(key, str) or not key or len(key.encode()) > 524288
                    or not isinstance(display, str) or not display or len(display.encode()) > 16384):
                raise ValueError("Invalid or oversized protected declaration")
            snapshot[field] = display
            keys.append(key)
        payload = json.dumps(keys, ensure_ascii=False, separators=(",", ":")).encode()
        snapshot["fingerprint"] = hashlib.sha256(payload).hexdigest()
        result.append(snapshot)
    return result


def _index(statements):
    index = {}
    for item in statements or ():
        name = item["name"]
        if name in index:
            raise ValueError("Duplicate protected declaration")
        index[name] = item
    return index


def compare(watch, baseline, current):
    """Missing entries, replacements of the wrong kind and absent baselines fail closed."""
    old = _index(baseline)
    new = _index(current)
    changes = []
    for kind in ("theorem", "definition"):
        for name in watch.get(kind + "s", []):
            before, after = old.get(name), new.get(name)
            if not after or after.get("kind") != kind:
                status = "missing"
            elif (not before or before.get("kind") != kind
                  or not re.fullmatch("[a-f0-9]{64}", before.get("fingerprint") or "")):
                status = "unbaselined"
            elif after.get("fingerprint") != before["fingerprint"]:
                status = "changed"
            else:
                status = "unchanged"
            changes.append(dict(name=name, kind=kind, status=status, before=before, after=after))
    return dict(ok=all(row["status"] == "unchanged" for row in changes), changes=changes)
