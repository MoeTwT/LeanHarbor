# Architecture and change boundaries

[简体中文](../zh-CN/architecture/OVERVIEW.md) · [Planning index](../README.md)

**Decision.** Keep Python and the existing three-service installation for 1.2.0. Split responsibilities behind testable interfaces. The records and operations below are proposed implementation contracts. The [current API](../API.md) remains authoritative for 1.1.4.

```text
Browser ────── Web ───────── baseline revisions + active pointer
CLI / MCP ──── HTTP v1 ───── request ── frozen job ── run ── evidence
                                   ↑                  ↑
Git origin ── Sync ── mirror ── scheduler ───────── Verify
                                                     │
                               source → Lake → audit → replay
```

The arrows describe data flow. Only the administrator interface can activate a baseline. A queued request cannot supply its own approval. The worker reads the selected revision and returns evidence. The installation still trusts the code it executes, as described in the [security model](SECURITY_MODEL.md).

## Change map

| Responsibility | Existing entry points | Proposed 1.2.0 change |
| --- | --- | --- |
| Administration | `dashboard.py`, `proof_guard.py` | Import drafts, admin review, compare-and-swap activation and revision history. |
| Acquisition | `harbor.py`, `lake_sources.py`, `versions.py` | Resolve immutable source identities, local package ownership and actual dependency pins before comparing. |
| Execution | `journal.py`, `scheduling.py`, `checkpoints.py` | Freeze work at admission, separate retries from requests and validate reuse. |
| Proof inspection | `audit.py`, `theorem_lock.py`, `proof_policy.py` | Collect role-specific dependency edges, version fingerprints and preserve incomplete states. |
| Verdict and evidence | `evidence.py`, `reports.py`, `proof_diff.py`, `sharing.py` | One deterministic evaluator supplies per-target results, immutable evidence and a separately redacted projection. |
| Consumers | `web/`, `api_v1.py`, `leanharbor_client.py` | Present the same result in the existing dashboard, HTTP, CLI and MCP. |

## Persistent records

| Proposed record | Required identity and invariant |
| --- | --- |
| `OriginalRevision` | ID, parent ID, source identity and content digest, expected targets, semantic review, structural graph, environment and policy reference. Immutable once approved. |
| `Activation` | Project and branch, prior and next revision IDs, reviewer, reason, time. Exactly one active pointer per binding. |
| `JobSnapshot` | Unique job ID, full commit, target set, mode, baseline ID and digest, policy, tool requirements, exclusions and request provenance. Frozen before acknowledgement. |
| `Attempt` | Run ID, job ID, retry number, observed environment, actual limits, stage events, termination details and reuse source. Append a new attempt on retry. |
| `TargetEvidence` | Run and qualified target, scope digest, observed checks, reasons, level and evidence references. Record expected targets even if absent. |

**Consistency proposal.** Keep immutable baseline content on the registry volume. Write a complete snapshot to a temporary file, verify it, then atomically publish it. Serialize activation and job admission for the same project. Persist an activation record and active revision together, then copy the chosen snapshot identity and effective policy into the SQLite job transaction. A crash may leave an unreferenced snapshot. Recovery must never select it by modification time. Avoid a second writable authority for the active pointer.

**Upgrade.** Keep schema changes additive where possible. A legacy explicit lock remains an explicit lock until a reviewed recursive snapshot is activated. Handle old queued jobs without a snapshot as legacy work, disclose the unknowns and avoid inventing the original enqueue policy. See [migration tests](../releases/1.2.0/ACCEPTANCE.md#upgrade).

## Later boundaries

- A distributed scheduler needs an owner, lease expiry, heartbeat and generation per attempt. Accept one current generation only. The 1.1.4 restart routine assumes a single verifier. Never create distributed execution by replicating it against the same database.
- For teams, propose a single coordination service backed by PostgreSQL. Match authorization and isolation before cost, cache locality or GPU availability. Later research and AI services consume events and evidence through scoped APIs. Only the verifier produces mathematical verdicts.
