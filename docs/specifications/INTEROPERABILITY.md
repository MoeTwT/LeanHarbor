# File exchange and integration contracts

[简体中文](../zh-CN/specifications/INTEROPERABILITY.md) · [Planning index](../README.md)

[Q4](../product/REQUIREMENTS.md#q4) · [Q82–Q93](../product/REQUIREMENTS.md#q82) · [Portable format](PROOF_BUNDLE.md)

## TheoremOS exchange experiment · 1.4.0

Design against a pinned producer revision, `e3f683b`. Keep LeanHarbor independent. The following is a proposed compatibility test, with no claim of an implemented adapter, joint certification or hosted service agreement.

| Input | Mapping and decision |
| --- | --- |
| [Web kit](https://github.com/HuggingMath/theorem-os-harness/blob/e3f683b988f9765678ff10520e524460aa7507d7/apps/web/verificationKit.ts#L154-L183) | Treat `Original.lean` as a proposed reference, `Submission.lean` as the candidate, environment files as claims to resolve and `report.json` as upstream history. `Check.lean` prints axioms for selected names. Derive expected targets independently. |
| [Hub export](https://github.com/HuggingMath/theorem-os-harness/blob/e3f683b988f9765678ff10520e524460aa7507d7/docs/huggingmath.md#L48-L66) | Use a separate reader for `hm-problem-bundle/0`. Preserve `environment.complete=false` and `not_run` where supplied. A source receipt does not establish replayable dependencies or a local run. |
| Unknown or malformed | Retain an intake error with safe metadata. Never execute included instructions automatically. |

**Proposed joint demonstration.** Use an independently authored project following the [two-target fixture](https://github.com/HuggingMath/theorem-os-harness/blob/e3f683b988f9765678ff10520e524460aa7507d7/tests/webVerificationKit.test.ts#L25-L38). Agree on the original and two required names. Run the intact case, then remove one target, preserving the old upstream success record. Expect a missing-target finding with the name of the omitted declaration. Repeat with a changed local definition, hidden axiom, unavailable dependency and mismatched source digest. Record producer revision, adapter version and each side's observed result. Validate redistribution rights before publishing fixtures.

Keep observations from the sender and receiver under separate identities. Report format support, material completeness, execution eligibility and actual proof result independently. A future hosted integration requires separate agreement and cannot bypass the [execution policy](../architecture/SECURITY_MODEL.md).

## Provider and extension contracts

- **Git.** Resolve provider, repository, project root, immutable commit and event identity. Authenticate webhook deliveries and deduplicate. Keep read credentials separate from optional write credentials. Publish only a scoped status for the exact SHA. Never expose internal report links without consent.
- **Literature.** Record provider, identifier, edition, retrieval time and source URL. Track an updated arXiv version separately from the cited version. A DOI metadata match, subscription message or PR is a lead requiring review. Never overwrite an approved problem.
- **Agent events.** Scope every request by actor, project and effective policy. Return a ticket, preserve idempotency and filter outgoing context by permission. Recheck the shared budget when work resumes. An external client may require polling.
- **Plugins.** Declare interface version, data classes, capability grants, runtime boundary and resource ceiling. Reject undeclared access, isolate executable extensions and treat their verdicts as external observations pending a trusted check.
