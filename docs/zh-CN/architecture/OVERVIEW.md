# 总体架构与改造边界

[English](../../architecture/OVERVIEW.md) · [规划目录](../README.md)

**已定方向**　1.2.0 保留 Python 与三个服务的部署方式，按可测试边界拆分职责。下列记录及操作是建议实现方案。1.1.4 的实际行为以[现有 API](../../API.md) 为准。

```text
Browser ────── Web ───────── baseline revisions + active pointer
CLI / MCP ──── HTTP v1 ───── request ── frozen job ── run ── evidence
                                   ↑                  ↑
Git origin ── Sync ── mirror ── scheduler ───────── Verify
                                                     │
                               source → Lake → audit → replay
```

箭头表示数据流。只有管理界面能激活基准。排队请求不能自己附带批准。节点读取选定版本并返回证据。部署仍须信任实际执行的代码，详见[安全模型](SECURITY_MODEL.md)。

## 代码改造位置

| 职责 | 现有入口 | 建议的 1.2.0 改动 |
| --- | --- | --- |
| 管理 | `dashboard.py`、`proof_guard.py` | 导入草稿、管理员审核、条件切换与基准历史。 |
| 来源 | `harbor.py`、`lake_sources.py`、`versions.py` | 比对前固定来源身份、识别本地包归属并核对实际依赖。 |
| 执行 | `journal.py`、`scheduling.py`、`checkpoints.py` | 入队冻结，区分请求与重试，核对复用。 |
| 证明检查 | `audit.py`、`theorem_lock.py`、`proof_policy.py` | 按用途采集依赖边，指纹带版本，保留不完整状态。 |
| 判定与证据 | `evidence.py`、`reports.py`、`proof_diff.py`、`sharing.py` | 统一确定性判定，产出逐目标结果、不可变证据和独立脱敏视图。 |
| 使用端 | `web/`、`api_v1.py`、`leanharbor_client.py` | 现有面板、HTTP、CLI 与 MCP 读取同一判定。 |

## 持久化记录

| 建议记录 | 必要标识与不变量 |
| --- | --- |
| `OriginalRevision` | 编号、父版本、来源和内容摘要、预期目标、题意审核、结构图、环境及策略引用。批准后不可改。 |
| `Activation` | 项目、分支、旧新版本编号、审核人、原因、时间。每个绑定仅一个生效指针。 |
| `JobSnapshot` | 唯一任务号、完整提交、目标集、模式、基准编号和摘要、策略、工具要求、排除项及请求来源。确认入队前冻结。 |
| `Attempt` | 运行号、任务号、尝试序号、实际环境、有效上限、阶段事件、退出详情及复用来源。重试追加尝试。 |
| `TargetEvidence` | 运行号和完整目标名、范围摘要、实测检查、理由、等级及证据引用。未找到的预期目标仍保留记录。 |

**一致性建议**　不可变基准内容保存在 registry 卷。临时文件写入完整快照，核对后原子发布。同一项目的激活与入队串行处理。激活记录和当前指针一起持久化，在 SQLite 入队事务中保存所选快照身份及有效策略。崩溃后可能有未被引用的快照，恢复时不得按修改时间选用。生效指针只保留一个写入来源。

**升级**　优先增量扩展数据结构。旧版显式保护在递归快照获批前保持原有范围。没有冻结快照的旧排队任务按旧任务处理，注明未知信息，不倒推出入队策略。见[迁移测试](../releases/1.2.0/ACCEPTANCE.md#upgrade)。

## 后续边界

- 分布式调度需要每次尝试的归属、租约到期时间、心跳及代次，只接受当前代次。1.1.4 恢复逻辑假设仅一个验证器，不可让多个副本共享同一数据库来实现分布式运行。
- 团队模式建议由单一协调服务配合 PostgreSQL。节点先检查授权和隔离，再考虑成本、缓存位置或 GPU。后续研究及 AI 服务通过限定权限的接口消费事件和证据，数学判定只由验证器产生。
