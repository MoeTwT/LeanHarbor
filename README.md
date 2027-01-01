# LeanHarbor

[Version 1.1.4](CHANGELOG.md) · [Quick start](#quick-start) · [Deployment, upgrades and recovery](docs/OPERATIONS.md#english) · [HTTP API v1](docs/API.md) · [OpenAPI](docs/openapi.json)

[简体中文 · 群晖安装指南](README.zh-CN.md) · [Connect local Codex](docs/CODEX.md) · [Configuration](#configuration) · [Security](SECURITY.md) · [Apache-2.0](LICENSE)

[Product and engineering plans](docs/README.md) · [1.2.0 scope](docs/releases/1.2.0/SCOPE.md) · [Development checklist](docs/releases/1.2.0/DEVELOPMENT.md)

LeanHarbor monitors trusted GitHub repositories and verifies their latest Lean 4 commits on your x86-64 Linux machine or NAS. Manage branches, trigger checks and follow Lake output in an English or Simplified Chinese dashboard. No GitHub Actions runner, webhook or public port is required.

The dashboard follows your browser language. Use the language button in the header to save your choice. During setup it shows the Lean toolchain download size and Mathlib cache file counts when available. If the total is unknown, the progress bar stays indeterminate.

### Review a proof outside the dashboard

Open a completed attempt in History and select **Export and share**. The default summary withholds identifying details. Uncheck redaction to export a private report for a trusted reviewer. Keep its JSON as `report.json` next to the HTML or Markdown report. Review the commands and run them in an isolated, empty directory. They cover checkout, build and applicable replay. Repeat the declaration audit and policy review with the recorded LeanHarbor settings. Configure main theorems before verification to capture their statements.

The verifier records the toolchain and a complete eligible Lake manifest up to 4 MiB, independently of the 100-entry dashboard preview. Missing, unsafe or oversized inputs are marked. A valid `LEANHARBOR_IMAGE_DIGEST=sha256:…` on verify records an operator-supplied digest. It is optional and never inferred from a mutable tag. Old runs cannot acquire missing evidence retroactively.

A read-only link and its SVG badge show a fixed redacted snapshot of one attempt. Anyone who can reach the server and has either URL can view both. Copy the URLs on creation, set a lifetime of 1–720 hours and revoke them in History. To show a badge in a public README without exposing your NAS, download the SVG and commit it alongside the README. Replace it after the next review. See [privacy and limitations](SECURITY.md#reports-and-links).

### Running long checks on a NAS

In branch settings, open **Scheduling and checkpoints**. Set an IANA time zone and a start window, for example `Asia/Taipei` and 22:00–07:00. Leave both times blank for all-day admission. CPU and available memory thresholds apply to the host. Jobs wait if a required reading is unavailable. Manual requests and upgrade trials observe these gates too. Fetching continues and running jobs finish under their existing limits. Daytime runs start between 08:00 inclusive and 20:00 exclusive. Blank thread counts inherit the regular settings.

Checkpoint reuse is off by default. With reuse enabled, the verifier still checks out and builds the commit, hashes inputs, reevaluates proof policy and runs configured strict and custom checks. It can reuse a complete clean scan and, independently after that scan, a successful replay. Partial replay starts over. Paper mode and upgrade trials run fresh. Quick mode only builds. Hashing a large toolchain and dependencies adds disk reads.

Each branch retains one local record under `/data/.leanharbor-checkpoints` in the work volume, separate from history. Use only trusted repositories. Clearing history does not erase this record. See [execution metadata](docs/API.md#scheduling-and-checkpoints) for provenance and invalidation rules.

![Example of toolchain download progress](docs/download-en.png)

After checkout, use **Adjust time limits** for the active verification. Quick additions extend both configured limits. Leave the replay limit blank to use only the run limit. Each timer keeps its original start. Wait for verifier confirmation. Branch defaults are unchanged. Runs started on older workers cannot be extended.

Use the appearance menu next to the language button to follow your system or choose Light or Dark. The preference is saved in this browser.

If module loading fails, compare the sampled peak mapping count with the host’s `vm.max_map_count` and inspect container memory and host logs. A failed mapping alone cannot establish an OOM kill. LeanHarbor leaves host limits unchanged.

## Diagnose a failed check

Open **Diagnostics** from a failed run or its history entry. Messages are grouped by file with hypotheses and highlighted `⊢` goals. Copy a diagnostic with the repository, commit and location, or open that line at the exact SHA on GitHub. External paths and package directories are excluded. Check copied text for private content before sharing.

Reports distinguish compilation errors, unfinished declarations, timeouts, suspected crashes, incomplete replay and explicit kernel rejection. Exit 139 suggests a segmentation fault. An OOM label requires both SIGKILL or exit 137 and a positive local cgroup `oom_kill` delta during the command. The counter cannot identify the victim process.

The workspace displays the last 128 KiB. Log rotation preserves the first source-located error separately. Parsing prioritizes errors and normally retains up to 200 diagnostics, 256 Ki characters total and 32 Ki characters of context per message. Older reports can recover only information still present in their logs and replay metadata.

## Verification modes and queue

Previous runs keep their original evidence. Runs before 0.6.0 have no mode information. See the [upgrade checklist](docs/OPERATIONS.md#upgrade-and-restore) before changing images.

Use **Verify now** to queue the displayed commit, even during a run. Override the mode, Lake targets or early stopping for this job only. Unspecified values follow branch settings at claim time. Each target set uses a separate build cache and can consume additional disk space.

| VERIFY_MODE | Scope |
| --- | --- |
| inherit (default) | Existing strictness, checker and custom steps |
| quick | Build only. Skip audit, replay, strict and custom checks |
| daily | Build, audit, configured strictness and custom checks. Skip replay |
| full | Require strict checks and kernel replay for the selected targets, then run configured custom steps |
| paper | Full verification in a fresh temporary checkout with existing toolchain and Mathlib cache policy |

Even a clean replay covers the selected targets only. Review the statement against the paper yourself. Custom axioms are allowed by default. History records the scope. With strict checks, `FAIL_FAST=yes` stops before replay on unfinished proofs or definitions and retains the audit. Setting it to `no` allows replay before the final verdict.

**Per-branch proof safeguards**

1. Enter fully qualified main theorems and any definitions whose bodies matter, one per line (up to 32 of each). Before locking, an audit checks that these declarations exist with the expected kinds.
2. Review the commit, statements and definitions in a passing history audit and select **Lock as baseline**. The registry volume keeps this snapshot across history cleanup. Unlock it in branch settings before replacing it. LeanHarbor compares structural kernel expressions for theorem types and selected definition types and bodies. Proof edits and binder renaming are fine. Equivalent reformulations can trigger changes, and indirectly referenced definitions are not automatically protected.
3. Optionally enforce an allowlist on transitive axiom dependencies of main or all audited theorems. It starts with `propext`, `Classical.choice` and `Quot.sound`. An empty list permits none. You cannot allow `sorryAx`. Paths appear only when direct references establish them.
4. Coverage defaults to reporting only. Require named modules or all in-scope sources to match compiled objects and audited modules unambiguously. The scan skips `.git`, `.lake` and each package’s `lakefile.lean`. In-repository path packages listed in `lake-manifest.json` contribute their own compiled modules to declaration checks and kernel replay. Ordinary checkouts retain local build outputs when package trees and root build configuration are unchanged. Protected checks still rebuild. Repository-relative patterns such as `Examples/**/*.lean` exclude sources without waiving required modules or axiom checks. Coverage does not measure kernel replay.

Quick mode skips safeguards. Enforced audits clean project build outputs while retaining dependency caches, which can increase runtime. Violations stop before replay even outside strict mode, keep the report and skip automatic retries.

Clearing history also removes matching dashboard results, logs and ticket lookups. The verifier cleans the corresponding report files. Active jobs, queued work, proof baselines and build caches are preserved.

**Queue** lets you move a job to the top, move it up or down, cancel one job or clear waiting jobs. An active cancellation takes effect on verifier acknowledgement and prevents automatic retry. Scheduling changes apply at sync and preserve active runs and manual requests. `QUEUE_POLICY=all` checks every commit by default. `latest` supersedes older waiting automatic jobs. `hybrid` builds older queued commits in quick mode and applies the branch mode to the tip. `manual` continues syncing and drops waiting automatic jobs.

[GitHub Actions](.github/workflows/ci.yml) checks the application on pushes and pull requests using temporary repositories without NAS credentials. Run the unit suite with `python3 -m unittest discover -s tests`. The workflow also exercises real Lean, Chromium and the container.

## Versions and updates

Open **About** to see the running LeanHarbor release, links to [GitHub](https://github.com/MoeTwT/LeanHarbor) and [Docker Hub](https://hub.docker.com/r/lolipix/leanharbor), and the Lean and Mathlib pins for any monitored branch. Expand the dependency list to see up to 100 entries from `lake-manifest.json`. Dependencies without a recognized release tag show the locked Git revision when available. Compare the branch SHA with the checkout SHA before drawing conclusions about an active run. New runs save their own snapshot in history.

![Example of the About page and a trial with sample data](docs/versions-en.png)

**Check for updates** refreshes public release metadata. Sync checks daily and retries after an hour on failure. Checks use public GitHub endpoints without repository credentials. The running version comes from the application in the web image. The latest app release comes from GitHub Releases. Keep web, sync and verify on the same image version. Checking never replaces containers.

- **Pinned** is the default. Normal verification always uses the committed project files.
- In **Edit repository**, optionally enable **Stable trials** or **Trials including RCs**. LeanHarbor checks the Mathlib release's own toolchain before selecting a pair. A trial needs a supported direct Git dependency on official Mathlib with a literal version tag. A stale lookup or a downgrade never starts a trial.
- The verifier takes ready commit jobs first. A trial runs `lake update mathlib`, builds and checks a disposable checkout. It can consume substantial space and delay incoming jobs. The same verifier and toolchain cache are shared, so only enable trials for trusted code. The latest trial has its own log and result. **Verify now** queues a regular run only. To adopt the change, commit the updated pins and manifest yourself.
- Update the local [MCP client](docs/CODEX.md) for `leanharbor_about` and `leanharbor_versions`.

## Following a proof audit

![Illustrative audit checkpoints in the dashboard](docs/audit-en.png)

After Lake builds the project, the inspector logs module loading, declaration scanning, axiom checks and report writing. It flushes counts every 100 theorems and at the end. Throughput and ETA apply only to theorem checks. The dashboard and the history dialog show the last checkpoint and the worker heartbeat separately.

The verifier emits a heartbeat about every ten seconds during the inspector, kernel replay and strict warning checks, even if the subprocess is silent. A heartbeat confirms that the worker is waiting. Look for a changing count to confirm progress. A complete count still leaves the report, optional kernel replay, strict build and custom checks. A verbose replay announcement names a module the checker is waiting on. Several modules can run in parallel, so the last name alone cannot identify the cause of a crash.

The published container uses Python 3.15. Existing standalone clients remain compatible with Python 3.11 and later.

## Warning sources

In strict mode, the default `project` policy blocks project warnings and unresolved warnings. Ordinary warnings in unambiguous Lake path or Git dependencies remain visible. Warnings mentioning sorry, sorryAx or admit still block. Select `all` to retain the previous Lake warning rule. Both settings preserve build errors, proof checks, requested replay and custom checks. Lean options that promote warnings to errors are respected. The report counts each category before log truncation, taking the higher count across the initial and strict builds.

## Adaptive resource use

At admission, configured and scheduled thread counts become ceilings. The worker combines CPU affinity, quota, host available memory and cgroup headroom, discounting inactive file cache. It reserves 1 GiB and budgets 2 GiB per build thread and 4 GiB per replay thread, with a minimum of one and a single thread when memory is unknown. This heuristic cannot guarantee that an individual proof fits. The dashboard and history retain the decision.

The verify service starts a fresh declaration inspector process per batch. Set `AUDIT_BATCH_SIZE=auto` (default) or a maximum of 1–65535 direct modules. Auto selects 512 for unknown limits or up to 65536 mappings, 1024 up to 131072 and 2048 above. Each root still loads its transitive imports. A file mapping failure during import splits just that batch in two. A single root that cannot load fails the run. Crashes, timeouts and proof errors never trigger this split.

For large scans on hosts with a low or unknown mapping limit, the verifier compiles the inspector once when possible. On Lean 4.37.1 it also supplies complete private declaration artifacts without compiler IR for eligible modules. Every batch must finish and its module and theorem inventory must agree before policy checks or checkpoint publication. Requested kernel replay still uses the original toolchain and the entire module set. No host configuration changes are required.

The dashboard collapses ordinary third-party warnings with unambiguous sources by default. Expand them or download the retained raw log. Project warnings, ambiguous sources and proof-related messages remain visible.

## Branch resources and timeouts

Open **Edit repository → Resources and timeouts**. The verifier reads changes when it picks up the next job on this branch. Editing only these values never queues a new run. Use **Verify now** to repeat the same commit. Clear a field to restore its default.

| Setting | Range | Default in Compose |
|---|---|---|
| Build threads | 1–64 | 2, from `LEAN_NUM_THREADS` |
| Replay threads | 1–64 | Build thread setting |
| Run timeout | 60–604800 s | 7200 s, from `TIMEOUT_SECONDS` |
| Replay timeout | 60–604800 s | Remaining run time |
| No new module warning | 10–86400 s | 300 s, advisory only |

The run clock starts after checkout. Replay ends at the earlier of its own deadline and the shared deadline. The thread setting tunes Lean's scheduler. Docker memory, CPU and process limits remain in Compose. The dashboard has no access to the Docker socket.

![Example of replay diagnostics](docs/replay-en.png)

During replay the verifier samples leanchecker CPU (100% per core), resident memory and container memory roughly every two seconds on Linux. Missing measurements appear as dashes. Check the timestamp and last module alongside the worker heartbeat. A silent checker may still be busy. History retains the effective settings, last available sample, peaks, timeout and exit status. A short run can end before the first sample.

[See the settings form](docs/limits-en.png)

## Private repositories and additional checks

Use the [prebuilt Compose file](compose.synology.yaml) for Linux amd64 or build from source below. Upgrade all three services together and keep the same project name and volumes. The new `credentials` volume must be writable by web, read-only for sync and absent from verify. Retain the original sync mount if using a legacy token file.

Over HTTPS or an SSH tunnel, open the repository editor to set, rotate or remove a fine-grained, read-only GitHub token per tracked branch. The UI never returns the saved value. See [credential storage and migration](SECURITY.md).

![Repository editor](docs/editor-en.png)

To run extra checks after the standard build and audit, type or import a UTF-8 file with one command per line, for example

```text
bash scripts/verify.sh
python3 -I -B scripts/check.py Example
```

Scripts must exist at the checked-out revision. Use relative .sh or .py paths, simple positional arguments or --flags. Python always runs with -I -B. No shell expressions, symlinks, inline code or secrets. Up to 64 checks and 8192 characters. Scripts run from the project root with the remaining build timeout. A failing step fails the run and skips later steps. Review the per-step results in history and JSON reports. The service does not interpret Actions YAML or conditional expressions.

## Quick start

For the published amd64 image, use the [prebuilt deployment steps](docs/OPERATIONS.md#choose-a-deployment). To build from source, use Docker Compose v2 and the commands below. Each proof repository needs a root `lean-toolchain` and `lakefile.toml` or `lakefile.lean`. Pin the toolchain and commit `lake-manifest.json` for reproducible dependencies.

```sh
git clone --branch v1.1.4 https://github.com/MoeTwT/LeanHarbor.git
cd LeanHarbor
cp .env.example .env
chmod 600 .env
```

Set `WEB_PASSWORD` in `.env` to a unique random password of at least 12 characters. Leave `REPO=OWNER/REPO` to start with an empty dashboard. For private repositories, set up [read-only credentials](SECURITY.md) first.

```sh
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

Open [the local dashboard](http://127.0.0.1:8787) and sign in. For NAS access set `WEB_BIND` to the NAS LAN IPv4 address and visit that address on port 8787. Use a trusted network and an HTTPS reverse proxy. Never forward this port directly to the Internet.

- Select **Add repository** to add an owner/repository or GitHub URL and exact branch. Use the sliders button to edit settings or remove monitoring. Multiple branches of a repository can be tracked separately.
- **Verify now** requests a fresh fetch and rebuild, even at the same SHA. A single worker handles jobs in rotation. Pausing or removing a branch prevents future jobs and leaves running jobs and caches intact.
- The dashboard polls every two seconds. It shows the build phase, elapsed time and Lake task counts when available. Select **Errors only** for errors, warnings and nearby lines. Copy visible text or download the latest 128 KiB of output. Switch to **History** for persistent per-attempt logs, diagnostics and proof reports.
- Compare the displayed SHA to GitHub before relying on the result. An older log may remain visible while another commit waits. The service does not write PR statuses back to GitHub.

## Project cache

Sign in, select a repository and branch, then click **Cache** at the top right of its details. **Project cache** scans disk usage when opened. Use **Rescan** to refresh the estimate. Cleanup is unavailable during verification.

Both options cover every Lake target set on the selected branch, including the default targets.

- **Clear build outputs** removes only the root `.lake/build` in each checkout. Dependency builds are retained.
- **Clear all project cache** removes those checkouts, including dependencies and build outputs of packages inside the repository. The next run recreates its checkout and may need to download dependencies again.

Review the branch and scope, then select **Confirm cleanup**. Shared Lean toolchains, Git mirrors, reports, history, credentials and other branches and projects are preserved. Filesystem snapshots can reduce the space actually freed. Stopping containers or clearing history leaves these caches in place. See [cache storage and operation](docs/OPERATIONS.md#project-cache) for deployment details.

## History and audit

![Commit history and verification outcomes](docs/history.png)

Filter by repository, branch, SHA prefix and outcome. Each attempt records the commit, message, timing, output, source locations and a downloadable JSON report. The journal volume keeps a SQLite database across service restarts. It stores compressed rolling log tails (about 1–2 MiB per run before compression) and audits. Removing a branch keeps its history. There is no automatic expiry. Monitor disk space and stop all services before backing up registry and journal volumes.

With the default policy, only the tip is queued on first sync. A fast-forward enqueues every newly reachable commit, including those between polls. A rewritten branch queues its new tip. Commits already unreachable before polling cannot be recovered. Interrupted automatic jobs are requeued on restart. Explicit requests become terminal and may be submitted again.

After a successful Lake build, Lean inspects compiled project modules with corresponding sources, records direct theorem edges, collects transitive axioms and flags unfinished proofs and definitions. The dashboard displays the graph and permits inspection of custom axioms. Explicit target sets use separate working directories. Nonstandard layouts, stale modules with surviving source files and files outside the build can affect coverage. A failed compilation has no declaration audit.

### Compare two proof audits

In **History → Compare runs**, select a base and a second audited attempt on the same repository and branch. You can change pages between selections or swap the direction afterwards. This does not change a locked baseline or launch a build. Compare main theorems, newly introduced or resolved sorry dependencies, direct dependencies, axioms, duration and peak checker RSS. Results are paged and searchable.

For example, completing a lemma can remove a downstream theorem’s dependency on `sorryAx` without changing that theorem’s own proof term. The comparison keeps those changes separate. Fully qualified names identify theorems. Renames show up as removals and additions. Check the scope warnings before interpreting a missing declaration as deleted source.

New audits compare compiled expression structure, ignoring binder names and metadata. A tactic edit can elaborate to the same proof, and logically equivalent types can have different structures. Old or oversized expressions may lack fingerprints. Unknown comparisons are shown explicitly. See [comparison limits](docs/API.md#compare-audits) and [MCP examples](docs/CODEX.md).

![Sample theorem comparison](docs/compare.png)

### Find a blocking lemma

In **History → Theorems**, choose a main theorem or search by name, namespace prefix, displayed type or axiom. Filter by module or proof status. Follow dependencies to see what a theorem uses, or switch to dependents to see what uses a lemma. When the source is unambiguous, its link points to the audited commit.

The blocker list ranks up to 20 direct `sorryAx` users by the number of distinct other project theorems that reach each one. A theorem reached along two paths counts once. Paths follow recorded references only. Dependencies through definitions or external libraries can leave a gap unlocated. These counts do not measure mathematical progress or kernel replay.

New audits store up to 4,096 characters of each rendered theorem type when available. Historical audits may lack type text, source lines or direct axiom evidence. Quick builds skip this inspection. Use the read-only `leanharbor_theorems` MCP tool for the same queries.

![Theorem browser with a sample blocker and its affected theorems](docs/theorems.png)

## Local Codex and REST

New integrations use `/api/v1/`. Read `GET /api/v1/capabilities` for the API version and feature list or fetch the authenticated [OpenAPI document](docs/openapi.json) from `GET /api/v1/openapi.json`. Existing `/api/` routes remain available. The CLI and MCP bridge default to automatic selection. Run `python3 leanharbor_client.py capabilities` after setup to see the result.

Set a separate random `API_TOKEN` of at least 32 characters, expose the service only on a trusted network and register a monitored proof branch. With Python 3.11+ on the client machine, run `python3 leanharbor_client.py setup --desktop` for the desktop app, or omit `--desktop` for Codex CLI. Existing users can replace the script at the same path and restart the app. The updated client accepts both request tickets and run IDs. The prompt verifies connectivity before registering a stdio MCP server. See the [LAN setup and verification loop](docs/CODEX.md) and [API reference](docs/API.md).

## Upgrade from an older deployment

Follow the [backup, upgrade and rollback procedure](docs/OPERATIONS.md#upgrade-and-restore). Version 1.1.4 keeps journal schema 7 from 0.9.0. Upgrade all three services together with the same project name, data volumes and credentials. Existing registries take precedence over the initial repository environment. Check status from the source Compose directory after upgrading.

```sh
docker compose exec -T verify python3 /opt/harbor.py status
```

The CLI prints a JSON object for one branch or an array otherwise. Exit code 0 requires a non-empty list with every branch active and passing. Check the outer state and the paused flag. The nested result can belong to an older commit. Timestamps are Unix seconds.

## Configuration

Use `.env` for service settings and initial branch defaults. Recreate affected services after changes.

| Variable | Default | Meaning |
| --- | --- | --- |
| WEB_PASSWORD | empty | Locks the UI unless at least 12 characters are configured |
| WEB_BIND | 127.0.0.1 | Host interface for the dashboard |
| API_TOKEN | empty | Separate bearer token for Codex, disabled when shorter than 32 characters |
| LEANCHECKER | auto | Default for branches set to inherit. In the editor choose auto to replay when available, yes to require replay or no to skip it. Compilation and declaration checks still run |
| WEB_PORT | 8787 | Host TCP port |
| REPO | `OWNER/REPO` | Placeholder for an empty dashboard. Use a GitHub.com owner/repository without a URL or .git for initial monitoring |
| BRANCH | main | Exact branch name |
| POLL_SECONDS | 300 | Seconds between fetches, minimum 60 |
| VERIFY_MODE | inherit | Initial branch mode. See [Verification modes](#verification-modes-and-queue) |
| QUEUE_POLICY | all | Automatic queue handling. Choose all, latest, hybrid or manual |
| FAIL_FAST | yes | Under strict verification stop before replay on unfinished declarations |
| STRICT | yes | Fail on all Lake build warnings, including reported uses of sorry |
| MATHLIB_CACHE | auto | Run `lake exe cache get` when mathlib is in the manifest and dependency settings change. Use yes to skip auto-detection or no to skip the cache command |
| TARGETS | empty | Space-separated Lake targets. If empty, check for default targets via `lake check-build` |
| LEAN_NUM_THREADS | 2 | Default Lean worker count for builds and replay |
| LEANHARBOR_IMAGE_DIGEST | empty | Optional operator-supplied verify image digest for new reports, `sha256:` and 64 lowercase hexadecimal digits |
| TIMEOUT_SECONDS | 7200 | Combined deadline for Lean and Lake after checkout |

- Idle workers check configuration and mirrors every two seconds. Eligible failed automatic tip jobs retry after five minutes, up to three attempts. Policy failures stop automatic retries. A leanchecker process exiting with 139 or -11 leaves the run failed and requires a manual retry or another commit. Explicit API requests run once.
- The verifier defaults to 8 GiB RAM and 2 Lean threads. Sync is capped at 512 MiB. CPU quotas are omitted for NAS compatibility. Adjust these in [docker-compose.yml](docker-compose.yml). Check free space before downloading mathlib.
- Named volumes keep the registry, latest reports, Git, toolchains, dependencies and incremental builds across restarts. Use `docker compose down` to stop and keep volumes. Removing volumes deletes cached data.
- Only public dependencies are supported. Submodules, Git LFS and monorepo subdirectories need additional setup.

## What PASS means

By default the selected Lake targets built successfully, the declaration audit found no unfinished proofs and the strict warning policy passed. Check the report for the kernel replay status. Ensure the root modules import all proofs you expect to check. A passing build cannot rule out hidden warnings, new axioms or omitted modules. Review critical theorems with `#print axioms`. LeanHarbor is intended for trusted code. Read the [security model](SECURITY.md) before deploying.

Before retiring an existing workflow, compare targets and any additional tests or lint commands. Try one failing proof and one fix on a trusted test branch. Check branch protection rules for required CI checks. LeanHarbor does not run other workflows or provide PR merge checks.

## Development

Python 3.11+ and Git are enough for the offline tests. The real Lean suite also needs Bash and an installed Lean toolchain. The example below matches the toolchain used in CI. It puts the toolchain binaries first on PATH because synthetic test repositories include older version pins. The suite intentionally exercises failing and repaired proofs.

```sh
python3 -m unittest discover -s tests -v
docker compose config --quiet
docker compose -f compose.synology.yaml config --quiet

export TEST_AUDIT_TOOLCHAIN=leanprover/lean4:v4.37.1
elan toolchain install "$TEST_AUDIT_TOOLCHAIN"
export PATH="$(dirname "$(ELAN_TOOLCHAIN="$TEST_AUDIT_TOOLCHAIN" elan which lean)"):$PATH"
TEST_LEAN=1 python3 -m unittest discover -s tests -v
```
