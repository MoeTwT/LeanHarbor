# LeanHarbor milestones

## Unreleased · 1.2.0 M1

- Keep reviewed explicit locks in the registry archive. Review and replace a lock without unlocking first. Retain its activation history across run cleanup.
- Freeze the selected commit, checks, targets, baseline and tool requirements before acknowledging a new job. Display the original scope and any tighter limits on the attempt. Keep older runs and pending work identifiable.
- Accept unfamiliar material only through a bounded, data-only preview. Require a dashboard session for administration, even when a request also carries machine credentials.
- Journal schema 8 requires a coordinated service upgrade. Back up all volumes together before testing. See the [M1 notes](docs/releases/1.2.0/M1.md) for limits and the test procedure.

## LeanHarbor 1.1.4

- Fix false alarms in live and historical logs. Successful Lake builds such as `Cache.Warning:c.o`, the `fast fail` setting and zero failure counts no longer trigger the errors filter.
- Use Lean diagnostic levels ahead of keywords in paths and messages. Keep hints and proof context with the original diagnostic without marking them as separate issues. Verification and strict warning policies are unchanged.

## LeanHarbor 1.1.3

- Scan disk usage on demand in the signed-in dashboard. Confirm cleanup across all target sets for the selected repository and branch, choosing between root `.lake/build` directories and complete checkouts with dependencies.
- Block cleanup during verification. Keep shared toolchains, Git mirrors, reports, history, credentials and other projects and branches intact. The machine API and MCP cannot delete caches.
- Upgrade web, sync and verify together. The verifier handles scans and cleanup with existing volume mounts.

## LeanHarbor 1.1.2

- Run declaration batches in separate processes and split failed file imports while keeping transitive dependencies, axiom checks, declaration locks and requested kernel replay.
- Reduce mappings on Lean 4.37.1 by loading complete private declaration data without compiler IR for eligible modules on constrained hosts. No host tuning is required.
- Show batch coverage, retries and warning counts in the dashboard and CLI/MCP. Collapse ordinary dependency warnings while keeping original logs and proof-sensitive diagnostics.
- Allow confirmed Python interpreter changes for standard desktop MCP registrations. Preserve custom configurations and journal schema 7.

## LeanHarbor 1.1.1

- Run the container and primary CI checks on Python 3.15. Retain Python 3.11 compatibility tests.
- Distinguish project, dependency and unresolved build warnings. Strict mode defaults to blocking project and unresolved warnings. Choose all sources to retain the prior policy.
- Keep proof checks, build errors and requested replay mandatory. Count warnings from command output before truncation and label their origins in the dashboard, HTTP API and CLI/MCP.
- Preserve journal schema 7. Upgrade the services together and refresh the standalone client.

## LeanHarbor 1.1.0

- Size build and replay concurrency against visible CPU and memory budgets. Record the decision in the dashboard, history and API. Add read-only CLI `resources` and MCP `leanharbor_resources`.
- Reduce mapping pressure for large audits by compiling the same Lean inspector. Preserve module scope, evidence and replay requirements. Warn at 85% mapping usage without changing host settings.
- Detect a commit SHA entered as a build target before downloading dependencies. Clear a mistaken inherited branch target before resubmitting.
- Keep journal schema 7. Upgrade all three services between runs and replace the local CLI/MCP script.

## LeanHarbor 1.0.3

- Show process mappings, peak mappings and the host vm.max_map_count during declaration inspection and kernel replay. Keep mapping failures, allocation failures, signals and cgroup OOM evidence distinct.
- Mark incomplete declaration counts as unknown. Preserve runtime exceptions in warning-heavy logs and resolve unambiguous Lake path-package diagnostics in the checkout, including paper runs.
- Defer content hashing on an empty checkpoint cache until a successful scan. Continue validating inputs before saving and before reuse.

### Upgrade

Upgrade web, sync and verify together between runs. Journal schema 7 is unchanged. Refresh the standalone CLI/MCP client from this release. Existing reports retain their original evidence. LeanHarbor does not change host kernel limits. If the sampled process approaches vm.max_map_count, review host limits and memory before retrying.

## LeanHarbor 1.0.2

- Include compiled modules from repository-local Lake path packages in declaration audits, coverage and kernel replay. Reject duplicate compiled module names across packages.
- Reuse unchanged local dependency builds during ordinary checkouts. Rebuild when dependency trees or project configuration change, and keep protected audits clean.
- Hide cleared results and logs from the dashboard and MCP immediately. Deleted attempts and their tickets return 404. The verifier removes matching snapshot and log files without interrupting running or queued jobs.

## LeanHarbor 1.0.1

- Keep the MCP session responsive when a report contains malformed audit sections, diagnostic entries or statement changes. Report missing API capabilities as a client error.
- Tighten CLI and MCP argument validation and remove ambiguous client type checks.
- Fix an uninitialized output variable when a subprocess streams logs and captures output at the same time. Add regression tests for both paths.

## 1.0.0

- Introduce the stable bearer API under `/api/v1/`, a capability endpoint, structured errors and an OpenAPI 3.1 contract available from About. Existing unversioned routes remain available.
- Let CLI and MCP clients discover the API with a read-only request. Only a missing discovery endpoint enables automatic fallback. Verification submissions never retry on another route.
- Exercise both directions of compatibility with the pinned 0.5.9 and 0.9.0 releases, including queued work, reports and existing share links. The journal stays at schema 7. Add bilingual deployment, upgrade, backup and rollback instructions.

## 0.9.0

- Export terminal attempts as offline HTML, Markdown, canonical JSON or a scoped SVG badge. Include the stored toolchain, dependency manifest, checked declarations, policy, coverage, reuse and build recipe when recorded.
- Create expiring read-only links to a redacted report and its badge. Revoke both together or delete the source history. Journal schema 7 adds evidence and share tables. Historical data stays available with unknown evidence explicitly marked.
- Add `leanharbor_export` and a streaming CLI download with SHA-256 checks. Upgrade the registered client and restart the MCP host.

## 0.8.0

- Schedule new jobs by branch, local time window, available host memory and CPU use. Set separate day and night thread counts for builds and kernel replay. Existing projects keep their current behavior.
- Opt in to reuse complete declaration scans and successful kernel replays for identical inputs. A restarted automatic job can reuse a completed scan while replay starts over. Paper checks always run fresh.
- Show waiting reasons, stage duration and original run IDs in the dashboard, history, HTTP and MCP. Journal schema 6 adds nullable execution metadata. Old runs retain their existing reports.

## 0.7.1

- Compare two stored declaration audits on the same branch, including repeated attempts of one commit. Review theorem additions, removals and changes alongside the validation scope, duration and peak replay RSS.
- Track compiled type and proof terms separately. Distinguish a direct proof change from changes in theorem dependencies, axiom usage or unfinished proofs inherited from another lemma. Incomplete evidence remains unknown.
- Add read-only comparison to history, HTTP, the CLI and MCP. No database migration or automatic recheck of old commits is required.

## 0.6.3

- Use one two-second verifier memory snapshot for both live dashboard readings. Preserve historical checker samples.
- Browse audited theorems by name, displayed type, axiom, module and status. Open the exact source revision when available.
- Follow dependencies and reverse references, inspect witnessed axiom paths and rank direct sorry users by distinct affected theorems.
- Add read-only theorem queries to HTTP, CLI and MCP. Load paged results in the dashboard and preserve complete JSON exports. Existing history and verification rules remain compatible.

## 0.6.2

- Lock main theorem types and selected definition bodies to a reviewed passing audit per branch. Show statement changes in history and keep snapshots across history cleanup.
- Check transitive axiom dependencies against an optional allowlist and show affected theorems and available reference paths.
- Report source coverage and optionally require selected modules or all in-scope sources. Rebuild project outputs for enforced audits to prevent stale modules from hiding omissions.
- Include safeguard results in JSON and MCP reports. Existing branches retain their default pass criteria.

## 0.6.1

- Group Lean diagnostics by file, preserve hypotheses and goals, copy an issue with its SHA and open the matching GitHub source line. Error filtering follows diagnostic boundaries.
- Distinguish compiler errors, unfinished proofs, timeouts, crashes, interrupted replay, explicit kernel rejection and observed OOM events. Record the evidence in history, JSON and MCP reports.
- Retain the first located error across log rotation, label truncated output, and recover older context from retained logs where possible.
- Back up volumes and upgrade web, sync and verify together between runs. SQLite schema v5 adds failure evidence and truncation metadata.

## 0.6.0

- Select a per-branch or one-off verification mode and Lake targets. Quick builds, daily audits, required strict replay and clean paper runs record their actual scope. Strict audits stop before replay on unfinished proofs by default.
- Inspect and reorder waiting jobs, cancel a specific run or clear waiting jobs. Choose every commit, latest only, hybrid or manual scheduling. Cancelled runs remain visible in history.
- Read the queue and submit scoped checks from the 0.6.0 MCP client. Queue mutations require a dashboard session.
- Add GitHub Actions coverage for Python, Lean/Lake, Chromium and the container. Upgrade web, sync and verify together between runs. Back up the journal before its automatic SQLite v4 migration.

## 0.5.9

- Follow the system appearance by default or choose a persistent light or dark theme from the header. Switching themes does not reload the page or interrupt verification.
- Only the web service needs updating from 0.5.8.

## 0.5.8

- Adjust total and replay timeouts on a running verification without restarting its subprocess. Changes apply only to the selected run and take effect after verifier acknowledgement. The original start times and branch defaults are preserved.
- Update web and verify together between runs. A verifier started on an older version cannot apply live changes.

## 0.5.7

- Display verifier memory as a usage bar with used and total values alongside host memory. Show text only when there is no reliable ratio.

## 0.5.6

- Show verifier cgroup memory usage and limit on the overview and in each MCP project even while idle. Separate host RAM from container memory. Samples expire after 35 seconds.
- Recreate the verify and web services together, retaining their shared reports volume. No Docker socket or additional privileges are needed.

## 0.5.5

- Track project modules during kernel replay. On Lean 4.37.1 the panel distinguishes confirmed results from module announcements. See the remaining time budget and which timeout stopped the run.
- Preview and clear completed verification history across all pages or for the current filters. Running and queued jobs, current workspace logs, and caches are preserved.
- Update web, sync and verify together after active jobs finish. Keep the existing Compose project, volumes and credentials. The 0.5.4 MCP client remains compatible.

## 0.5.4

- Open About to check LeanHarbor releases, compare Lean and Mathlib versions, inspect locked dependencies and visit the GitHub and Docker Hub projects.
- Distinguish the branch tip from the verification checkout and retain per-run snapshots. Add read-only `leanharbor_about` and `leanharbor_versions` MCP tools.
- Optionally try a compatible stable or RC pair in a disposable checkout without writing to GitHub or changing the normal verification result. Flag the Lean 4.36.0 multi-module replay issue without suppressing crashes.
- Wait for active jobs to finish before recreating all three services. Keep existing volumes. Replace the local MCP script in place and restart the desktop app.

## 0.5.3

- Adjust Lean build threads, replay threads, shared and replay deadlines and the silent-module warning for each branch from the dashboard. Only future runs use the new settings.
- Follow leanchecker process CPU, resident memory, container memory, peaks and the last module reported. A silence warning leaves the process running.
- Record the active limits and replay diagnostics in run history, REST and MCP. Older history remains readable. An incomplete replay still fails verification.
- Wait for active runs to finish before updating all three services together. Preserve existing volumes and credentials. The 0.5.2 MCP client remains compatible.

## 0.5.2

- Log audit milestones immediately and emit a checkpoint every 100 theorems plus the final batch. Display count, speed, estimated remaining time and worker heartbeat on the dashboard and in live history.
- Separate declaration checks, verbose kernel replay and strict build checks. Preserve failures and never count skipped replay as a pass.
- Expose live audit snapshots to the API and MCP. Hide configuration markers from MCP project lists and provide actionable guidance for mistaken project IDs.
- Upgrade after active runs finish. Keep existing volumes and secrets. Replace the local client at the original path and restart the desktop app.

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
