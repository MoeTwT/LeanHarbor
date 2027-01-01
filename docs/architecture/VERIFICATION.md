# Verification lifecycle

[简体中文](../zh-CN/architecture/VERIFICATION.md) · [Planning index](../README.md)

[Guard algorithm](PROOF_GUARD.md) · [Evidence levels](../specifications/TRUST_LEVELS.md) · [Acceptance](../releases/1.2.0/ACCEPTANCE.md)

## Proposed transaction sequence

1. **Resolve.** Authenticate the caller. Check project, branch, repository and trust boundary. Resolve the requested revision to an exact commit and enumerate required targets independently of the candidate. Reject ambiguous identities.
2. **Admit.** Read one active original revision. Store a frozen job and its ticket together before returning. Include the mode, checks, coverage, exclusions and verifier requirements. Distinguish the requested toolchain from the version later observed.
3. **Claim.** Create a run ID per attempt. Recheck authorization and current safety constraints. A revoked permission blocks execution. Resource ceilings may tighten with an explanation. Never silently weaken the proof policy.
4. **Build.** Check out the frozen commit, resolve dependencies, verify the observed inputs and invoke Lake. A quick check stops here with the scope clearly marked. Distinguish a tool download failure from a Lean rejection.
5. **Audit.** Reconcile the planned source list and compiled modules with completed batches. Collect types, definition and proof references, axioms, holes and coverage. A missing batch prevents a complete audit. An audited omission of a required target is a policy failure.
6. **Compare and replay.** Compare the original and candidate using the frozen policy. Run the requested replay when permitted. A stop-on-failure policy records later checks as skipped. Continuing for diagnosis never clears an earlier failure.
7. **Finalize.** Calculate target outcomes from immutable observations. Derive a problem summary only for a verified composition into the original. Persist the terminal state and evidence references before emitting completion. Repeated retrieval is read-only.

| Mode | Base operation | Reporting rule |
| --- | --- | --- |
| `inherit` | Resolve branch settings once. | Record the actual effective checks. |
| `quick` | Build only. | Show skipped guard and replay, at most L1. |
| `daily` | Build and declaration audit under policy. | Without replay, at most L2. |
| `full` | Strict checks and replay of selected targets. | State coverage and exclusions explicitly. |
| `paper` | Full checks in a fresh workspace. | Report any reused inputs. No automatic L5. |

## Recovery and provenance

Record `not_run` separately from `unknown`. Preserve the first diagnostic, failed phase, exit status, tool output reference and whether the log was truncated. For cancellation or restart, close the current attempt and retain its evidence. Automatic requeue uses the same frozen inputs. A new policy creates new work linked to the old attempt. An ambiguous submission response must not trigger a second write through a fallback API.

A checkpoint must match source, dependency graph, toolchain, artifacts, target list, policy, baseline and inspector version. Any missing match requires fresh work. Track the originating run and reused stages. A two-second sample of a checker process cannot establish peak memory for the whole job. Distinguish process mapping failure, a container kill and a host-wide shortage using their own evidence.

## Interface contract

Extend v1 through capability discovery and optional fields on existing reads. Proposed result fields are `scope`, `baseline_revision`, `target_results`, `outcome`, `level`, `missing_evidence` and `reused_from`. Preserve original `state`, report schema identifiers and nullability. Paginate detailed declarations. Never infer success when a field is unavailable. The Web, CLI, MCP and exported views use the same evaluator output. Include run ID, commit and applicable baseline on every visible decision.
