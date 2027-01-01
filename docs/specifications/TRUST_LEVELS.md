# Evidence levels and outcomes

[简体中文](../zh-CN/specifications/TRUST_LEVELS.md) · [Planning index](../README.md)

[Decisions Q10–Q12](../product/REQUIREMENTS.md#q10) · [Independence Q41](../product/REQUIREMENTS.md#q41) · [Release tests](../releases/1.2.0/ACCEPTANCE.md)

The result answers three questions separately. Which revision and targets were checked? What happened? How far does the evidence go? Always show the outcome before the level when a required check failed or remains incomplete.

## Cumulative criteria

Each row requires every earlier row for the same scope. Compute the highest uninterrupted prefix. An absent, failed or inapplicable check cannot satisfy a required step.

| Level | Additional evidence required | Typical limit |
| --- | --- | --- |
| L0 | No confirmed build of this exact scope. | Pending, no revision match or no evidence. |
| L1 | Successful build of the selected revision and targets. | A quick run stops here. |
| L2 | Complete declaration and dependency audit for the claimed scope, no holes, all applicable axiom and coverage rules satisfied. | A report-only policy with no actual allowlist check lacks evidence. |
| L3 | Successful kernel replay with the requested modules accounted for and a confirmed termination result. | Partial counters or a timeout cannot establish this level. |
| L4 | Independently approved original, matched target types, definition closure and environment. A permitted bridge derives the original in its trusted context. | Unlocked, unresolved or changed originals cannot earn L4 for the candidate alone. |
| L5 | A second clean, independent execution establishes L4 for identical inputs, with complete evidence cross-checked and provenance recorded. | Reusing a checkpoint or selecting paper mode is insufficient. |

For L5 show **same host, isolated environment**, **different host** or **independent third party**. Verify distinct run IDs, isolated work directories, an independently established original, fixed toolchain and dependency inputs, verifier identity, coverage and comparable output. Allow audited immutable distribution inputs. Never count a reused project build, audit result or replay as a fresh run. A different machine alone says nothing about its operator. Without a verifiable second run cap the result at L4.

## Outcome vocabulary

These proposed machine values supplement the existing job state. Keep individual check results and all reasons. A concrete mismatch remains visible even when a subsequent stage times out.

| Proposed value | Display rule |
| --- | --- |
| `passed` | All checks requested for the displayed scope passed. Include “build only” where applicable. |
| `proof_rejected` | Lean or the kernel explicitly rejects the submitted proof. Cite diagnostic evidence. |
| `statement_changed` | A checked statement or protected definition conflicts with the baseline. |
| `policy_violation` | A forbidden axiom, confirmed omitted requirement or other enforced rule failed. |
| `proof_incomplete` | A witnessed hole or unsolved goal remains. |
| `verification_incomplete` | Missing evidence, resource failure, interrupted scan or checker failure prevents a conclusion. |
| `review_required` | A difference awaits human disposition under the selected policy. |
| `not_run` | No attempt was made for this check. Include the reason. |

## Scope and examples

- Award a theorem a separate level only when its full dependency chain is evidenced. A project roll-up must include every required goal and coverage check. A missing target cannot disappear from the denominator. Never combine different commits or baselines into one successful run.
- A checked theorem proving only bounded cases may reach L3 for that statement. Against an unbounded original, show **statement changed**. It can reach L4 for a separately approved bounded subproblem only.
- A successful audit followed by a replay timeout can retain L2. An audit interrupted after building can retain L1. Do not infer rejection, mathematical impossibility or peer review from these states.
- Expose the axiom profile, additional assumptions, reuse and translation review alongside every level. A custom-profile success cannot silently inherit the standard profile. A natural-language problem remains subject to a separate semantic judgment.
