# Protecting the original theorem

[简体中文](../zh-CN/architecture/PROOF_GUARD.md) · [Planning index](../README.md)

[Q105–Q116](../product/REQUIREMENTS.md#q105) · [Security assumptions](SECURITY_MODEL.md) · [Outcome rules](../specifications/TRUST_LEVELS.md)

**Required property.** A proof can change freely when it still establishes the approved statement under the approved assumptions. An unchanged theorem name and unchanged display text alone cannot establish that property. The following algorithm is a design proposal for 1.2.0.

## 1. Create the reference independently

Accept a pinned file, a local file, a pasted declaration with imports, an existing project or a trusted audit. Preserve the original bytes or an immutable reference with a digest, origin, revision, Lean environment, review decision and target names. Keep the natural-language question, translation, formula and reviewer comments separately. A changed upstream source creates a proposed revision.

A draft can contain an unproved theorem template. In an eligible environment extract its expected type and local meaning-bearing declarations. Keep the template's proof out of the candidate import graph. A placeholder inside a referenced definition or an untrusted premise remains a blocker. Reading text never authorizes elaboration.

Preview direct, transitive, external and unresolved dependencies before activation. Save incomplete work as a draft. Record the expected parent revision on approval, reject stale edits and switch to the new snapshot atomically. Returning to an older snapshot creates a new activation entry. A historical comparison never changes the active reference.

## 2. Discover meaning-bearing references

The [1.1.4 inspector](https://github.com/MoeTwT/LeanHarbor/blob/1544fac/audit.py#L132-L179) collects watched declarations and theorem edges. The new comparison needs separate graph traversals for each original and candidate. A proof-only edge may be absent from the statement graph while remaining essential to the axiom audit.

| Starting point | Follow | Keep |
| --- | --- | --- |
| Target type | Constants in all elaborated premises, parameters, conclusions and implicit arguments. | Qualified name, kind, universe parameters and type structure. |
| Local definition, abbreviation or instance | Type and defining value, including referenced local packages. | Structural keys, ownership and outgoing edges with source roles. |
| Inductive family, constructor, projection or generated declaration | Consult its owning declaration and relevant family structure. | Declaration metadata and member set sufficient for comparison, otherwise unresolved. |
| External package | Stop only at an approved, identifiable dependency boundary. | Package source, exact resolved revision or artifact identity and toolchain provenance. |
| Proof body | Inspect transitive proof references, axioms and holes separately. | Witnessed paths and complete dependency sets where available. |

Use the union of local package ownership and explicit pins. A local declaration cannot turn into an external dependency just by changing a package name or path. Include dependencies exposed by notation and instance resolution after elaboration. If the type depends on a proof term, follow that reference as part of the type too. Unknown ownership, opaque data without adequate evidence or ambiguous names prevent complete comparison.

## 3. Make the comparison repeatable

1. Canonicalize Lean expression constructors using bound-variable positions and ordered universe parameters. Preserve constant identities, binder information, argument order, literals and projections. Ignore source locations, presentation metadata and bound-variable spelling. Keep the algorithm version.
2. Visit each declaration once per environment and role. Resolve references across batches before finalizing. For mutual recursion, compare a deterministic list of members and directed edges. Hash sorted node and edge records after discovery, avoiding recursive hashes of cycles.
3. Compare expected and observed target sets, node kinds, structural keys, reachable members and external pins. Preserve a shortest witnessed path to each changed dependency. Missing display text may fall back to raw data. Missing structural evidence cannot be replaced with printed text.
4. Stream large graphs and bound traversal work. A size, memory or time limit records the unresolved frontier and incomplete result. Never truncate a set and mark it complete. Different fingerprint versions require a trusted recomputation or explicit migration.

## 4. Apply the selected policy

- **Strict by default.** A changed type, local meaning-bearing declaration or missing required target blocks the original claim. A proof-only change reruns proof checks.
- **Proved equivalence.** Check the bridge against the independent original environment. To call the statements equivalent require both directions. To discharge the original require an audited derivation from a proved candidate back to the exact original. A stronger theorem can suffice without claiming equivalence. Check the bridge for forbidden axioms and circular reliance on the original placeholder.
- **Human review.** Record the difference and reviewer rationale. A reviewer may request a bridge or approve a new revision. Approval alone never raises the old candidate to L4.
- **Axioms.** Standard permits only `propext`, `Classical.choice` and `Quot.sound`. Constructive starts empty. Custom records the exact approved list and labels additional assumptions. All profiles prohibit `sorryAx`, including indirect uses. Distinguish declarations present from actual transitive uses and label missing paths honestly.

**Worked example.** The target `main : 3 < Bound` uses `Bound := Limit`. Changing `Limit` from 10 to 100 leaves the target text unchanged. The expected report names `main → Bound → Limit`, shows both values and blocks the old claim under strict comparison. Replacing only the proof tactic leaves statement comparison intact and still requires checking the new proof.
