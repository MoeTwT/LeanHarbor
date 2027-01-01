# 1.2.0 开发任务清单

[English](../../../releases/1.2.0/DEVELOPMENT.md) · [规划目录](../../README.md)

[范围](SCOPE.md) · [验收清单](ACCEPTANCE.md) · [架构](../../architecture/OVERVIEW.md) · [需求](../../product/REQUIREMENTS.md)

**6 个里程碑，21 项工作，均待实现或核验。** 负责人按角色建议，任务编号和依赖用于排期。每项关闭前附代码或文档提交、审查人、测试记录及已知限制。各里程碑须完成审查和集成验证。

先做 **M1.1**。随后存储、安全、Lean 声明检查和依赖工具可以并行。按下面的依赖表交接，不必等待无关任务。任务编号前的方框记录交付，验收编号对应独立测试。

## M1 · 记录与策略快照

实现进行中，详见 [M1 实现与验证记录](M1.md)。完成审查与验收后再勾选交付项。

- [ ] **M1.1**<a id="m1-1"></a> · 后端 · 前置 无
  - 定义任务、范围、执行结论与目标证据记录，保留旧作业状态语义。
  - 结构样例覆盖 PASS、未知、部分结果及无界原题。
  - [Q1](../../product/REQUIREMENTS.md#q1) [Q6](../../product/REQUIREMENTS.md#q6) [Q10](../../product/REQUIREMENTS.md#q10) [Q11](../../product/REQUIREMENTS.md#q11) [Q12](../../product/REQUIREMENTS.md#q12) [Q24](../../product/REQUIREMENTS.md#q24) [Q94](../../product/REQUIREMENTS.md#q94) [Q98](../../product/REQUIREMENTS.md#q98) [Q129](../../product/REQUIREMENTS.md#q129) [Q130](../../product/REQUIREMENTS.md#q130) · [G1](ACCEPTANCE.md#g1)

- [ ] **M1.2**<a id="m1-2"></a> · 存储 · 前置 M1.1
  - 新增不可变快照、当前指针、版本日志及旧锁读取。
  - 并发激活及写入中断均不产生保护空档或覆盖父版本。
  - [Q7](../../product/REQUIREMENTS.md#q7) [Q112](../../product/REQUIREMENTS.md#q112) [Q114](../../product/REQUIREMENTS.md#q114) · [G2](ACCEPTANCE.md#g2)

- [ ] **M1.3**<a id="m1-3"></a> · 调度 · 前置 M1.2
  - 确认票据前绑定策略、基准、目标及工具要求。
  - 排队时改配置，新旧任务分别保留快照及重试来源。
  - [Q113](../../product/REQUIREMENTS.md#q113) [Q130](../../product/REQUIREMENTS.md#q130) · [G2](ACCEPTANCE.md#g2)

- [ ] **M1.4**<a id="m1-4"></a> · 安全 · 前置 M1.1
  - 分类输入，隔离管理批准，陌生来源强制仅静态接收。
  - 进程启动计数为零，机器调用者不能修改基准。
  - [Q5](../../product/REQUIREMENTS.md#q5) [Q15](../../product/REQUIREMENTS.md#q15) [Q16](../../product/REQUIREMENTS.md#q16) [Q40](../../product/REQUIREMENTS.md#q40) [Q135](../../product/REQUIREMENTS.md#q135) · [G3](ACCEPTANCE.md#g3)

**阶段验收** 重启后获批原题、入队策略和明确操作记录仍可核对。

## M2 · 导入与递归保护

- [ ] **M2.1**<a id="m2-1"></a> · 导入 · 前置 M1.2, M1.4
  - 实现五种导入入口，分开保存来源、题面、翻译与审核。
  - 使用未证模板且候选不导入模板证明体。
  - [Q7](../../product/REQUIREMENTS.md#q7) [Q105](../../product/REQUIREMENTS.md#q105) [Q118](../../product/REQUIREMENTS.md#q118) [Q119](../../product/REQUIREMENTS.md#q119) · [G3](ACCEPTANCE.md#g3)

- [ ] **M2.2**<a id="m2-2"></a> · Lean 检查器 · 前置 M1.1
  - 分开采集类型、定义体与证明边，处理跨批次节点及环。
  - 追踪嵌套定义与实例，允许仅改证明，标出遍历缺项。
  - [Q8](../../product/REQUIREMENTS.md#q8) [Q106](../../product/REQUIREMENTS.md#q106) [Q107](../../product/REQUIREMENTS.md#q107) · [T04](ACCEPTANCE.md#t04) [T08](ACCEPTANCE.md#t08) [T09](ACCEPTANCE.md#t09) [T14](ACCEPTANCE.md#t14)

- [ ] **M2.3**<a id="m2-3"></a> · 依赖工具 · 前置 M1.1
  - 确定本地包根、外部固定版本、实测工具链和检查器身份。
  - 依赖变化不能继承批准，来源未知须明示。
  - [Q108](../../product/REQUIREMENTS.md#q108) · [T10](ACCEPTANCE.md#t10)

- [ ] **M2.4**<a id="m2-4"></a> · 命题保护 · 前置 M2.1, M2.2, M2.3
  - 实现版本化结构比对、未解析预览、严格模式、桥接核验及复核处置。
  - 单向放宽失败，确切推出原题的桥接通过独立审计。
  - [Q8](../../product/REQUIREMENTS.md#q8) [Q9](../../product/REQUIREMENTS.md#q9) [Q106](../../product/REQUIREMENTS.md#q106) [Q109](../../product/REQUIREMENTS.md#q109) [Q121](../../product/REQUIREMENTS.md#q121) · [T01](ACCEPTANCE.md#t01) [T02](ACCEPTANCE.md#t02) [T03](ACCEPTANCE.md#t03) [T04](ACCEPTANCE.md#t04) [G4](ACCEPTANCE.md#g4)

**阶段验收** 展示一次跨文件完整比对、一项不支持的依赖和一次失败的桥接。

## M3 · 策略与可信判定

- [ ] **M3.1**<a id="m3-1"></a> · 策略 · 前置 M2.2, M2.3
  - 实现三种公理预设、占位检查和逐目标核对必需声明集合。
  - 区分确认遗漏、无关占位与审计中断。
  - [Q11](../../product/REQUIREMENTS.md#q11) [Q107](../../product/REQUIREMENTS.md#q107) [Q110](../../product/REQUIREMENTS.md#q110) [Q111](../../product/REQUIREMENTS.md#q111) · [T05](ACCEPTANCE.md#t05) [T06](ACCEPTANCE.md#t06) [T07](ACCEPTANCE.md#t07) [G1](ACCEPTANCE.md#g1)

- [ ] **M3.2**<a id="m3-2"></a> · 判定引擎 · 前置 M1.3, M2.4, M3.1
  - 用冻结证据计算原因、L0–L4 及安全汇总。
  - 表驱动测试覆盖各模式、改题、有限特例、旧提交与超时。
  - [Q10](../../product/REQUIREMENTS.md#q10) [Q11](../../product/REQUIREMENTS.md#q11) [Q12](../../product/REQUIREMENTS.md#q12) [Q24](../../product/REQUIREMENTS.md#q24) [Q98](../../product/REQUIREMENTS.md#q98) [Q111](../../product/REQUIREMENTS.md#q111) [Q123](../../product/REQUIREMENTS.md#q123) · [T01](ACCEPTANCE.md#t01) [T02](ACCEPTANCE.md#t02) [T11](ACCEPTANCE.md#t11) [T13](ACCEPTANCE.md#t13) [G1](ACCEPTANCE.md#g1)

- [ ] **M3.3**<a id="m3-3"></a> · 复现 · 前置 M3.2
  - 为 L5 检查第二次运行身份、隔离、范围、证据及双方关系。
  - 区分同机干净、跨机与第三方样例，复用与旧缺证不能升级。
  - [Q41](../../product/REQUIREMENTS.md#q41) [Q114](../../product/REQUIREMENTS.md#q114) [Q124](../../product/REQUIREMENTS.md#q124) · [G5](ACCEPTANCE.md#g5) [T14](ACCEPTANCE.md#t14)

**阶段验收** 同一判定器重现等级表及各级反例。

## M4 · 项目操作流程

- [ ] **M4.1**<a id="m4-1"></a> · 网页 · 前置 M2.1, M2.4
  - 增加原题入口、导入向导、目标搜索、依赖预览及确认。
  - 浏览器测试保存再恢复草稿，随后只切换一次获批快照。
  - [Q117](../../product/REQUIREMENTS.md#q117) [Q118](../../product/REQUIREMENTS.md#q118) [Q119](../../product/REQUIREMENTS.md#q119) [Q120](../../product/REQUIREMENTS.md#q120) [Q121](../../product/REQUIREMENTS.md#q121) · [G2](ACCEPTANCE.md#g2) [G6](ACCEPTANCE.md#g6)

- [ ] **M4.2**<a id="m4-2"></a> · 网页 · 前置 M3.3
  - 日志前展示当前提交、逐目标检查、证据缺项和操作提示。
  - 快速构建与历史失败均不会误作其他最新提交的结论。
  - [Q2](../../product/REQUIREMENTS.md#q2) [Q64](../../product/REQUIREMENTS.md#q64) [Q122](../../product/REQUIREMENTS.md#q122) [Q123](../../product/REQUIREMENTS.md#q123) [Q124](../../product/REQUIREMENTS.md#q124) [Q127](../../product/REQUIREMENTS.md#q127) [Q128](../../product/REQUIREMENTS.md#q128) · [T11](ACCEPTANCE.md#t11) [T13](ACCEPTANCE.md#t13) [G6](ACCEPTANCE.md#g6)

- [ ] **M4.3**<a id="m4-3"></a> · 网页与客户端 · 前置 M2.4, M3.2
  - 展示源码、公式、通俗差异和依赖路径，预览安全修复说明。
  - 新增条件在相应视图可见，复制不会向模型发请求。
  - [Q125](../../product/REQUIREMENTS.md#q125) [Q126](../../product/REQUIREMENTS.md#q126) [Q127](../../product/REQUIREMENTS.md#q127) · [T02](ACCEPTANCE.md#t02) [T03](ACCEPTANCE.md#t03) [G6](ACCEPTANCE.md#g6)

**阶段验收** 审核者无需读原始日志即可从原题进入失败记录和安全修复说明。

## M5 · 证据与接口

- [ ] **M5.1**<a id="m5-1"></a> · 证据 · 前置 M3.3
  - 生成确定的完整及脱敏视图，含基准快照和复检范围。
  - 离线审核者可重建判定并查看缺项，脱敏输出排除私有字段。
  - [Q10](../../product/REQUIREMENTS.md#q10) [Q97](../../product/REQUIREMENTS.md#q97) [Q114](../../product/REQUIREMENTS.md#q114) [Q115](../../product/REQUIREMENTS.md#q115) · [T12](ACCEPTANCE.md#t12) [T14](ACCEPTANCE.md#t14) [G7](ACCEPTANCE.md#g7)

- [ ] **M5.2**<a id="m5-2"></a> · 接入 · 前置 M3.2, M5.1
  - 向 HTTP v1、OpenAPI、CLI 和 MCP 提供能力与可选证据字段。
  - 同一次运行在所有端显示一致原因，旧客户端仍可用。
  - [Q12](../../product/REQUIREMENTS.md#q12) [Q15](../../product/REQUIREMENTS.md#q15) [Q97](../../product/REQUIREMENTS.md#q97) [Q115](../../product/REQUIREMENTS.md#q115) [Q126](../../product/REQUIREMENTS.md#q126) · [G7](ACCEPTANCE.md#g7) [G8](ACCEPTANCE.md#g8)

- [ ] **M5.3**<a id="m5-3"></a> · 安全审查 · 前置 M1.4, M5.1
  - 测试权限检查、披露预览、外部签名声明处理及撤销边界。
  - 外部通过报告、摘要或令牌均不能绕过本地检查或泄密。
  - [Q15](../../product/REQUIREMENTS.md#q15) [Q16](../../product/REQUIREMENTS.md#q16) [Q40](../../product/REQUIREMENTS.md#q40) [Q115](../../product/REQUIREMENTS.md#q115) [Q135](../../product/REQUIREMENTS.md#q135) · [G3](ACCEPTANCE.md#g3) [T12](ACCEPTANCE.md#t12)

**阶段验收** 离线重建判定，并在各端及旧客户端核对同一运行。

## M6 · 验收及发布准备

- [ ] **M6.1**<a id="m6-1"></a> · 质量 · 前置 M4.1, M4.2, M4.3, M5.2, M5.3
  - 适用场景运行真实 Lean，执行十四个用例及真实浏览器流程。
  - 附预期与实测并回答七个可用性问题。
  - [Q116](../../product/REQUIREMENTS.md#q116) [Q128](../../product/REQUIREMENTS.md#q128) [Q136](../../product/REQUIREMENTS.md#q136) · [T01–T14](ACCEPTANCE.md#t01) [G6](ACCEPTANCE.md#g6)

- [ ] **M6.2**<a id="m6-2"></a> · 运维 · 前置 M1.3, M5.2
  - 补 1.1.4 兼容样例，在隔离环境演练全卷升级和恢复。
  - 保留旧测试，恢复后核对编号、权限、撤销链接和任务无重复。
  - [Q97](../../product/REQUIREMENTS.md#q97) [Q114](../../product/REQUIREMENTS.md#q114) [Q134](../../product/REQUIREMENTS.md#q134) · [G8](ACCEPTANCE.md#g8)

- [ ] **M6.3**<a id="m6-3"></a> · 性能 · 前置 M3.3, M5.1
  - 固定三档基准项目，采集可比的资源、覆盖与时长记录。
  - 记录原始值、新增开销、复测和每项未解决回退。
  - [Q130](../../product/REQUIREMENTS.md#q130) [Q131](../../product/REQUIREMENTS.md#q131) [Q132](../../product/REQUIREMENTS.md#q132) [Q133](../../product/REQUIREMENTS.md#q133) · [G9](ACCEPTANCE.md#g9)

- [ ] **M6.4**<a id="m6-4"></a> · 发布评审 · 前置 M6.1, M6.2, M6.3
  - 核对双语文档、版本标识、CI 记录、迁移说明及部署边界。
  - 形成发布决定记录，合入文档不代表发布或部署。
  - [Q6](../../product/REQUIREMENTS.md#q6) [Q101](../../product/REQUIREMENTS.md#q101) [Q102](../../product/REQUIREMENTS.md#q102) [Q104](../../product/REQUIREMENTS.md#q104) [Q129](../../product/REQUIREMENTS.md#q129) [Q136](../../product/REQUIREMENTS.md#q136) [Q137](../../product/REQUIREMENTS.md#q137) [Q138](../../product/REQUIREMENTS.md#q138) · [G10](ACCEPTANCE.md#g10)

**阶段验收** 汇集完整证据表，处理性能回退并给出可发布或暂停的建议。
