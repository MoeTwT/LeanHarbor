# LeanHarbor milestones

## 0.5.1

- Choose English or Simplified Chinese from the header. The dashboard saves your choice locally.
- Set kernel replay per monitored branch. Existing configurations inherit the verifier setting. A leanchecker crash with exit code 139 or -11 records a failure without automatic retries.
- Watch Lean toolchain and Mathlib cache downloads, including speed, estimated time when available and a stall warning.
- Update the local MCP script for desktop registration without the Codex CLI and polling by either run ID or request ticket. Keep its existing path and restart the app.
- Upgrade the three services together with the same project name, credentials, network binding and volumes.

## 0.5.0

- Manage GitHub credentials in the repository editor, with a separate volume shared only by web and sync.
- Import trusted Bash and Python checks, follow the active step, and inspect per-step results through history, REST and MCP.
- [Synology Compose](compose.synology.yaml) uses the prebuilt amd64 image and avoids CPU quotas on kernels without CFS support. Preserve existing data volumes and add the credentials volume when upgrading.

## 0.4.0

This combined update covers the following feature milestones. Upgrade all three containers together, preserve existing volumes, and configure a separate API token for [local Codex access](docs/CODEX.md). The new journal starts on upgrade. It cannot reconstruct logs from previous versions.

| Milestone | Capabilities included |
| --- | --- |
| 0.1 | Self-hosted Git polling, pinned Lean toolchains, Lake targets, Mathlib cache support, retry and resource limits |
| 0.2 | Multi-repository dashboard, live progress, resource counters, per-commit queue and persistent attempt history with source locations |
| 0.3 | Declaration audit, unfinished proofs, axiom dependencies, interactive theorem graph, optional kernel replay and JSON reports |
| 0.4 | Token-scoped REST, exact commit requests, CLI, stdio MCP, local Codex registration and a documented repair and recheck workflow |

See the [upgrade guide](README.zh-CN.md) and [security model](SECURITY.md) before switching a project away from its previous CI.
