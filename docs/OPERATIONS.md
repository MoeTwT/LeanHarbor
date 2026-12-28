# LeanHarbor 1.1.4 operations · 部署与维护

[English](#english) · [简体中文](#中文) · [HTTP API](API.md) · [OpenAPI](openapi.json) · [MCP](CODEX.md)

## English

### Choose a deployment

Use one Compose project per trust domain on x86-64 Linux. Only monitor trusted repositories. Lean code, Lake files and custom checks can execute programs and access other checkouts in the same deployment. Keep the dashboard private. Read the [security model](../SECURITY.md) before entering credentials.

- **Published image** — Use [compose.synology.yaml](../compose.synology.yaml) and an untracked `.env` in the same directory. For a new install copy [.env.example](../.env.example) to `.env`, restrict its permissions and set a unique random `WEB_PASSWORD` of at least 12 characters. Leave `REPO=OWNER/REPO` until you sign in. For a first install, run the following commands from that directory.
- **Source build** — Follow [Quick start](../README.md#quick-start) instead. The source Compose file uses `build: .`. Pulling a published image alone cannot update a local source build.

```sh
docker compose -f compose.synology.yaml config --quiet
docker compose -f compose.synology.yaml pull
docker compose -f compose.synology.yaml up -d
docker compose -f compose.synology.yaml ps
```

The default bind is `127.0.0.1:8787`. To use this bind from another computer with SSH access, run `ssh -N -L 18787:127.0.0.1:8787 user@nas` there and open [the forwarded dashboard](http://127.0.0.1:18787). Adjust the host and port if needed. A trusted HTTPS reverse proxy is another option. Plain LAN HTTP exposes passwords, tokens and logs. Do not forward the dashboard port to the public internet.

### Upgrade and restore

1. Record the Compose project name, file and directory, current image tag or source commit, actual volume names, bind mounts, branch settings and a known historical run ID. Record custom limits and roles. The sample verify limit is 8 GiB. Preserve any intentional override. Use the same project name with every command, adding `-p PROJECT` if it was set explicitly.
2. Wait for active verification to finish. Stop all three services together, for example `docker compose -f compose.synology.yaml stop`. For a source build use `docker compose stop`. Avoid `down -v` and volume pruning.
3. With writers stopped, take a consistent protected backup of the Compose file, `.env`, any legacy token directory and **all six volumes** below. Include the entire journal directory. Preserve numeric owners, permissions and ACLs. A NAS project folder backup alone may omit Docker-managed volumes. Inspect the mounted volumes in Container Manager or with `docker inspect --format '{{json .Mounts}}' CONTAINER`. Verify the backup can be read before proceeding.
4. Merge updated settings into the existing project. For published images, set the common image to `lolipix/leanharbor:1.1.4` and run the commands above. For source builds, update the checkout to the matching version, run `docker compose config --quiet` and `docker compose up -d --build`. On DSM apply the updated project YAML and recreate web, sync and verify together. A restart alone retains the old container environment and resource limits.
5. Run the acceptance checks below. For rollback, stop all services and retain a separate copy of the failed state. Restore the matching old configuration, image or source and pre-upgrade volume set while services are stopped. Start the previous deployment under its original project name. A restore loses newer runs and can reactivate previously valid links or credentials. Recheck revocations before restoring network access. Never run two deployments against the same writable volumes.

| Volume | Contents |
| --- | --- |
| `journal` | SQLite queue, history, evidence and share records |
| `registry` | Monitored branches, schedules, proof baselines and operator requests |
| `credentials` | Plaintext GitHub tokens. Only web writes and sync reads |
| `mirror` | Git objects, queued revision references and sync metadata |
| `work` | Checkouts, Lean toolchains, build caches and phase checkpoints |
| `reports` | Current logs, status, trial results and verifier samples |

**From 0.9.0** — The journal stays at schema 7. Existing `/api/` machine routes remain available. For new clients use `/api/v1/`. Upgrade the registered client in place and restart its host. The client defaults to automatic API selection.

**From earlier versions** — Opening an older supported journal adds missing tables and fields. Never edit `PRAGMA user_version` manually. Missing historical settings, replay evidence and manifests remain unknown. Keep any existing read-only sync mount at `/run/leanharbor` until branch tokens have been migrated. If no registry exists, web initializes it from the initial environment when a valid password or API token is configured. An existing registry, including an empty one, takes precedence over `REPO` and `BRANCH`. Use the dashboard to edit saved branches.

### Project cache

The supplied Compose files mount the Docker named volume `work` at `/data` in `verify` (`work:/data`). Docker determines the host location. Check the container’s mounts for the actual volume name and location. Stopping containers or clearing history leaves the cache intact.

Sign in, select the repository and branch, and open **Cache** at the top right of the details to scan disk usage. **Rescan** refreshes the estimate. Wait for verification to finish, choose a scope and check the branch before selecting **Confirm cleanup**.

| Scope | Across all target sets on this branch |
| --- | --- |
| **Clear build outputs** | Delete only each checkout’s root `.lake/build` |
| **Clear all project cache** | Delete all checkouts for this branch, including dependencies and build outputs of in-repository packages |

Both keep shared toolchains, Git mirrors, reports, history, credentials and all other branches and projects. Snapshots and shared disk blocks can affect the space reclaimed. The `verify` service handles scans and cleanup in the background using existing mounts. Upgrade web, sync and verify together. Mixed versions are unsupported. The machine API and MCP cannot delete caches.

### Acceptance and troubleshooting

- Confirm that all three services are running the expected version, the previous branches and history are visible, and the dashboard reports the intended verifier memory limit. Match a completed attempt to its full SHA, mode and targets. Check replay status and coverage separately. A quick build does not check declarations.
- With machine access enabled, call `GET /api/v1/capabilities` using the separate API bearer, and check `api_version` is `"1"`. With the configured client run `python3 leanharbor_client.py capabilities`, `python3 leanharbor_client.py about` and `python3 leanharbor_client.py projects`. Keep the origin free of an API suffix. To test a write, use a trusted test branch and one exact SHA. Retain the request ID and poll it. A timeout alone does not justify another POST.
- Export an existing terminal record with redaction enabled. If sharing is needed, create a short-lived link, test in a signed-out session and revoke it. Both the report and badge should return 404 afterwards. Never paste link secrets into logs or issues.

| Symptom | Check first |
| --- | --- |
| Dashboard unreachable or empty | Check bind address, host port, proxy, firewall, project name and registry mount. A locked dashboard requires a valid web password |
| API unavailable | Check the origin, proxy path, independent API token of at least 32 characters and web recreation. An older server may lack v1 |
| Sync error or stale SHA | Inspect sync logs, exact branch spelling, token scope and expiry, DNS, storage and GitHub access |
| Queue delayed | Check pause, manual policy, active job, schedule time zone, available host RAM and CPU samples. Sync can continue outside the start window |
| Wrong effective limits | Compare saved branch overrides, start-time thread settings and the verify container limits. Check actual memory in the dashboard after recreation |
| Replay silent, failed or timed out | Compare heartbeat, last new module, CPU, container limit and timeout. Exit 139 alone cannot establish OOM. Inspect host OOM events and recorded Lean version before retrying |
| Disk pressure | Check each volume and [scan the project cache](#project-cache). History cleanup deletes selected reports and links but leaves build caches in place |

## 中文

### 新装与连接

在 x86-64 Linux 或群晖上为每个信任范围使用独立项目。只添加可信仓库。证明、Lake 配置和自定义脚本可执行程序，也能访问同一部署中的其他工作目录。先阅读[安全说明](../SECURITY.md)。

使用已发布镜像时，将[群晖 Compose 文件](../compose.synology.yaml)与由[示例](../.env.example)复制的 `.env` 放在同一受限目录内。新装请设置至少 12 位随机 `WEB_PASSWORD`，保留 `REPO=OWNER/REPO`，登录后再添加仓库。在 Container Manager 中用该文件创建项目，或在项目目录执行本文开头的四条 Compose 命令。源码构建请按[群晖安装指南](../README.zh-CN.md#在-dsm-上安装)操作。

默认绑定 `127.0.0.1:8787`。如果 NAS 已启用 SSH，可在电脑上执行 `ssh -N -L 18787:127.0.0.1:8787 user@nas`，将用户名和主机替换为实际值，再打开[本地转发地址](http://127.0.0.1:18787)。也可以使用可信 HTTPS 反向代理。局域网 HTTP 会明文传输凭据和日志，请勿直接向公网开放面板。

### 升级、备份与回退

1. 记录原项目名、目录、镜像版本或源码提交、实际卷名、挂载、分支设置、历史运行 ID 和资源上限。示例的 verify 上限为 8 GiB，升级时保留自己的设置。命令行指定过项目名时，后续命令继续使用相同的 `-p PROJECT`。
2. 等当前验证结束，在 Container Manager 停止整个项目，或执行 `docker compose -f compose.synology.yaml stop`。源码项目用 `docker compose stop`。不要使用 `down -v` 或清理数据卷。
3. 停机期间一起备份 Compose、`.env`、旧版令牌目录和六个卷。包括 `journal` 的完整 SQLite 目录、`registry` 的分支和基线、`credentials` 的明文令牌、`mirror` 的 Git 镜像、`work` 的工具链及缓存、`reports` 的当前日志和状态。只备份项目文件夹可能遗漏命名卷。请核对容器挂载，保留数字属主、权限和 ACL，限制备份访问并确认可读取。
4. 保留原项目名和卷。预构建部署将共用镜像改为 `lolipix/leanharbor:1.1.4`，拉取镜像并重新创建 web、sync、verify。源码部署更新源码后执行 `docker compose config --quiet` 和 `docker compose up -d --build`。仅重启容器不会应用新的环境变量或内存上限。
5. 验收失败时，先停止三个服务并另存现场，再恢复升级前的镜像或源码、配置和同一时间点的所有卷。使用原项目名启动旧版，禁止两个项目共用同一套可写卷。还原会丢失备份之后的数据，也可能恢复先前撤销的分享或凭据。重新开放访问前先复查。

**从 0.9.0 升级**　数据库仍为架构 7。旧版 `/api/` 机器接口继续保留，新接入建议使用 `/api/v1/`。原路径替换 MCP 客户端并重启宿主，默认自动选择接口版本。

**从更早版本升级**　打开受支持的旧数据库时自动补齐缺失的表和字段，无需手改版本号。历史记录缺失的证据仍为未知。旧共享令牌迁移完成前，保留 sync 对 `/run/leanharbor` 的只读挂载。注册表尚不存在时，web 在配置有效密码或 API 令牌后根据初始环境创建清单。已有清单即使为空也优先于 `REPO` 和 `BRANCH`。用面板编辑已有分支。

### 项目缓存

随附的 Compose 文件将 Docker 命名卷 `work` 挂载到 `verify` 容器的 `/data`（`work:/data`）。宿主机上的存放位置由 Docker 决定，可在容器挂载信息中核对实际卷名和位置。停止容器或清空历史都不会清理缓存。

登录面板，在工作台选中仓库和分支，点击详情右上角的 **缓存** 即可扫描磁盘占用。点 **重新扫描** 可刷新估算值。验证期间无法清理。等验证结束后，选择范围，核对分支，再点 **确认清理**。

| 范围 | 对当前仓库和分支的所有构建目标组合生效 |
| --- | --- |
| **清理编译产物** | 只删除每个工作副本根目录下的 `.lake/build` |
| **清理全部项目缓存** | 删除该分支的全部工作副本，包括依赖和仓库内置包的编译产物 |

两种操作都保留共享工具链、Git 镜像、报告、历史、凭据以及其他分支和项目的数据。快照和共享磁盘块等因素会影响实际释放的空间。扫描和清理由 `verify` 容器在后台执行，无需新增挂载。请同时升级 web、sync 和 verify，不支持混用新旧版本。机器 API 和 MCP 均不能删除缓存。

### 验收与排查

- 确认三个服务均已更新，原有分支和历史记录可读，验证容器内存上限正确。核对完整 SHA、验证模式、构建目标、声明覆盖率和内核复检状态。快速构建通过不代表声明已检查。
- 已启用机器访问时，使用独立 API 令牌读取 `GET /api/v1/capabilities`，确认 `api_version` 为字符串 `"1"`。已配置的客户端可执行 `python3 leanharbor_client.py capabilities`、`python3 leanharbor_client.py about` 和 `python3 leanharbor_client.py projects`。服务地址不要添加 API 路径。测试写入时只在可信测试分支提交一次验证请求，保存请求号继续查询，超时后不要自动重复提交。
- 导出脱敏报告。需要分享时，在未登录窗口打开短期测试链接，再撤销并确认报告和徽章都返回 404。不要向他人发送含密钥的调试日志。

| 现象 | 先检查 |
| --- | --- |
| 面板无法连接或清单为空 | 绑定地址、端口、反向代理、防火墙、原项目名和 registry 挂载。面板锁定时检查密码 |
| API 不可用 | 服务根地址、代理路径、至少 32 位独立令牌和 web 是否已重建。旧服务可能没有 v1 |
| 同步错误或提交过旧 | sync 日志、分支大小写、令牌权限和有效期、DNS、磁盘与 GitHub 连通性 |
| 一直排队 | 暂停状态、手动策略、当前任务、调度时区、主机可用内存与 CPU 采样。窗口外仍能同步 |
| 限制未生效 | 分支覆盖值、启动时段线程数及 verify 容器限制。重建后检查面板实测上限 |
| 复检长时间没有输出、崩溃或超时 | 对照心跳、上次模块输出、CPU、容器上限和时限。仅凭 139 无法判定内存耗尽，检查宿主机 OOM 事件和 Lean 版本 |
| 空间不足 | 核对各卷所在文件系统，按需[扫描项目缓存](#项目缓存)。清理历史会删除所选报告和链接，构建缓存仍然保留 |
