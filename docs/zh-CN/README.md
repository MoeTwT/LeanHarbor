# LeanHarbor 产品与工程规划

[English](../README.md) · [当前版本](../../README.zh-CN.md) · [运维手册](../OPERATIONS.md) · [API v1](../API.md) · [安全说明](../../SECURITY.md)

**规划基线 · 2027 年 1 月 1 日**

138 项产品决定已确认。下一版本为 **1.2.0**，开发、性能实测和发布验收仍待完成。对照版本为 [1.1.4，提交 1544fac](https://github.com/MoeTwT/LeanHarbor/tree/1544facb9d7fb8b153302abd34d8228fcda212ce)。

| 想了解的问题 | 推荐阅读 |
| --- | --- |
| 下一版必须交付什么？ | [范围与排除项](releases/1.2.0/SCOPE.md) |
| 现在能开始哪些工作？ | [任务清单、负责角色与依赖](releases/1.2.0/DEVELOPMENT.md) |
| 满足哪些条件才能发布？ | [验收与恢复演练](releases/1.2.0/ACCEPTANCE.md) |
| 为什么要做这些功能？ | [Q1–Q138 需求登记表](product/REQUIREMENTS.md) · [路线图](product/ROADMAP.md) · [术语](product/TERMINOLOGY.md) |
| 验证通过能说明什么？ | [可信等级](specifications/TRUST_LEVELS.md) · [验证流程](architecture/VERIFICATION.md) |
| 如何防止原题被改写？ | [命题保护](architecture/PROOF_GUARD.md) · [安全模型](architecture/SECURITY_MODEL.md) |
| 服务和数据如何配合？ | [总体架构](architecture/OVERVIEW.md) |
| 第三方能复核哪些内容？ | [证据与证明包](specifications/PROOF_BUNDLE.md) · [互操作](specifications/INTEROPERABILITY.md) |

## 拿到报告先看什么

所有指定文件都能编译，原问题仍可能未解。先核对具体提交、所选定理和获批原题，再查依赖和排除项，最后看等级。例如，有限范围内的证明不能完成无界目标。见 [T02](releases/1.2.0/ACCEPTANCE.md#t02)。

## 维护规则

保留 Q 编号。决定变更时追加取代关系，旧编号保持不变。需求、设计、任务和验收用例须同步更新中英文版本。区分已确认的结果要求与建议实现方案。任务勾选完成前须附可复查的提交和测试证据。已发布功能以当前版本文档为准。
