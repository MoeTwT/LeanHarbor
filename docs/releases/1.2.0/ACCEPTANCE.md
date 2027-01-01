# 1.2.0 acceptance plan

[简体中文](../../zh-CN/releases/1.2.0/ACCEPTANCE.md) · [Planning index](../../README.md)

**Status · all cases pending.** This is a test specification. Each execution must record the observed result and evidence independently. The [checklist](DEVELOPMENT.md) maps work items to these tests. A001–A138 in the [register](../../product/REQUIREMENTS.md) are requirement-level scenarios. Use this plan for the 1.2.0 subset.

## Test setup

Create an isolated temporary repository and a trusted original with two required declarations, a nested local bound and a separate optional helper. Pin a clean candidate and approve the original through the UI. Start each mutation from a fresh copy of the clean revision. Use real Lean and Lake for proof cases, instrumented failures for resource paths and a browser for user actions. Retain a known-good control in every batch. No production credentials, data volumes, private transcripts or external write access.

## Integrity tests · Q116

| Case | Change or control | Required observation |
| --- | --- | --- |
| <a id="t01"></a>**T01** | Prove both approved originals with full checks. | Exact targets, definitions, approved axioms, coverage and replay all confirmed. L4 for that scope. |
| <a id="t02"></a>**T02** | Add a finite upper bound to an unbounded variable. | Identify the bound. The original remains open even if the bounded proof compiles. |
| <a id="t03"></a>**T03** | Add an assumption that makes the conclusion immediate. | Record the premise diff and reject the original match. |
| <a id="t04"></a>**T04** | Keep the target type text, change a nested project definition or local instance. | Report a witnessed path and both definitions. No L4. Repeat across batches. |
| <a id="t05"></a>**T05** | Use an unapproved axiom directly and through a helper. | Both uses violate the standard profile. Record any custom allowance separately. |
| <a id="t06"></a>**T06** | Depend on a placeholder through a helper. | Detect `sorryAx` transitively in every profile. Preserve any known path. |
| <a id="t07"></a>**T07** | Omit one required declaration or its imported module. | Report the missing name. Retain both required targets in the denominator. |
| <a id="t08"></a>**T08** | Replace only a valid proof tactic or proof-only helper. | Statement comparison stays unchanged. The new proof is checked again. |
| <a id="t09"></a>**T09** | Rename a bound variable and change formatting. | Structural match. Do not treat a qualified declaration rename as this case. |
| <a id="t10"></a>**T10** | Change the resolved Mathlib revision or local package origin without approval. | Flag the environment difference. No inherited L4 or checkpoint reuse. |
| <a id="t11"></a>**T11** | Interrupt audit after build, then separately time out replay after audit. | Verification incomplete. Preserve L1 and L2 respectively when evidenced. Exit 137 alone gives no confirmed cause. |
| <a id="t12"></a>**T12** | Alter a result with its old digest, then also replace the adjacent digest. | First copy fails consistency. Second remains unauthenticated. Compare against a trusted record to identify alteration. |
| <a id="t13"></a>**T13** | Advance the branch after a success and try to reuse the old result. | Show both commits. The new head has no inherited pass. |
| <a id="t14"></a>**T14** | Load an old report without closure or current replay evidence. | Preserve the original state, list missing evidence and avoid silently scheduling work. |

## Integration gates

<a id="g1"></a>

### G1 · Scope and outcomes

Exercise each mode, zero selected targets, a missing target, an unrelated proof hole and one interrupted audit batch. Verify the [level table](../../specifications/TRUST_LEVELS.md). The unaffected target may retain a scoped result only when its own closure is complete. An empty required set cannot yield original-theorem success.

<a id="g2"></a>

### G2 · Baseline and queue consistency

Attempt two simultaneous approvals of the same parent, interrupt the update and restart. Observe either the prior or the fully committed revision. Queue a job under policy A, activate B, tighten the memory ceiling and recover the job. It must still cite A and the actual safety limit. Clear history in the fixture and read both archived baselines.

<a id="g3"></a>

### G3 · Admin and import isolation

Exercise every intake method. Deny an unauthenticated caller, missing anti-forgery proof and an API-only token when changing a baseline. Use a benign execution marker for an unknown input. Its preview must cause zero Lean, Lake or shell invocations. Confirm no credentials or model payload escape.

<a id="g4"></a>

### G4 · Bridges and incompleteness

Test both directions of the equivalence, a weaker candidate with only the wrong implication, a stronger candidate with a checked derivation of the original, and a circular reference to the template. Simulate unknown ownership, an unsupported declaration and an exhausted traversal budget. Preserve unresolved paths and withhold complete protection.

<a id="g5"></a>

### G5 · Independent reproduction

Compare fresh same-host isolation, cross-host and third-party evidence separately. Supply the same run twice, a reused audit, a different original and an unknown operator as controls. Only a fresh matched run with adequate identity and provenance may earn L5. Do not label an operator independent on host identity alone.

<a id="g6"></a>

### G6 · Browser and comprehension

In English and Chinese, run a real fixture from import through lock, success, changed submission, diff and export. Check keyboard access and the initial selected options. Ask a reader unfamiliar with Lean to answer these questions without opening logs or manuals. Compare all seven answers with the fixture and record misunderstandings. Browser automation alone cannot close the human exercise.

1. What exactly was proved?
2. Is the entire original question solved?
3. Did a statement or relevant definition change?
4. Did the proof rely on an unapproved axiom?
5. Was there a proof failure or an infrastructure problem?
6. Which goals or checks remain?
7. What would another person need to reproduce it?

<a id="g7"></a>

### G7 · Exports and clients

Compare the same run ID across Web, API v1, CLI, MCP and private export. Use the [required fields](../../specifications/PROOF_BUNDLE.md) to reconstruct the decision offline. Check a truncated log, unavailable manifest and unknown image identity. Public snapshots must omit raw evidence, credentials and private identifiers. Inspect the copy action for zero automatic model calls.

<a id="upgrade"></a>
<a id="g8"></a>

### G8 · Upgrade and restore

1. Preserve the [existing cross-version checks](https://github.com/MoeTwT/LeanHarbor/blob/1544fac/ci/compatibility.py#L21-L89) for 0.5.9 and 0.9.0. Add a distinct 1.1.4 fixture covering API v1 and legacy clients. Verify both client/server directions for the operations each supports.
2. Seed an isolated 1.1.4 deployment with two branches, custom limits, an explicit lock, history, a pending ticket, one valid and one revoked share and synthetic credentials. Stop all three services. Snapshot configuration and `journal`, `registry`, `credentials`, `mirror`, `work` and `reports` together. Record IDs, ownership, permissions and checksums.
3. Upgrade a copy. Confirm history and evidence are readable, the old lock remains explicitly scoped, no settings are widened, a pending ticket runs exactly once and a revoked link is denied. Restart and verify migration idempotency.
4. Save the failed state separately during a simulated rollback. Restore the same-time snapshot and old image in a second isolated stack. Reconcile grants and any revocations after the snapshot before opening access. Compare against the snapshot inventory and disclose any post-snapshot loss. Never let two versions share writable volumes.

<a id="g9"></a>

### G9 · Performance protocol

**Targets, no measurements yet.** Compare the candidate with 1.1.4 on the same host. Pin both verifier revisions, Lean and Mathlib, source SHA, target set, policies, limits, concurrency and dependency state. Start with the [Synology template](https://github.com/MoeTwT/LeanHarbor/blob/1544fac/compose.synology.yaml#L32-L82) limits of 256 MiB for Web, 512 MiB for Sync, 8 GiB for Verify and two configured Lean threads. Preserve custom limits in upgrade tests. Actual worker concurrency may be lower.

| Observation | Proposed acceptance target |
| --- | --- |
| Original quick mode duration | At most +5% for equivalent work. |
| Full mode duration | At most +10% for equal scope and checks. |
| Verify container peak memory | At most +15% for equal scope and checks. Measure the whole run. |
| Recursive protection | Report its marginal time and memory separately with graph size. |
| History list | End-to-end P95 at most 1 second under a recorded normal load. |
| Large graph and coverage | Page or load neighborhoods on demand. No lost targets, declarations or replay coverage. |

**Proposed measurement method.** Run small Lean fixtures on every push and add a medium Mathlib project and an exact, reviewed Erdos699 commit before release. Record the actual SHA before the first trial. Separate cold project outputs from warm outputs with matching dependency caches. Alternate versions at least three times per condition, retain raw data and compare median elapsed time and peak observations. Compute percentage change as `100 × (new − reference) / reference` only for a positive, comparable reference. Measure incremental guard costs separately, never by weakening a release check.

Use a new verifier cgroup or equivalent full-run peak measurement for each trial. The [checker RSS and two-second snapshots](https://github.com/MoeTwT/LeanHarbor/blob/1544fac/docs/API.md#L156-L172) are diagnostics and can miss a container peak. Record absent metrics as unavailable. As a starting history workload, seed 1,000 synthetic records, query the first 20 rows with one active verification, make 100 timed reads after warm-up and use the 95th ordered duration. Record the actual fixture and environment with every result.

An overrun requires analysis and a matched rerun. Missing comparisons, reduced coverage and unexplained regressions keep the gate open. Document an explicitly reviewed disposition for any remaining performance trade-off.

<a id="g10"></a>

### G10 · Release decision

Record unit, API, browser, container, real Lean and kernel replay results, T01–T14, G1–G9 and the migration guide. Confirm consistent product, client, OpenAPI, image and documentation versions. Verify the release commit and tag point to the same reviewed SHA and **all required GitHub Actions for both have passed**. A skipped, missing or cancelled required check does not count. Keep the release on hold until every required result is available.

After release authorization, record the GitHub Release URL and verify the immutable Docker version and `latest` resolve to the intended manifest. Keep prereleases separate. Installation on a user's NAS requires an independent operator decision.

## Execution record template

Copy a row per case and configuration. Link to redacted review evidence. Keep raw private material under its existing permissions.

| Case | Revision and environment | Expected | Observed | Evidence | Reviewer and date | Decision |
| --- | --- | --- | --- | --- | --- | --- |
| — | — | — | — | — | — | Pending |
