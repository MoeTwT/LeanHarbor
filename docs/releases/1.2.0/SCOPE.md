# LeanHarbor 1.2.0 · release scope

[简体中文](../../zh-CN/releases/1.2.0/SCOPE.md) · [Planning index](../../README.md)

**Scope approved · implementation and acceptance pending.** Reference release 1.1.4, commit `1544facb9d7fb8b153302abd34d8228fcda212ce`. The release must let a researcher lock an original before solving it and let a reviewer tell exactly which claims survived verification.

[Development checklist](DEVELOPMENT.md) · [Acceptance](ACCEPTANCE.md) · [Register](../../product/REQUIREMENTS.md) · [Design](../../architecture/OVERVIEW.md)

## Required journey

| Step | Deliverable | Evidence of completion |
| --- | --- | --- |
| 1. Select an original | Dedicated entry in project detail. Import a pinned GitHub source, file, declaration, trusted run or project. | The original remains available after a candidate branch changes. Unknown input is inspected statically. |
| 2. Confirm what matters | Search and select goals. Compare wording, formula and Lean type. Show the dependency preview and axiom profile. | An administrator approves an immutable revision or retains an incomplete draft. |
| 3. Check a submission | Freeze the work. Build, audit, compare and replay according to the requested mode. | A proof-only edit can succeed. A change deep in the statement graph is located and blocks the original claim. |
| 4. Read a verdict | Show exact commit, per-target status, level, evidence gaps, diagnostics, differences and follow-up choices. | A reader can tell a failed check from a refuted claim without opening a log. |
| 5. Hand off | Provide an authorized repair brief, versioned review evidence and a redacted summary. | A reviewer can reconstruct the decision without the original server and identify any separate source access required. |

## Boundaries that affect estimates

- The existing dashboard receives the guard workflow, plain explanations, mathematical and Lean differences, and per-target status. Full navigation redesign, Vue conversion, interactive editor and PWA remain on the [roadmap](../../product/ROADMAP.md). Deterministic explanations and a source fallback work without AI.
- Apply L0–L5 only when supported. A second isolated execution can be recorded and checked without a worker fleet. If independence cannot be established, display the missing evidence. The installed single verifier cannot certify stranger-supplied code.
- Maintain the CPU-only and offline-capable core, v1 interoperability, safe machine permissions and single-host deployment. Full role administration, autonomous AI, provider writeback, hosted collaboration and cross-host scheduling ship later.
- Export decision evidence now. Portable source bundles, signing infrastructure, TheoremOS readers, literature management and publication tools remain separate deliverables. Upgrade and rollback rehearsal is mandatory now. A graphical backup manager comes later.

## When the plan changes

Preserve Q identifiers and record the affected decision, milestone, test, resource impact and migration risk. Correctness and safety take precedence over data integrity, reproducibility, compatibility, performance, usability and feature count, in that order. Never trade a required check for a faster benchmark. If an item is blocked, state the missing evidence and leave its gate open.
