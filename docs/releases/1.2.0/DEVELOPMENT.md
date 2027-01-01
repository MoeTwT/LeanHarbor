# 1.2.0 development checklist

[简体中文](../../zh-CN/releases/1.2.0/DEVELOPMENT.md) · [Planning index](../../README.md)

[Scope](SCOPE.md) · [Acceptance](ACCEPTANCE.md) · [Architecture](../../architecture/OVERVIEW.md) · [Requirements](../../product/REQUIREMENTS.md)

**6 milestones, 21 work items, all pending implementation or verification.** Owners are proposed roles. Before checking a box, attach the revision, reviewer, test evidence and known limits. Each milestone requires review and an integration check.

Start with **M1.1**. Storage, security, Lean inspection and dependency tooling can then proceed independently. Hand off against the listed prerequisites without waiting for unrelated work. A task checkbox tracks delivery. Case identifiers refer to separate tests.

## M1 · Records and policy snapshots

Implementation in progress · [M1 records and verification](M1.md). The boxes remain open until review and acceptance.

- [ ] **M1.1**<a id="m1-1"></a> · Backend · Requires none
  - Define job, scope, outcome and target evidence records. Keep old run state semantics.
  - Schema examples cover PASS, unknown, partial results and an unbounded original.
  - [Q1](../../product/REQUIREMENTS.md#q1) [Q6](../../product/REQUIREMENTS.md#q6) [Q10](../../product/REQUIREMENTS.md#q10) [Q11](../../product/REQUIREMENTS.md#q11) [Q12](../../product/REQUIREMENTS.md#q12) [Q24](../../product/REQUIREMENTS.md#q24) [Q94](../../product/REQUIREMENTS.md#q94) [Q98](../../product/REQUIREMENTS.md#q98) [Q129](../../product/REQUIREMENTS.md#q129) [Q130](../../product/REQUIREMENTS.md#q130) · [G1](ACCEPTANCE.md#g1)

- [ ] **M1.2**<a id="m1-2"></a> · Storage · Requires M1.1
  - Add immutable snapshots, active pointer, revision log and legacy lock reader.
  - Concurrent activation and interrupted writes cannot leave a gap or overwrite a parent.
  - [Q7](../../product/REQUIREMENTS.md#q7) [Q112](../../product/REQUIREMENTS.md#q112) [Q114](../../product/REQUIREMENTS.md#q114) · [G2](ACCEPTANCE.md#g2)

- [ ] **M1.3**<a id="m1-3"></a> · Scheduler · Requires M1.2
  - Bind policy, baseline, targets and tool requirements to each new ticket before acknowledgement.
  - Change settings while queued. New and old jobs retain distinct snapshots and retry lineage.
  - [Q113](../../product/REQUIREMENTS.md#q113) [Q130](../../product/REQUIREMENTS.md#q130) · [G2](ACCEPTANCE.md#g2)

- [ ] **M1.4**<a id="m1-4"></a> · Security · Requires M1.1
  - Classify inputs, separate administrative approval and enforce static-only intake for unknowns.
  - Process launch counter stays zero and a machine caller cannot change a baseline.
  - [Q5](../../product/REQUIREMENTS.md#q5) [Q15](../../product/REQUIREMENTS.md#q15) [Q16](../../product/REQUIREMENTS.md#q16) [Q40](../../product/REQUIREMENTS.md#q40) [Q135](../../product/REQUIREMENTS.md#q135) · [G3](ACCEPTANCE.md#g3)

**Exit criterion** A restart preserves the approved original, the queued policy and an unambiguous audit trail.

## M2 · Import and recursive protection

- [ ] **M2.1**<a id="m2-1"></a> · Importer · Requires M1.2, M1.4
  - Implement the five intake routes and store provenance, wording, translation and review separately.
  - Use a template with an open proof without importing its proof body into the candidate.
  - [Q7](../../product/REQUIREMENTS.md#q7) [Q105](../../product/REQUIREMENTS.md#q105) [Q118](../../product/REQUIREMENTS.md#q118) [Q119](../../product/REQUIREMENTS.md#q119) · [G3](ACCEPTANCE.md#g3)

- [ ] **M2.2**<a id="m2-2"></a> · Lean inspector · Requires M1.1
  - Collect type, defining-value and proof edges separately. Resolve cross-batch nodes and cycles.
  - Trace nested definitions and instances, tolerate proof-only edits and expose incomplete traversal.
  - [Q8](../../product/REQUIREMENTS.md#q8) [Q106](../../product/REQUIREMENTS.md#q106) [Q107](../../product/REQUIREMENTS.md#q107) · [T04](ACCEPTANCE.md#t04) [T08](ACCEPTANCE.md#t08) [T09](ACCEPTANCE.md#t09) [T14](ACCEPTANCE.md#t14)

- [ ] **M2.3**<a id="m2-3"></a> · Dependency tooling · Requires M1.1
  - Resolve local package roots, external pins, observed toolchain and inspector identity.
  - A changed dependency cannot inherit approval. Unknown provenance is explicit.
  - [Q108](../../product/REQUIREMENTS.md#q108) · [T10](ACCEPTANCE.md#t10)

- [ ] **M2.4**<a id="m2-4"></a> · Proof guard · Requires M2.1, M2.2, M2.3
  - Build versioned structural comparison, unresolved previews, strict mode, bridge verification and review disposition.
  - A one-directional weakening fails. A proved bridge deriving the exact original passes its own audit.
  - [Q8](../../product/REQUIREMENTS.md#q8) [Q9](../../product/REQUIREMENTS.md#q9) [Q106](../../product/REQUIREMENTS.md#q106) [Q109](../../product/REQUIREMENTS.md#q109) [Q121](../../product/REQUIREMENTS.md#q121) · [T01](ACCEPTANCE.md#t01) [T02](ACCEPTANCE.md#t02) [T03](ACCEPTANCE.md#t03) [T04](ACCEPTANCE.md#t04) [G4](ACCEPTANCE.md#g4)

**Exit criterion** Show one complete comparison across files, one unsupported dependency and one failed bridge.

## M3 · Policy and trustworthy outcomes

- [ ] **M3.1**<a id="m3-1"></a> · Policy · Requires M2.2, M2.3
  - Implement three axiom profiles, hole checks and required-set reconciliation per goal.
  - Distinguish a confirmed omission, unrelated hole and interrupted audit.
  - [Q11](../../product/REQUIREMENTS.md#q11) [Q107](../../product/REQUIREMENTS.md#q107) [Q110](../../product/REQUIREMENTS.md#q110) [Q111](../../product/REQUIREMENTS.md#q111) · [T05](ACCEPTANCE.md#t05) [T06](ACCEPTANCE.md#t06) [T07](ACCEPTANCE.md#t07) [G1](ACCEPTANCE.md#g1)

- [ ] **M3.2**<a id="m3-2"></a> · Verdict engine · Requires M1.3, M2.4, M3.1
  - Compute reasons, levels L0–L4 and safe aggregates from frozen evidence.
  - Table tests cover each mode, a changed target, a bounded subcase, stale SHA and timeout.
  - [Q10](../../product/REQUIREMENTS.md#q10) [Q11](../../product/REQUIREMENTS.md#q11) [Q12](../../product/REQUIREMENTS.md#q12) [Q24](../../product/REQUIREMENTS.md#q24) [Q98](../../product/REQUIREMENTS.md#q98) [Q111](../../product/REQUIREMENTS.md#q111) [Q123](../../product/REQUIREMENTS.md#q123) · [T01](ACCEPTANCE.md#t01) [T02](ACCEPTANCE.md#t02) [T11](ACCEPTANCE.md#t11) [T13](ACCEPTANCE.md#t13) [G1](ACCEPTANCE.md#g1)

- [ ] **M3.3**<a id="m3-3"></a> · Reproduction · Requires M3.2
  - Check second-run identity, isolation, scope, evidence and relationship for L5.
  - Fresh, cross-host and third-party examples are labeled. Reused and legacy evidence cannot promote a result.
  - [Q41](../../product/REQUIREMENTS.md#q41) [Q114](../../product/REQUIREMENTS.md#q114) [Q124](../../product/REQUIREMENTS.md#q124) · [G5](ACCEPTANCE.md#g5) [T14](ACCEPTANCE.md#t14)

**Exit criterion** One evaluator reproduces the level table, including negative cases for each level.

## M4 · Project workflow

- [ ] **M4.1**<a id="m4-1"></a> · Web · Requires M2.1, M2.4
  - Add Original statement, import wizard, searchable goals, dependency preview and confirmation.
  - Browser test saves and resumes a draft, then switches the approved snapshot once.
  - [Q117](../../product/REQUIREMENTS.md#q117) [Q118](../../product/REQUIREMENTS.md#q118) [Q119](../../product/REQUIREMENTS.md#q119) [Q120](../../product/REQUIREMENTS.md#q120) [Q121](../../product/REQUIREMENTS.md#q121) · [G2](ACCEPTANCE.md#g2) [G6](ACCEPTANCE.md#g6)

- [ ] **M4.2**<a id="m4-2"></a> · Web · Requires M3.3
  - Show current revision, per-goal checks, missing evidence and action prompts before logs.
  - A quick build and a previous failure cannot imply a verdict for a different head.
  - [Q2](../../product/REQUIREMENTS.md#q2) [Q64](../../product/REQUIREMENTS.md#q64) [Q122](../../product/REQUIREMENTS.md#q122) [Q123](../../product/REQUIREMENTS.md#q123) [Q124](../../product/REQUIREMENTS.md#q124) [Q127](../../product/REQUIREMENTS.md#q127) [Q128](../../product/REQUIREMENTS.md#q128) · [T11](ACCEPTANCE.md#t11) [T13](ACCEPTANCE.md#t13) [G6](ACCEPTANCE.md#g6)

- [ ] **M4.3**<a id="m4-3"></a> · Web and client · Requires M2.4, M3.2
  - Render source, formulas, plain differences and dependency paths. Preview a safe repair brief.
  - An added condition is visible in all applicable views. Copying sends no request to a model.
  - [Q125](../../product/REQUIREMENTS.md#q125) [Q126](../../product/REQUIREMENTS.md#q126) [Q127](../../product/REQUIREMENTS.md#q127) · [T02](ACCEPTANCE.md#t02) [T03](ACCEPTANCE.md#t03) [G6](ACCEPTANCE.md#g6)

**Exit criterion** A reviewer can navigate from the original to a failed run and a safe correction brief without reading raw logs.

## M5 · Evidence and interfaces

- [ ] **M5.1**<a id="m5-1"></a> · Evidence · Requires M3.3
  - Generate deterministic full and redacted views, including baseline snapshot and replay scope.
  - An offline reviewer reconstructs the result and sees missing inputs. Redacted output excludes private fields.
  - [Q10](../../product/REQUIREMENTS.md#q10) [Q97](../../product/REQUIREMENTS.md#q97) [Q114](../../product/REQUIREMENTS.md#q114) [Q115](../../product/REQUIREMENTS.md#q115) · [T12](ACCEPTANCE.md#t12) [T14](ACCEPTANCE.md#t14) [G7](ACCEPTANCE.md#g7)

- [ ] **M5.2**<a id="m5-2"></a> · Integration · Requires M3.2, M5.1
  - Expose capabilities and optional evidence fields to HTTP v1, OpenAPI, CLI and MCP.
  - The same run has consistent reasons on all surfaces. Legacy clients keep working.
  - [Q12](../../product/REQUIREMENTS.md#q12) [Q15](../../product/REQUIREMENTS.md#q15) [Q97](../../product/REQUIREMENTS.md#q97) [Q115](../../product/REQUIREMENTS.md#q115) [Q126](../../product/REQUIREMENTS.md#q126) · [G7](ACCEPTANCE.md#g7) [G8](ACCEPTANCE.md#g8)

- [ ] **M5.3**<a id="m5-3"></a> · Security review · Requires M1.4, M5.1
  - Test authority checks, disclosure preview, signed-claim handling and revocation boundaries.
  - No incoming success report, digest or token bypasses local checks or exposes secrets.
  - [Q15](../../product/REQUIREMENTS.md#q15) [Q16](../../product/REQUIREMENTS.md#q16) [Q40](../../product/REQUIREMENTS.md#q40) [Q115](../../product/REQUIREMENTS.md#q115) [Q135](../../product/REQUIREMENTS.md#q135) · [G3](ACCEPTANCE.md#g3) [T12](ACCEPTANCE.md#t12)

**Exit criterion** Reconstruct a decision offline and compare the same run in every client, including a legacy client.

## M6 · Acceptance and release readiness

- [ ] **M6.1**<a id="m6-1"></a> · Quality · Requires M4.1, M4.2, M4.3, M5.2, M5.3
  - Run the fourteen cases through real Lean where applicable and exercise a real browser journey.
  - Attach expected and observed outcomes and answer all seven usability questions.
  - [Q116](../../product/REQUIREMENTS.md#q116) [Q128](../../product/REQUIREMENTS.md#q128) [Q136](../../product/REQUIREMENTS.md#q136) · [T01–T14](ACCEPTANCE.md#t01) [G6](ACCEPTANCE.md#g6)

- [ ] **M6.2**<a id="m6-2"></a> · Operations · Requires M1.3, M5.2
  - Add the 1.1.4 compatibility fixture and rehearse all-volume upgrade and recovery in isolation.
  - Retain legacy checks. Reconcile IDs, permissions, revoked links and no duplicate jobs after restore.
  - [Q97](../../product/REQUIREMENTS.md#q97) [Q114](../../product/REQUIREMENTS.md#q114) [Q134](../../product/REQUIREMENTS.md#q134) · [G8](ACCEPTANCE.md#g8)

- [ ] **M6.3**<a id="m6-3"></a> · Performance · Requires M3.3, M5.1
  - Pin the three benchmark projects and capture matched resource, coverage and timing records.
  - Document raw results, overhead, any retest and every unresolved regression.
  - [Q130](../../product/REQUIREMENTS.md#q130) [Q131](../../product/REQUIREMENTS.md#q131) [Q132](../../product/REQUIREMENTS.md#q132) [Q133](../../product/REQUIREMENTS.md#q133) · [G9](ACCEPTANCE.md#g9)

- [ ] **M6.4**<a id="m6-4"></a> · Release review · Requires M6.1, M6.2, M6.3
  - Reconcile bilingual docs, version strings, CI records, migration guide and deployment boundaries.
  - Produce the release decision record. No publishing or deployment is implied by merging documentation.
  - [Q6](../../product/REQUIREMENTS.md#q6) [Q101](../../product/REQUIREMENTS.md#q101) [Q102](../../product/REQUIREMENTS.md#q102) [Q104](../../product/REQUIREMENTS.md#q104) [Q129](../../product/REQUIREMENTS.md#q129) [Q136](../../product/REQUIREMENTS.md#q136) [Q137](../../product/REQUIREMENTS.md#q137) [Q138](../../product/REQUIREMENTS.md#q138) · [G10](ACCEPTANCE.md#g10)

**Exit criterion** Collect the full evidence matrix, resolve regressions and document a go or hold recommendation.
