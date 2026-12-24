# LeanHarbor 群晖安装指南

[本地 Codex 接入](docs/CODEX.md) · [English](README.md) · [安全说明](SECURITY.md) · [Apache-2.0](LICENSE)

在自己的 NAS 上自动验证多个 GitHub 仓库的 Lean 4 证明。v0.4 通过中文面板查看逐提交验证历史、错误位置和定理依赖，也可以让同一局域网的 Codex 按 SHA 请求验证并获取报告。适用于 x86-64 Linux 和装有 Container Manager 的群晖，无需公网端口、域名、Webhook 或 GitHub Actions。

![两个示例仓库的验证结果及证明错误](docs/dashboard.png)

## 安装前

- 每个 **证明仓库** 的根目录应有 `lean-toolchain` 和 `lakefile.toml` 或 `lakefile.lean`。建议固定工具链版本并提交 `lake-manifest.json`。不要把 LeanHarbor 自身填成证明项目。
- NAS 需要能访问 Docker Hub、Debian 软件源、GitHub、Lean 下载站和项目依赖。使用 Mathlib 建议预留数十 GB 磁盘空间，优先使用 SSD。
- 只监控可信的分支和依赖。Lake 配置和 Lean 代码可以运行程序并访问网络。每个项目的工作目录不同，但共享验证容器和数据卷，能访问其他项目的源码。不要直接运行陌生人的 PR，也不要挂载 NAS 资料目录或 Docker 套接字。

## 在 DSM 上安装

1. 在套件中心安装 **Container Manager**。从 GitHub [下载源码 ZIP](https://github.com/MoeTwT/LeanHarbor/archive/refs/heads/main.zip)，用 File Station 解压到受限目录。找到同时包含 `docker-compose.yml`、`Dockerfile`、`web` 和 `secrets` 的那一层。
2. 在同一层把 `.env.example` 复制为 `.env`。填写下列配置，第一行等号后面填入自己的随机密码，第二行换成 NAS 的实际局域网 IPv4 地址。初次安装可以保留 `REPO=OWNER/REPO`，登录面板后再添加证明项目。

```dotenv
WEB_PASSWORD=
WEB_BIND=192.168.1.20
WEB_PORT=8787
API_TOKEN=
LEANCHECKER=auto
```

3. 密码至少 12 个字符，建议用密码管理器生成 24 位以上的随机字母和数字。留空或过短时面板会锁定。接入 Codex 还需另设 API_TOKEN，推荐使用密码管理器生成 64 位随机十六进制值，不要与面板密码或 GitHub 令牌混用。不要把密码提交到 Git。公开仓库无需 GitHub 令牌，私有仓库请先按下文配置。
4. 打开 **Container Manager → 项目 → 新增**，名称填 `leanharbor`，路径选步骤 1 中的目录，使用已有的 Compose 文件。构建并启动项目，无需设置 Web Station。
5. 在局域网浏览器访问 `http://NAS局域网IP:8787`，例如 `http://192.168.1.20:8787`。默认的 127.0.0.1 只能从 NAS 本机访问。HTTP 没有传输加密，仅在可信网络上使用。建议通过 HTTPS 反向代理访问，切勿将端口直接转发到公网。

### 同一局域网的 Codex

先在面板添加可信的证明仓库与分支，再在运行 Codex 的电脑上将 `leanharbor_client.py` 放在固定目录中。确认本机有 Python 3.11+ 和 Codex CLI。进入客户端所在目录，macOS 或 Linux 执行 `python3 leanharbor_client.py setup`，Windows 执行 `py -3 .\leanharbor_client.py setup`。输入 NAS 的局域网地址和隐藏的 API_TOKEN。注册完成后新开 Codex 会话。

可以先告诉 Codex “调用 leanharbor_projects，验证仓库的当前已推送提交。核对 SHA 并给出错误位置和审计结果。” 具体的 MCP 配置、故障排查和自动修复后复验约定见[接入手册](docs/CODEX.md)。只有授权 Codex 修改并推送代码后才能进行修复闭环。服务本身没有 GitHub 写权限。

### 从旧版升级

保留原来的项目名、卷、`.env` 和 `secrets` 下的令牌文件。将新版代码和 Compose 文件放入原项目目录，按上面示例补全原 `.env`。如果曾直接修改旧版 YAML，请把原有仓库及分支设置复制到 `.env`。重新构建并创建 web、sync 和 verify 容器。命令行可执行 `docker compose up -d --build`。保留原数据卷。首次升级会补齐 Git 镜像的历史对象，可能花费较长时间。新版会验证每个分支的当前提交，不会追溯重建旧版未保存的运行记录。

面板首次解锁时会导入原有 REPO、BRANCH 及验证设置，随后以 registry 卷内的配置为准。请在面板中增删仓库，后续修改 .env 中的 REPO 不会重置清单。未启用面板时，后台仍使用已有清单，若清单尚未创建则沿用旧版单仓库配置。

### 管理仓库

1. 点击 **添加仓库**，输入 GitHub 地址或 `alice/my-proofs`、分支和轮询间隔。可以给同一仓库添加多个不同分支。每个分支可以独立设置构建目标、严格模式和缓存策略。
2. 点击仓库条目查看当前提交、同步时间、验证阶段、耗时和日志。页面每 2 秒更新一次。当 Lake 输出任务数时显示当前计数。选择 **仅错误** 可筛选错误、警告和附近几行。关闭 **跟随** 后可向上查看日志。
3. **立即验证** 会请求重新同步并验证，即使提交号没变也会重新运行。暂停或移除只阻止后续调度，已启动的任务会继续完成。在右上角的调节按钮中可以编辑或移除仓库。移除不会删除 GitHub 仓库或本地缓存。
4. 复制按钮复制当前筛选后的内容，下载按钮导出面板收到的日志。实时窗口展示末尾 128 KiB，点击「查看历史」可查阅该仓库和分支的独立记录。CPU 和内存数据来自容器可见的 Linux 系统计数，磁盘指报告卷所在文件系统。

### 验证历史与审计

![按仓库、分支、提交和结果查询验证历史](docs/history.png)

- 顶部「验证历史」可以按仓库、分支、SHA 前缀和结果组合筛选。每次尝试有单独的运行 ID、提交标题、完整 SHA、开始和结束时间、耗时及错误摘要。点开一条记录可以查看日志、问题定位、证明审计，或导出 JSON。重复运行同一提交不会覆盖原有报告。
- 首次监控只检查当前提交。普通快进推送会把两次轮询间新增的可达提交全部排队。若强制推送改写历史，只自动加入新的分支头。两次轮询之间已被删除且不再可达的提交不会被发现。Codex 可以优先请求指定的完整 SHA，NAS 重新拉取后会检查它是否属于该分支。
- 构建成功后，Lean 读取标准 Lake 输出目录中能匹配项目源文件的编译模块。报告展示项目定理间的直接依赖、传递公理依赖、未完成定理和占位定义。点击依赖图节点可继续追踪。严格模式下，依赖 sorryAx 或出现构建警告会失败。自定义公理会列出供审查，不会自动被禁止。编译错误导致没有可用的编译结果时，报告只包含错误和日志。
- LEANCHECKER 默认 auto，使用项目工具链自带的工具复检。选择 yes 会在缺少工具时失败，no 仅跳过内核复检。旧版 Lean、非标准路径、未导入的文件、仍有对应源文件的旧编译产物都可能影响审计覆盖范围。更换显式构建目标时会隔离该目标集的工作目录。
- 记录存放在 Docker 的 journal 命名卷。每次保存有界滚动日志的末尾约 1–2 MiB 及结构化诊断，日志与审计报告压缩保存。没有定期删除策略。移除监控也会保留历史。请监测磁盘并在停掉三个服务后备份 journal、registry 及受保护的配置文件。请勿使用会删除数据卷的操作。
- 意外中断的运行在验证器重启时标为已中断，并尽量恢复末尾日志。自动任务会重新排队，外部请求需按需重新提交。中断耗时是开始至发现中断的估计值。

![查看定理之间的引用和公理依赖](docs/audit.png)

### 私有仓库

创建一个[细粒度令牌](https://github.com/settings/personal-access-tokens/new)，设置有效期，仅选所有需要监控的私有仓库，授予 Contents 只读权限，保留默认 Metadata 读取权限即可。将令牌单独写入 `secrets/github-token.txt` 第一行，不加引号。限制目录访问权限，仅允许管理员与同步容器读取，确认容器 UID 10001 能读到文件。令牌不能写入 YAML、仓库地址或 Git 历史。只有同步容器能读取这个目录，验证容器没有令牌，所以项目依赖需能公开下载。

## 查看结果

面板状态以最新同步的提交为准。等待下次构建时可能显示上次日志，请核对日志下方的提交号。也可以在项目目录使用命令行查询。

```sh
docker compose logs -f sync verify
docker compose exec -T verify python3 /opt/harbor.py status
```

单仓库返回一个 JSON 对象，多仓库返回数组。只有仓库列表非空、全部启用且全部通过才会返回退出码 0。内层 `result` 可能还是上一次提交的结果。

| 状态 | 含义 |
| --- | --- |
| WAIT / PENDING | 等待首次同步或等待新提交开始验证 |
| RUNNING | 正在检查，首次安装依赖也算在内 |
| PASS | 当前已同步的提交构建成功 |
| FAIL | 查看前几行日志，区分下载、超时、内存或证明错误 |
| ERROR | 拉取失败，检查网络、分支名称、凭据有效期和读取权限 |
| STALE | 超过两个轮询周期没有成功同步，检查 sync 容器 |

## 调整资源与检查范围

默认每 300 秒拉取一次，空闲的验证容器每 2 秒检查本地镜像，轮流处理各仓库的任务。当前分支头的自动验证失败后每 5 分钟重试，最多尝试 3 次。显式 API 请求每次只运行一次。

| .env 设置 | 默认 | 用途 |
| --- | --- | --- |
| POLL_SECONDS | 300 | 拉取间隔，最小 60 秒 |
| LEANCHECKER | auto | 自动检测工具链中的 leanchecker，可选 yes 或 no |
| STRICT | yes | 使用 `lake --wfail build`，构建报告的警告都会导致失败，包括通常的 sorry 警告 |
| TARGETS | 空 | 默认先运行 `lake check-build` 检查有无默认目标。指定多个目标可填 `TARGETS=MyLib OtherLib` |
| MATHLIB_CACHE | auto | 从清单识别 Mathlib，首次或依赖配置变化时执行 `lake exe cache get`。yes 强制启用，no 关闭 |
| TIMEOUT_SECONDS | 7200 | 检出代码后，Lean 和 Lake 共用的超时时间 |

验证容器默认限制为 2 核、8 GiB 内存、2 个 Lean 线程。同步容器另有 0.5 核和 512 MiB 上限。可在 Compose 文件中调整。分支参数在面板内修改，资源限制和超时等容器设置修改后需要重新部署项目。命名卷保存仓库配置、验证报告、Git 镜像、工具链和增量构建缓存，删除卷会清空这些数据。每个信任范围请使用独立项目和卷。

## 停用原来的 Actions 前

1. 确认原工作流的构建目标、测试和 lint 命令。当前版本执行 Lake 构建及证明审计，不会自动迁移其他步骤。暂不支持子目录项目、Git 子模块或 LFS。
2. 确保入口模块导入了需要验证的证明。在可信测试分支的已导入模块中加入 `example : (1 : Nat) = 2 := by rfl`，推送后确认对应提交 FAIL。再把 2 改为 1，推送后确认新提交 PASS。不要在正式分支上故意提交错误。
3. 构建通过不能排除自定义公理、被关闭的警告或没有纳入构建的文件。关键定理可用 `#print axioms 定理名` 复核，注意 sorryAx 和非预期公理。
4. 本版本不向 GitHub 回写 PR 检查。先核对分支保护和 Rulesets，再停用旧验证工作流。若仓库还有其他发布、部署任务，请保留相应工作流。
