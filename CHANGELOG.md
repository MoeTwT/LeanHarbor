# LeanHarbor milestones

## 0.4.0

This combined update covers the following feature milestones. Upgrade all three containers together, preserve existing volumes, and configure a separate API token for [local Codex access](docs/CODEX.md). The new journal starts on upgrade. It cannot reconstruct logs from previous versions.

| Milestone | Capabilities included |
| --- | --- |
| 0.1 | Self-hosted Git polling, pinned Lean toolchains, Lake targets, Mathlib cache support, retry and resource limits |
| 0.2 | Multi-repository dashboard, live progress, resource counters, per-commit queue and persistent attempt history with source locations |
| 0.3 | Declaration audit, unfinished proofs, axiom dependencies, interactive theorem graph, optional kernel replay and JSON reports |
| 0.4 | Token-scoped REST, exact commit requests, CLI, stdio MCP, local Codex registration and a documented repair and recheck workflow |

See the [upgrade guide](README.zh-CN.md) and [security model](SECURITY.md) before switching a project away from its previous CI.
