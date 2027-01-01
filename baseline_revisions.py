"""Immutable explicit declaration locks. Only the registry selects an active revision."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import time

import proof_guard


_CHANGED = "Baseline changed. Refresh and try again."
_INVALID = "Invalid baseline snapshot"
_CONTENT = {"sha", "run_id", "statements"}


def _encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode()


def _digest(value):
    return hashlib.sha256(_encoded(value)).hexdigest()


@contextmanager
def registry_lock(registry, *, exclusive=True):
    """A stable inode shared by Web writers and read-only Sync/Verify mounts."""
    fd = os.open(Path(registry).parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        yield
    finally:
        os.close(fd)


def _sync(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def _staged(path, payload, *, immutable=False):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".baseline-", delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(payload)
            out.flush()
            if immutable:
                os.fchmod(out.fileno(), 0o400)
            os.fsync(out.fileno())
            out.close()
            if tmp.read_bytes() != payload:
                raise OSError("Incomplete registry write")
            yield tmp
        finally:
            tmp.unlink(missing_ok=True)


class RegistryPublishedError(OSError):
    """The registry is already visible. Do not discard credentials it references."""


def save_registry(registry, entries):
    """Replace the registry only after all bytes are durable on the same volume."""
    with _staged(registry, _encoded(entries)) as tmp:
        os.replace(tmp, registry)
    try:
        _sync(registry.parent)
    except OSError as exc:
        raise RegistryPublishedError("Registry published but directory sync failed") from exc


def _publish(registry, record):
    """Link once. Even an interrupted retry cannot overwrite a previous archive."""
    directory = registry.parent / "baselines"
    directory.mkdir(mode=0o700, exist_ok=True)
    _sync(registry.parent)
    payload = _encoded(record)
    revision = hashlib.sha256(payload).hexdigest()
    path = directory / (revision + ".json")
    with _staged(path, payload, immutable=True) as tmp:
        try:
            os.link(tmp, path)
        except FileExistsError:
            if path.read_bytes() != payload:
                raise ValueError(_INVALID) from None
    _sync(directory)
    return revision


def _binding(project):
    return {key: project[key] for key in ("id", "repo", "branch")}


def revision(registry, project, revision_id):
    """Allow only committed revisions for this binding, never orphan files."""
    binding = _binding(project)
    if (not isinstance(revision_id, str) or not re.fullmatch("[a-f0-9]{64}", revision_id)
            or not any(item["binding"] == binding and revision_id in (item["parent_id"], item["revision_id"])
                       for item in project.get("_baseline_history", []))):
        raise ValueError("Unknown baseline revision")
    path = registry.parent / "baselines" / (revision_id + ".json")
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
            payload = source.read()
    except OSError:
        raise ValueError("Baseline archive unavailable") from None
    if hashlib.sha256(payload).hexdigest() != revision_id:
        raise ValueError(_INVALID)
    record = json.loads(payload)
    if record["binding"] != binding:
        raise ValueError(_INVALID)
    return record


def _inline(snapshot, revision_id):
    data = snapshot | {"revision_id": revision_id}
    return data | {"digest": _digest(data)}


def read(project, registry=None):
    """Validate an inline/frozen lock. Reading a 1.1.4 lock never upgrades or writes it."""
    raw = project.get("proof_baseline")
    history = project.get("_baseline_history", [])
    if not isinstance(history, list) or (history and (
            not isinstance(history[-1], dict) or not {"activation_id", "revision_id"} <= history[-1].keys())):
        raise ValueError(_INVALID)
    if raw is None:
        if history and history[-1]["revision_id"] is not None:
            raise ValueError(_INVALID)
        return None
    if not isinstance(raw, dict) or not _CONTENT <= raw.keys():
        raise ValueError(_INVALID)
    if raw.keys() == _CONTENT:
        raw = _inline(raw | {"protection": "legacy_explicit"}, None)
    if (raw.keys() != _CONTENT | {"revision_id", "digest", "protection"}
            or not isinstance(raw["sha"], str) or not re.fullmatch("[a-f0-9]{40}", raw["sha"])
            or not isinstance(raw["run_id"], str) or not re.fullmatch("[a-f0-9]{32}", raw["run_id"])
            or raw["digest"] != _digest({k: v for k, v in raw.items() if k != "digest"})):
        raise ValueError(_INVALID)
    rev = raw["revision_id"]
    if (raw["protection"] not in ("explicit", "legacy_explicit")
            or (rev is None and raw["protection"] != "legacy_explicit")
            or (rev is not None and (not isinstance(rev, str) or not re.fullmatch("[a-f0-9]{64}", rev)))
            or (history and (rev is None or history[-1]["revision_id"] != rev))):
        raise ValueError(_INVALID)
    rows = raw["statements"]
    if not isinstance(rows, list) or not all(isinstance(row, dict) and isinstance(row.get("name"), str)
                                             and row["name"] for row in rows):
        raise ValueError(_INVALID)
    names = {kind + "s": [r.get("name") for r in rows if r.get("kind") == kind]
             for kind in ("theorem", "definition")}
    if "main_theorems" in project:
        names = proof_guard.watch(proof_guard.settings(project))
    if not proof_guard.matches(names, rows):
        raise ValueError(_INVALID)
    if registry is not None and rev is not None:
        archive = revision(registry, project, rev)
        event = history[-1]
        if (_inline(archive["snapshot"], rev) != raw or archive["activation_id"] != event["activation_id"]
                or archive["parent_id"] != event["parent_id"] or archive["binding"] != event["binding"]):
            raise ValueError(_INVALID)
    return raw


def parent(project, active):
    """An unlock has a generation too, so stale editors cannot re-lock after an ABA."""
    if active:
        return active["revision_id"] or active["digest"]
    history = project.get("_baseline_history")
    return history[-1]["activation_id"] if history else None


def _archive(project, snapshot, parent_id=None, activation_id=None, evidence=None, restored_from=None):
    evidence = evidence or {}
    settings = evidence.get("proof_settings")
    policy = ({key: settings[key] for key in proof_guard.settings({}) if key in settings}
              if isinstance(settings, dict) else None)
    return dict(schema=1, binding=_binding(project), snapshot=snapshot, parent_id=parent_id,
                activation_id=activation_id, restored_from=restored_from,
                source="legacy_lock" if snapshot["protection"] == "legacy_explicit" else "trusted_audit",
                expected_targets=proof_guard.watch(proof_guard.settings(project)),
                policy=policy, semantic_review=None, recursive_graph=None,
                environment={key: evidence.get(key) for key in
                             ("version", "toolchain", "manifest_sha256", "image_digest")})


def _diff(old, new):
    def index(item):
        return {(r["kind"], r["name"]): r["fingerprint"] for r in item["statements"]} if item else {}

    before, after = index(old), index(new)
    return [dict(kind=kind, name=name, before=before.get((kind, name)), after=after.get((kind, name)))
            for kind, name in sorted(before.keys() | after.keys())
            if before.get((kind, name)) != after.get((kind, name))]


def prepare(registry, project, data, journal):
    """Stage an activation under registry_lock. Commit history and pointer in one save_registry."""
    action = data.get("action")
    if action not in ("lock", "replace", "unlock", "restore"):
        raise ValueError("Invalid baseline request")
    key = "revision_id" if action == "restore" else "run_id"
    if (not {"id", "action", key} <= data.keys() <= {"id", "action", key, "expected_parent", "reason"}
            or not isinstance(data[key], str)
            or (key == "run_id" and not re.fullmatch("[a-f0-9]{32}", data[key]))):
        raise ValueError("Invalid baseline request")
    active = read(project, registry)
    # A pre-upgrade client supplies just a run ID. That identifies the original
    # lock once, but cannot distinguish re-activations of that run (ABA).
    log = project.get("_baseline_history", [])
    compatible = (action == "lock" and not log) or (
        action == "unlock" and (not log or (len(log) == 1 and log[0]["action"] == "lock")))
    if (("expected_parent" in data and data["expected_parent"] != parent(project, active))
            or ("expected_parent" not in data and not compatible)
            or (action == "lock" and active)
            or (action == "replace" and not active)
            or (action == "unlock" and (not active or active["run_id"] != data[key]))):
        raise ValueError(_CHANGED)
    # Compatibility for the original Lock / Unlock actions with no free-text input.
    reason = data.get("reason", {"lock": "Lock audited declarations", "unlock": "Unlock declarations"}.get(action))
    if not isinstance(reason, str) or not reason.strip() or not reason.isprintable() or len(reason) > 512:
        raise ValueError("Enter a baseline review reason (1–512 characters)")
    activation_id = secrets.token_hex(16)
    previous = active and active["revision_id"]
    if active and previous is None:
        # Preserve an exact unversioned lock before replacing it. No inferred original approval.
        legacy = {k: active[k] for k in _CONTENT | {"protection"}}
        previous = _publish(registry, _archive(project, legacy))
    record = None
    if action == "restore":
        saved = revision(registry, project, data[key])
        if not proof_guard.matches(proof_guard.watch(proof_guard.settings(project)), saved["snapshot"]["statements"]):
            raise ValueError("Protected names do not match this revision")
        record = saved | dict(parent_id=previous, activation_id=activation_id, restored_from=data[key])
    elif action != "unlock":
        run = journal.detail(data[key])
        pinned = proof_guard.pin(project, run)
        if pinned["run_id"] != data[key]:
            raise ValueError("Audit identity mismatch")
        record = _archive(project, pinned | {"protection": "explicit"}, previous,
                          activation_id, journal.evidence(data[key]))
    revision_id = _publish(registry, record) if record else None
    if record:
        project["proof_baseline"] = _inline(record["snapshot"], revision_id)
    else:
        del project["proof_baseline"]
    event = dict(activation_id=activation_id, binding=_binding(project), action=action,
                 parent_id=previous, revision_id=revision_id, actor="dashboard-admin",
                 reason=reason.strip(), timestamp=int(time.time()),
                 changes=_diff(active, project.get("proof_baseline")))
    project.setdefault("_baseline_history", []).append(event)
    return read(project, registry)


def history(registry, project, revision_id=None):
    active = read(project, registry)
    result = dict(id=project["id"], expected_parent=parent(project, active), active=active,
                  history=[item for item in project.get("_baseline_history", [])
                           if item["binding"] == _binding(project)])
    if revision_id is not None:
        result["revision"] = revision(registry, project, revision_id)
    return result
