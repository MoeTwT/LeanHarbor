# LeanHarbor product and engineering plans

[简体中文](zh-CN/README.md) · [Current release](../README.md) · [Operations](OPERATIONS.md) · [API v1](API.md) · [Security](../SECURITY.md)

**Planning baseline · 1 January 2027**

The 138 product decisions are accepted. The next release is **1.2.0**. Implementation, performance and release checks remain open. The reference implementation is [1.1.4 at 1544fac](https://github.com/MoeTwT/LeanHarbor/tree/1544facb9d7fb8b153302abd34d8228fcda212ce).

**Start with the question you need to answer.**

| Question | Read |
| --- | --- |
| What must ship next? | [Scope and exclusions](releases/1.2.0/SCOPE.md) |
| What can I build now? | [Development checklist, owners by role and dependencies](releases/1.2.0/DEVELOPMENT.md) |
| What evidence closes the release? | [Acceptance and recovery exercises](releases/1.2.0/ACCEPTANCE.md) |
| Why did we choose this? | [Requirements Q1–Q138](product/REQUIREMENTS.md) · [Roadmap](product/ROADMAP.md) · [Terminology](product/TERMINOLOGY.md) |
| What does a passing result mean? | [Trust levels](specifications/TRUST_LEVELS.md) · [Verification lifecycle](architecture/VERIFICATION.md) |
| How do we keep the original statement fixed? | [Proof guard](architecture/PROOF_GUARD.md) · [Security model](architecture/SECURITY_MODEL.md) |
| How do services and data fit together? | [Architecture](architecture/OVERVIEW.md) |
| What can an independent reviewer reproduce? | [Evidence and proof bundle](specifications/PROOF_BUNDLE.md) · [Interoperability](specifications/INTEROPERABILITY.md) |

## A reviewer's first check

A job can build every requested file and still leave the original question open. Start with the exact commit, the selected theorem and the approved original. Inspect dependencies and exclusions before reading the level. For example, a successful proof for a bounded range cannot close an unbounded target. See [T02](releases/1.2.0/ACCEPTANCE.md#t02).

## Maintaining these plans

Preserve Q numbers. Record a superseding decision rather than renumbering old ones. Change the requirement, design, task and acceptance case together in both languages. Keep implementation proposals distinguishable from agreed outcomes. Mark a task complete only with a reviewable revision and test evidence. Shipped behavior belongs in the release documentation.
