# Terms and examples

[简体中文](../zh-CN/product/TERMINOLOGY.md) · [Planning index](../README.md)

| Term | Meaning in LeanHarbor |
| --- | --- |
| Research question | Natural-language objective. A human may review how closely a Lean statement represents it. |
| Original statement | Expected Lean type and meaning-bearing dependencies from an independently selected source. A template may lack a proof. |
| Candidate | A particular submission at an exact revision. A mutable branch name alone cannot identify it. |
| Baseline | Approved, immutable original snapshot. A history comparison uses a reference run without changing protection. |
| Target | Required theorem, milestone or helper. A complete solution needs a checked proof of the original, including any necessary case coverage. |
| Statement dependency | A reference reachable from a target type through local declarations that determine its meaning. |
| Proof dependency | A declaration used in deriving the result. Its axioms and placeholders matter even when its proof may change. |
| Fingerprint | Versioned digest of a structural representation. A printed formula or file checksum alone cannot establish equivalence. |
| Verification scope | Exact targets, required modules, excluded paths, policy, baseline and input revision covered by an assertion. |
| Request, job, run | A request receives a ticket. A queued job describes frozen work. Each execution attempt gets a run ID. |
| Declaration audit | Inspection of actual compiled declarations, coverage, dependencies and axioms. |
| Kernel replay | Rechecking the relevant compiled declarations with the recorded checking tool. Count the confirmed scope. |
| Evidence level | Highest consecutive [L0–L5](../specifications/TRUST_LEVELS.md) requirements satisfied for one scope. |
| Outcome | What happened on this attempt, such as a changed statement or a timeout. It may include successful earlier phases. |
| Reproduction | A fresh execution in a clean independent environment with evidence compared. Operator independence is stated separately. |
| Publication | An authorized, versioned disclosure. Proof checking, human review, copyright permission and publication are distinct decisions. |

**Example.** If all 68 planned subcases have a corresponding file, the task list can be complete. Without a checked argument that the cases exhaust the domain and imply the original, the problem stays open. No percentage of mathematical completion follows from the file count.
