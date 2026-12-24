# LeanHarbor 群晖安装指南

[English](README.md) · [安全说明](SECURITY.md) · [Apache-2.0](LICENSE)

LeanHarbor 让家里的 NAS 定时拉取一个可信的 GitHub 分支，使用仓库指定的 Lean 4 版本构建证明。适合 x86-64 Linux 和装有 Container Manager 的群晖。无需公网端口、域名、Webhook 或 GitHub Actions。

## 安装前

- 准备一个自己的 **Lean 证明仓库**。根目录需要有 `lean-toolchain` 和 `lakefile.toml` 或 `lakefile.lean`。建议固定工具链版本，并提交 `lake-manifest.json`。LeanHarbor 自身是验证工具，不能把它填成待验证项目。
- NAS 需要能访问 Docker Hub、Debian 软件源、GitHub、Lean 下载站和所需依赖。使用 Mathlib 建议预留数十 GB 磁盘空间，优先使用 SSD。
- 只监控可信的分支与依赖。Lake 配置和 Lean 代码可以运行程序并访问网络。不要直接运行陌生人的 PR，勿挂载 NAS 资料目录或 Docker 套接字。

## 在 DSM 上安装

1. 在套件中心安装 **Container Manager**。从 GitHub [下载源码 ZIP](https://github.com/MoeTwT/LeanHarbor/archive/refs/heads/main.zip)，用 File Station 解压到受限目录。找到同时包含 `docker-compose.yml`、`Dockerfile`、`harbor.py` 和 `secrets` 的那一层。
2. 在这一层新建纯文本文件 `.env`，可以复制 `.env.example` 后改名。填入下面两行，把示例换成自己的仓库和分支。也可直接把 Compose 文件中的 `OWNER/REPO` 和默认的 `main` 替换掉，保留外面的变量语法。
3. 公开仓库无需令牌。私有仓库请先完成下方的凭据设置。
4. 打开 **Container Manager → 项目 → 新增**，名称填 `leanharbor`，路径选步骤 1 中的目录，使用已有的 Compose 文件。如果界面仅提供上传或编辑选项，可上传或粘贴同一个 YAML。无需设置 Web Station。构建并启动项目。
5. 在「容器」中查看名称含 `sync` 和 `verify` 的两个容器的日志。首次运行需要下载 Lean 和依赖。确认 `SYNC` 和 `PASS` 后面的提交号一致，并与 GitHub 分支最新提交核对。

```dotenv
REPO=alice/my-proofs
BRANCH=main
```

### 私有仓库

创建一个[细粒度令牌](https://github.com/settings/personal-access-tokens/new)，设置有效期，仅选目标仓库，授予 Contents 只读权限，保留默认 Metadata 读取权限即可。将令牌单独写入 `secrets/github-token.txt` 第一行，不加引号。限制目录访问权限，仅允许管理员与同步容器读取，确认容器 UID 10001 能读到文件。令牌不能写入 YAML、仓库地址或 Git 历史。只有同步容器能读取这个目录，验证容器没有令牌，所以项目依赖需能公开下载。

## 查看结果

直接看容器日志即可。也可以在项目目录使用命令行查询。

```sh
docker compose logs -f sync verify
docker compose exec -T verify python3 /opt/harbor.py status
```

以 JSON 最外层的 `state` 为准。只有当前同步的提交验证通过才会返回退出码 0。内层 `result` 可能还是上一次提交的结果。

| 状态 | 含义 |
| --- | --- |
| WAIT / PENDING | 等待首次同步或等待新提交开始验证 |
| RUNNING | 正在检查，首次安装依赖也算在内 |
| PASS | 当前已同步的提交构建成功 |
| FAIL | 查看前几行日志，区分下载、超时、内存或证明错误 |
| ERROR | 拉取失败，检查网络、分支名称、凭据有效期和读取权限 |
| STALE | 超过两个轮询周期没有成功同步，检查 sync 容器 |

## 调整资源与检查范围

默认每 300 秒拉取一次，验证容器每 15 秒检查本地镜像，串行处理最新提交。短时间连续推送可能跳过中间版本。失败后每 5 分钟重试，同一提交最多尝试 3 次。重启 verify 可立即重新验证本地最新提交。

| .env 设置 | 默认 | 用途 |
| --- | --- | --- |
| POLL_SECONDS | 300 | 拉取间隔，最小 60 秒 |
| STRICT | yes | 使用 `lake --wfail build`，构建报告的警告都会导致失败，包括通常的 sorry 警告 |
| TARGETS | 空 | 默认先运行 `lake check-build` 检查有无默认目标。指定多个目标可填 `TARGETS=MyLib OtherLib` |
| MATHLIB_CACHE | auto | 从清单识别 Mathlib，首次或依赖配置变化时执行 `lake exe cache get`。yes 强制启用，no 关闭 |
| TIMEOUT_SECONDS | 7200 | 检出代码后，Lean 和 Lake 共用的超时时间 |

验证容器默认限制为 2 核、8 GiB 内存、2 个 Lean 线程。同步容器另有 0.5 核和 512 MiB 上限。可在 Compose 文件中调整。修改参数后重新部署项目。命名卷保存 Git 镜像、工具链和增量构建缓存，删除卷会清空这些数据。每个信任范围请使用独立项目和卷。

## 停用原来的 Actions 前

1. 确认原工作流的构建目标、测试和 lint 命令。当前版本只执行指定的 Lake 构建目标，不会自动迁移其他步骤。暂不支持子目录项目、Git 子模块或 LFS。
2. 确保入口模块导入了需要验证的证明。在可信测试分支的已导入模块中加入 `example : (1 : Nat) = 2 := by rfl`，推送后确认对应提交 FAIL。再把 2 改为 1，推送后确认新提交 PASS。不要在正式分支上故意提交错误。
3. 构建通过不能排除自定义公理、被关闭的警告或没有纳入构建的文件。关键定理可用 `#print axioms 定理名` 复核，注意 sorryAx 和非预期公理。
4. 本版本仅提供日志和 JSON 状态，不向 GitHub 回写 PR 检查。先核对分支保护和 Rulesets，再停用旧验证工作流。若仓库还有其他发布、部署任务，请保留相应工作流。
