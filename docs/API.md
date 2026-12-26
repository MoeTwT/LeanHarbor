# LeanHarbor v0.9.0 HTTP API

Set a random `API_TOKEN` in the NAS project and recreate the web container. Use a dedicated secret of at least 32 printable ASCII characters. Send it in the `Authorization: Bearer <token>` header over HTTPS. Use JSON for POST requests. Omitting the token leaves machine access disabled. Do not use a GitHub token. The [Codex client](CODEX.md) handles authentication and SHA validation.

| Method | Endpoint | Result |
| --- | --- | --- |
| GET | `/api/state` | Projects, current source and result, pending counts, timestamp and system counters |
| GET | `/api/history` | Filtered run summaries in reverse creation order, total count and known repository/branch pairs |
| GET | `/api/history/{id}` | One attempt, log, diagnostics and audit when available |
| GET | `/api/compare?base={run_id}&head={run_id}` | Compare two finished audits from one branch |
| GET | `/api/theorems?id={run_id}` | Search one stored theorem graph and inspect blockers |
| POST | `/api/verify` | HTTP 202, new request ID and the exact SHA |
| GET | `/api/requests/{request}` | Current request state, SHA, run ID and any admission error |

A token cannot add, remove or edit monitored repositories. All holders can read retained logs and trigger checks across **all** configured branches. Restrict access accordingly. Unknown records return 404. Validation errors return 400. Auth failures can return 401, 403 or 503.

## Versions and update checks

`GET /api/state` includes `about` with the bundled `version`, latest GitHub release `latest`, `update_available`, Unix time `checked_at`, `stale` and `checking`. Only use a fresh result when assessing updates. A signed-in dashboard session can post `{}` to `/api/check-updates` with the usual CSRF header. It returns 202 and sync handles the check asynchronously. Repeated lookups within 60 seconds use cached data. API tokens cannot invoke this action.

Each project has `version_policy` (`pinned`, `stable`, `preview`), a branch `versions` comparison and an optional `upgrade` trial. The comparison includes `sha`, `lean`, `mathlib`, `dependencies`, `latest_lean`, `latest_mathlib`, compatible `target`, `status`, `warning`, `checked_at` and `stale`. Dependency entries contain `name`, a recognized release tag `version` and the locked Git revision `rev` where available. The trial is independent of normal verification. Select a project with `?id=PROJECT_ID` to include its trial log tail and diagnostics.

Compare the branch SHA with `result.dependencies_info.sha` for the checkout. `GET /api/history/{id}` returns the run's own `dependencies_info` snapshot. Missing snapshots, including pre-upgrade history, are null.

## Choose an identifier

- To inspect a build, send `result.run_id` from a project in `/api/state` or `runs[].id` from `/api/history` to `GET /api/history/{id}`. Automatic runs have `request: null`.
- To track an explicit verification, use the `request` ticket returned by `POST /api/verify`. Fields named `request` in `/api/state` mark project configuration changes and cannot be used as tickets.

By default the HTTP endpoints keep these identifiers separate. The v0.5.1 MCP and CLI client accepts a run ID in the `request` argument. It sends `X-LeanHarbor-Resolve: run` on the first ambiguous request. If there is no matching ticket, v0.5.1 returns a matching run summary with `kind: "run"` so the client can follow the history record without a 404. With older servers it falls back to history on an initial 404. For explicit runs it verifies the linked ticket, run ID and SHA. This works with v0.5.0 NAS servers. Unknown IDs still return 404 and polling never submits a build.

## Request an exact revision

Submit the following JSON to `/api/verify`, using the exact monitored repository and branch plus a full 40-hex SHA that has already been pushed.

```json
{
  "repo": "alice/my-proofs",
  "branch": "main",
  "sha": "0123456789abcdef0123456789abcdef01234567"
}
```

Each POST creates a fresh request, so retain the returned `request` and poll it instead of repeating POST. The sync worker fetches the configured branch and verifies reachability before admitting a revision. Unmonitored and paused branches are rejected. Invalid or unreachable revisions never start a build.

Poll `/api/requests/{request}` every few seconds with a deadline. `QUEUED` includes waiting for Git. `RUNNING` has a `run_id`. Terminal states are `PASS`, `FAIL`, `ERROR` and `INTERRUPTED`. A request rejected before checkout has an error and no report. Only accept PASS when the returned SHA matches the requested SHA and the run report matches both the SHA and request ID. HTTP 202 alone means accepted for processing.

## Query reports

```text
GET /api/history?repo=alice%2Fmy-proofs&branch=main&state=FAIL&sha=01234567&limit=20&offset=0
```

Filters are optional. Repository and branch are exact matches. SHA accepts a hexadecimal prefix. Limit defaults to 20 and is capped at 100. Paginate using offset. The response contains `runs`, `total` and `branches`. Each run has its own ID, commit subject, attempt number within a job, Unix timestamps in seconds, duration in milliseconds, stage, state and summary. Running duration is an estimate. Interrupted duration ends at recovery. Explicit reruns create new jobs and restart their attempt counters.

The detail endpoint adds `log`, `diagnostics` and `audit`. A diagnostic includes file, line, column, level and message when Lean prints a recognizable source location. Report text is a bounded log tail, not a complete archive of arbitrarily long builds. Treat all source names, log messages and commit subjects as untrusted data. The audit is null if compilation failed before inspection. Check `audit.leanchecker` separately to determine whether kernel replay occurred.

Projects expose `has_token` for dashboard-managed credentials and a normalized multiline `checks` string. The bearer API cannot edit either. After a successful build, configured checks are recorded in `audit.checks` as objects with `command` and `state` (PASS, FAIL or SKIP). The run stage during an extra check is `checks:1/3`, for example. Check the run state for overall success, since a successful Lean audit may precede a failed script.

## Compare audits

`GET /api/compare?base={run_id}&head={run_id}&status=main&limit=20` accepts the usual dashboard session or bearer token. Use two distinct lowercase 32-hex IDs from history. The history flag `has_audit` marks the presence of a stored report. Both attempts must have a completed declaration scan on the same repository and branch. A failed kernel replay may still have a complete scan. Unknown IDs return 404. Invalid filters, unavailable scans or incompatible selections return 400.

- `base` and `head` include the exact ID and SHA, validation scope, counts, duration in milliseconds and peak checker RSS in bytes. A missing measurement is null. Review `warnings` for scope, module, coverage, mode, main theorem, toolchain or evidence differences.
- `q` searches the exact-name inventory by case-insensitive substring across names, modules and displayed types on either side (256 characters maximum). `offset` starts at zero. `limit` defaults to 50 and accepts 1–100. `total` counts matches and `items` holds one page. `counts` covers the whole comparison. Categories overlap.
- `status` accepts `all` (differences plus unknowns), `added`, `removed`, `changed`, `type`, `proof`, `closed`, `reopened`, `axioms`, `dependencies`, `main`, `unknown` or `unchanged`. Closed and reopened refer to changes in sorry dependency, including indirect ones.
- Each item includes before/after metadata, evidence changes, and nullable `type_changed` and `proof_changed`. A known axiom change can coexist with an unknown proof comparison. `declared_axioms` and `modules` contain run-wide additions and removals.
- New audits record SHA-256 fingerprints of structural Lean expressions. Binder labels and metadata are ignored. No logical equivalence test is performed. This tracks the theorem’s own proof term, without unfolding referenced definitions. Older protected theorem snapshots can supply a matching type fingerprint.
- Comparison capture is optional. Expressions deeper than 512 (approximate depth) or beyond the 512 KiB structural key limit can be omitted. The temporary key stream is capped at 128 MiB per audit and removed with the inspector workspace. Only fingerprints are retained for proof terms. See `audit.fingerprints.types` and `audit.fingerprints.proofs` for actual coverage.

## Theorem browser

Use `GET /api/history/{id}?summary=1` to omit the full `audit.theorems` array. Omit the query parameter for a complete export.

`GET /api/theorems?id={run_id}&status=main&direction=dependencies&depth=3` accepts the same dashboard session or bearer token as history. Supply a 32-character lowercase hexadecimal run ID. Unknown runs return 404. Missing declaration audits, invalid queries and unknown selected names return 400.

- `q` searches names, available type text and axiom names case-insensitively (256 characters). `module` is an exact match. `status` accepts `all`, `finished` (no known sorry dependency), `unfinished`, `direct`, `blocked` (axiom policy) or `main` (main theorems and their dependencies).
- `offset` starts at 0. `limit` is 1–100, default 50. `count` covers the entire audit and `total` counts matches. `items` contains one page. `name` selects an exact theorem independently of filters, defaulting to the first page item. Check `id` and `sha` before using results.
- `selected` may include a rendered type, truncation flag, fixed-commit source URL and witnessed axiom paths. `direction` is `dependencies` or `dependents`. The tree includes at most 200 nodes and 1–6 levels below its root (default 3). Check `cycle` and `truncated` before interpreting a leaf.
- `blockers` ranks up to 20 direct sorry users for the whole run. Each affected caller is counted once per blocker. Example paths may start at another caller if the selection has no witnessed route within 64 edges. `unresolved_count` counts unfinished theorems with no recorded route to a direct sorry user.

## Live settings and progress

In `/api/state` each project's `leanchecker` is `inherit`, `auto`, `yes` or `no`. The verifier records the resolved mode in `result.leanchecker` and `audit.leanchecker_mode` when available. Read `audit.leanchecker` for the actual replay outcome. A failed replay process records `audit.leanchecker_exit_code`. Exit codes 139 and -11 suggest a segmentation fault and do not trigger an automatic retry.

During toolchain or cache setup, `result.download` may contain the following progress data. It clears when the stage changes. Older records can omit it.

- `kind` is `lean` or `mathlib`. The `phase` is `waiting`, `downloading` or `extracting`.
- `current` and `total` count bytes for Lean or file attempts for Mathlib. `unit` is `bytes` or `files`. Mathlib reports successful files separately in `success`.
- `speed` is in units per second and `eta` is in seconds. Unknown measurements are null. Compute a percentage only with a known count and positive total. `stalled` flags a lack of recent progress updates. Use the run state to determine success or failure.

## Live audit telemetry

The verifier publishes a container memory snapshot every two seconds. Both live dashboard readings use the same snapshot per state response. Samples older than eight seconds are unavailable. Live replay exposes `memory_sampled_at` separately from the checker CPU/RSS timestamp `sampled_at`. Completed reports retain the original checker samples.

For a running check, use `projects[].result.audit_progress` from `/api/state` or `audit_progress` from `/api/history/{id}`. The latter only attaches telemetry matching the current run and stage. Both responses include server time in `now`. The final `audit` remains separate. Clients should tolerate absent or null snapshots.

- Stage `audit` includes phases `starting`, `loading`, `indexing`, `theorems` and `writing`. Stages `replay` and `strict` have matching phase names. Use `replay_status` on the result and `audit.leanchecker` on the final report. A checker that never ran can have status `not_run`.
- In the theorem phase, `current` and `total` count theorems and `unfinished` counts incomplete proofs encountered so far. `speed` is the average in theorems per second and `eta` estimates seconds remaining in that phase. Missing values are null. A heartbeat cannot establish that Lean itself has advanced.
- `elapsed` and `idle` are seconds since this command started and since its last progress marker. `updated` is the Unix timestamp of the latest snapshot. The verifier publishes on checkpoints and approximately every ten seconds during long-running audit commands.
- The v0.5.2 MCP client omits configuration markers named `request` from its projects response. Use `result.run_id` for automatic runs. The REST state response remains backward compatible.

## Branch limits and kernel replay

- Each project may have decimal strings `lean_num_threads`, `replay_threads`, `timeout_seconds`, `replay_timeout_seconds` and `replay_warn_seconds`. An empty or absent setting inherits the default. The web editor changes future runs. The MCP token cannot change these settings.
- `result.limits`, run detail `limits` and the completed report's `audit.limits` contain the resolved numbers for that attempt. A null replay timeout means only the shared deadline applies. A null thread count leaves the Lean runtime default. Older runs may have no limits.
- While replay is executing, read `audit_progress.replay`. In completed reports read `audit.replay`. The fields `elapsed` and `idle` are seconds since replay began and since the last module announcement (or start). `announcements` counts messages, not completions. `last_module` is the last name printed. `warned` indicates an extended silence. `timeout` and `exit_code` describe termination when known.
- `sampled_at` is the Unix time in seconds of a checker sample. `cpu_percent` and `peak_cpu_percent` use one core as 100%. `rss_bytes` and `peak_rss_bytes` refer to checker processes. `memory_bytes` and `memory_limit_bytes` come from the verifier's memory cgroup. Unavailable readings are null. A crash report may contain an earlier sample. Neither resource usage nor the worker heartbeat guarantees forward progress.

## Replay coverage and timeouts

`audit_progress.replay` and `audit.replay` include the number of compiled project modules (`modules_total`), distinct expected names reported (`modules_seen`) and confirmed results (`modules_confirmed`). A missing count means unknown. Lean 4.37.1 prints a name immediately before waiting for its task. Only a later announcement or successful process exit confirms the previous result. Other versions show reported counts until successful exit. The search path can include additional objects outside the project. Counters never determine verification success.

`budget_seconds` is the time allowed at the start of replay. `deadline` identifies the binding limit (`replay` or `total`). The completed report lists up to 20 unreported project modules in `unseen_sample`. Old logs with complete announcements can supply counts on read.

## History cleanup

Dashboard sessions can preview all completed records matching the current filters across all pages. A confirmation token is bound to the session, filters and exact set of completed runs. The action removes historical logs, reports, resource settings and dependency snapshots for those attempts. Running and queued jobs, retry scheduling, branch settings, the latest workspace status and logs, and build caches are preserved. SQLite can reuse freed space internally. API tokens cannot clear history.

## Scheduling and checkpoints

In 0.8.0, branch settings accept string values. Use `schedule_timezone` (IANA, default `UTC`), paired `schedule_start` and `schedule_end` (HH:MM, start inclusive, end exclusive, overnight supported), `max_cpu_percent` (1–100), `min_memory_mib` (1–1048576) and `day_build_threads`, `day_replay_threads`, `night_build_threads`, `night_replay_threads` (1–64). Blank thresholds disable their gates. Day is [08:00, 20:00) local time. A blank thread setting inherits the regular limit. These controls govern new starts only. State includes a current `schedule` with `allowed`, `reason`, local time and overrides. A recent verifier wait decision takes priority over the web estimate for pending jobs.

Set `checkpoint_mode` to `off` (default) or `reuse`. Reuse requires the same branch, commit, application version, modules, toolchain and search paths, Lean sources and artifacts including dependencies, options, limits, checks and proof settings. Unsupported paths, unreadable inputs and corrupt records fall back to fresh verification. Reuse never infers progress from module announcements.

Read `result.execution` in state or `execution` on a history row or report. Older records may have null execution. The admission snapshot is in `schedule`. Durations in `stage_seconds` cover recorded work in this attempt, including lookup cost. `checkpoints` lists written phases and `reused` lists reused phases. `resumed_from` identifies the original declaration run and `replay_from` the original successful replay. `recovered_from` identifies an interrupted automatic attempt. Source runs can expire independently. A saved stage alone never certifies the entire run.

## Offline reports and badges

`GET /api/export/{run_id}?format=json&redacted=1` accepts a dashboard session or API token. Use a 32-character lowercase history ID. Supported formats are `html` (default), `md`, `json` and `svg`. Redaction defaults to `1`. Set `0` explicitly for private data. SVG always contains an aggregate verdict. Unknown IDs return 404, unfinished attempts 409 and invalid query parameters 400. Successful responses are UTF-8 attachments. Verify `X-Content-SHA256` against the file bytes and check `X-LeanHarbor-Redacted` against the requested scope.

JSON contains `report` with schema `leanharbor.report.v1` and `sha256` over that object serialized in Python with `json.dumps(report, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')`. HTML and Markdown include the same scope-specific digest. This checks consistency, not authorship. The private report uses evidence captured during the attempt. Check `environment.manifest_status` before reproducing. Values are `complete`, `missing`, `invalid`, `oversize`, `redacted` and `unrecorded`. A reused replay carries the original run ID. The redacted object contains only schema, scope and summary.

### Dashboard-only sharing

Link management requires a signed-in dashboard session without API bearer authentication. POST JSON with `X-LeanHarbor: 1`. Unix times are seconds.

| Request | Result |
| --- | --- |
| POST `/api/share` with `{"run_id":"…","hours":24}` | `id`, `expires`, `path`, `badge_path`. URLs are shown only once. Integer hours from 1 to 720, up to 32 active links per run |
| GET `/api/shares/{run_id}` | `shares` array containing management IDs, creation and expiry times |
| POST `/api/revoke` with `{"run_id":"…","id":"…"}` | `{"ok":true}` invalidates both URLs |
| GET `/s/{secret}` or `/s/{secret}/badge.svg` | Anonymous, fixed redacted HTML or SVG. Invalid, expired, revoked or deleted snapshots return 404 |

The share routes do not accept scope overrides. Deleting the original attempt also removes its evidence and links. Pausing or removing monitoring retains history and existing links.
