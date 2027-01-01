# 文件交换与集成约定

[English](../../specifications/INTEROPERABILITY.md) · [规划目录](../README.md)

[Q4](../product/REQUIREMENTS.md#q4) · [Q82–Q93](../product/REQUIREMENTS.md#q82) · [可移植格式](PROOF_BUNDLE.md)

## TheoremOS 互操作实验 · 1.4.0

按固定的导出端版本 `e3f683b` 设计，LeanHarbor 保持独立。下列兼容实验仍属计划，尚无已交付的适配器、联合认证或托管服务协议。

| 输入 | 映射与判定 |
| --- | --- |
| [网页复核包](https://github.com/HuggingMath/theorem-os-harness/blob/e3f683b988f9765678ff10520e524460aa7507d7/apps/web/verificationKit.ts#L154-L183) | `Original.lean` 是待核对原题，`Submission.lean` 是候选，环境文件待解析，`report.json` 属于上游历史。`Check.lean` 打印所选名称的公理，预期目标须独立确定。 |
| [Hub 导出](https://github.com/HuggingMath/theorem-os-harness/blob/e3f683b988f9765678ff10520e524460aa7507d7/docs/huggingmath.md#L48-L66) | 为 `hm-problem-bundle/0` 设置独立读取器。保留上游的 `environment.complete=false` 和 `not_run`。来源回执无法证明依赖可重放或本地已执行。 |
| 未知格式或损坏 | 仅保留安全元数据与接收错误，不自动执行包内指令。 |

**建议联合演示**　参照[双目标样例](https://github.com/HuggingMath/theorem-os-harness/blob/e3f683b988f9765678ff10520e524460aa7507d7/tests/webVerificationKit.test.ts#L25-L38) 独立编写示例。双方确认原题和两个必需名称。先跑完整版本，再删去一个目标并保留上游旧通过记录，预期指出缺失目标名称。另测本地定义变化、隐藏公理、依赖不可得及源码摘要不符。记录导出端提交、适配器版本和双方实测结果。公开样例前核查再分发许可。

发送方与接收方的观测分开署名。分别报告格式支持、材料齐全度、能否执行和实际证明结果。未来托管合作需另行达成协议，并遵守[执行策略](../architecture/SECURITY_MODEL.md)。

## 平台与扩展约定

- **Git**　识别平台、仓库、项目根、固定提交和事件编号。校验 Webhook 并去重。只读凭据与可选回写凭据分开。仅为准确 SHA 写回有范围的状态，未经同意不公开内部报告链接。
- **文献**　记录平台、标识、版本、获取时间与来源链接。新 arXiv 版本和实际引用版分别跟踪。DOI 匹配、订阅邮件或 PR 都是待核查线索，不覆盖获批问题。
- **代理事件**　按身份、项目与策略限制请求。返回票据、保证幂等并按权限过滤外发上下文。恢复时复核共享预算。外部客户端可采用低频查询。
- **插件**　声明接口版本、数据类别、能力授权、执行边界与资源上限。拒绝未声明的访问，隔离可执行扩展，将扩展判断作为待可信核验的外部观测。
