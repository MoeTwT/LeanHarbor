# 复核证据与 Lean Proof Bundle

[English](../../specifications/PROOF_BUNDLE.md) · [规划目录](../README.md)

**1.2.0 导出复核证据，1.4.0 增加可移植证明包。** 本设计规定必要信息，字段拼写和未来归档布局为建议方案。保留 `leanharbor.report.v1` 读取能力，新增导出通过独立能力发现。

## 1.2.0 私有复核记录

| 建议部分 | 必需信息 |
| --- | --- |
| `identity` | 格式与检查器版本、运行号、准确候选仓库和提交、时间与尝试来源。 |
| `original` | 原题版本、来源与批准信息、目标和类型、定义记录、结构摘要、题意审核状态与依赖边。 |
| `scope` | 实际模式、必需目标、模块、排除项、已执行检查、准确公理名单与强制规则。 |
| `environment` | Lean、Lake、依赖身份与清单状态、检查器、主机类别和镜像标识。区分实测、自报、脱敏和缺失。 |
| `observations` | 逐目标结构对照、有依据的依赖、实际公理、占位、批次完整性、计划与实检模块、复检退出、跳过、资源故障和证据引用。 |
| `decision` | 执行结论、等级、缺失证据、受影响目标、复用来源，以及已取得的独立复现详情。 |
| `integrity` | 文件标识、大小、摘要、覆盖范围及可选签发方信息。 |

采用确定排序和明确编码。区分 `[]`（已查且无结果）、`null`（不可用）及未执行检查。导出不完整时列出字段缺失原因，不能从服务器当前状态补填。同文件内的摘要用于一致性检查。确认来源需有独立可信摘要、已核签名或与可信记录重新核对。

**示意片段，刻意保留缺项**

```json
{
  "scope": {"required": ["Demo.main", "Demo.other"]},
  "observations": [
    {"target": "Demo.main", "audit": "passed", "replay": "passed"},
    {"target": "Demo.other", "audit": "missing", "replay": "not_run"}
  ],
  "decision": {"outcome": "policy_violation", "reasons": ["required_target_missing"]}
}
```

## 复核步骤

1. 离线阅读记录，检查格式、完整性范围、证据来源和源码使用权。用独立取得的原题核对预期目标。
2. 从观测记录重新计算覆盖与[等级](TRUST_LEVELS.md)。区分“能阅读判定”和“复核所需输入齐全”。私有源码可能需要另行授权。
3. 执行前落实[隔离](../architecture/SECURITY_MODEL.md)，在干净环境解析准确输入、重做记录的检查、对照结果并保存新的独立报告。结论不同时保留双方记录。

## 1.4.0 建议归档布局

```text
proof-bundle.zip
  manifest.json
  original/
  submission/
  environment/
  policy/
  evidence/
  reports/
  checksums.json
```

清单记录格式版本、各载荷角色、媒体类型与摘要。校验清单不包含自身摘要，签名覆盖范围另行明确。未知主版本不得执行。可使用独立可信密钥离线核验清单、签发方和引用载荷。签名有效本身不授予数学等级。其他格式按[适配规则](INTEROPERABILITY.md) 导入。
