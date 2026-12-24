# LeanHarbor

[简体中文 · 群晖安装指南](README.zh-CN.md) · [Configuration](#configuration) · [Security](SECURITY.md) · [Apache-2.0](LICENSE)

LeanHarbor watches one trusted GitHub branch and builds its latest Lean 4 project on your own x86-64 Linux machine or NAS. It works behind a home router with no inbound ports, webhooks or GitHub Actions runner.

```text
GitHub branch  ←  sync  →  local Git mirror  →  verify  →  logs + JSON status
                  │                             │
             read-only token              Elan + Lake cache
              (optional)                   (persistent)
```

## Quick start

Use Docker Engine and Docker Compose v2. The **target repository** must contain a root `lean-toolchain` and `lakefile.toml` or `lakefile.lean`. Pin the toolchain and commit `lake-manifest.json` for reproducible dependencies.

```sh
git clone https://github.com/MoeTwT/LeanHarbor.git
cd LeanHarbor
cp .env.example .env
```

Set `REPO` and `BRANCH` in `.env` to your **proof project**, for example `REPO=alice/my-proofs` and `BRANCH=main`. For a private repository, see [credentials](SECURITY.md) first.

```sh
docker compose up -d --build
docker compose logs -f sync verify
```

The first run downloads the image, Lean toolchain and project dependencies. After a successful build, the `SYNC` and `PASS` lines should show the same full commit SHA. Compare it with the branch on GitHub.

```sh
docker compose exec -T verify python3 /opt/harbor.py status
```

This prints JSON and exits with code 0 only for `PASS` at the latest successfully polled SHA. The top-level state is `WAIT`, `PENDING`, `RUNNING`, `PASS`, `FAIL`, `ERROR` (sync failed) or `STALE` (no fresh sync for two polling intervals). The nested result can belong to an older commit. Timestamps are Unix seconds. There is no web UI or GitHub status write-back.

## Configuration

Change `.env` and run `docker compose up -d` to apply the new settings.

| Variable | Default | Meaning |
| --- | --- | --- |
| REPO | required | GitHub.com owner/repository, without URL or .git |
| BRANCH | main | Exact branch name |
| POLL_SECONDS | 300 | Seconds between fetches, minimum 60 |
| STRICT | yes | Fail on all Lake build warnings, including reported uses of sorry |
| MATHLIB_CACHE | auto | Run `lake exe cache get` when mathlib is in the manifest and dependency settings change. Use yes to force detection or no to skip |
| TARGETS | empty | Space-separated Lake targets. If empty, check for default targets via `lake check-build` |
| TIMEOUT_SECONDS | 7200 | Combined deadline for Lean and Lake after checkout |

- The verifier checks the mirror every 15 seconds. Intermediate pushes may be skipped. Failures retry after five minutes, up to three attempts per SHA. Restart the verifier to run the current tip again with `docker compose restart verify`.
- The verifier defaults to 2 CPUs, 8 GiB RAM and 2 Lean threads. Sync is capped at 0.5 CPU and 512 MiB. Adjust these in [docker-compose.yml](docker-compose.yml). Check free space before downloading mathlib.
- Named volumes keep Git, toolchains, dependencies and incremental builds across restarts. Use `docker compose down` to stop and keep volumes. Removing volumes deletes cached data.
- Only public dependencies are supported. Submodules, Git LFS and monorepo subdirectories need additional setup.

## What PASS means

By default, `lake --wfail build` succeeded for the selected targets. Ensure the root modules import all proofs you expect to check. A passing build cannot rule out hidden warnings, new axioms or omitted modules. Review critical theorems with `#print axioms`. LeanHarbor is intended for trusted code. Read the [security model](SECURITY.md) before deploying.

Before retiring an existing workflow, compare targets and any additional tests or lint commands. Try one failing proof and one fix on a trusted test branch. Check branch protection rules for required CI checks. LeanHarbor does not run other workflows or provide PR merge checks.

## Development

Python 3.11+ and Git are enough for the offline tests. The optional integration test uses Elan with Lean 4.19.0 and exercises correct, unfinished, invalid and repaired proofs. The failed Lean builds in that test are expected.

```sh
python3 -m unittest discover -s tests -v
TEST_LEAN=1 python3 -m unittest discover -s tests -v
docker compose config -q
```
