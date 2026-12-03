# 阶段一语义收敛验收报告

## 1. 通过标准

语义通过需要结构评审通过、评审来源为 `llm`、四个不同角色分别给出带理由的 Agree 或
Conditional，并且 `reviewed_sha256` 匹配当前需求、设计条目和契约。规格变化后需要重新评审。

## 2. 校园二手教材交换平台

真实讨论 `RUN-71011FF33D` 的 r6 基线已通过结构评审，四角色语义结果仍为
`PENDING_AGENT_REVIEW`。待复审候选已核对详情接口、错误码、权限、审计和指标规则。
[教材案例验收记录](REAL_ACCEPTANCE_REPORT.md#2-校园二手教材交换平台真实设计复审)

## 3. 需求消歧与契约检测

- 需求消歧将权限主体、状态口径、隔离策略与外键处理转成可追溯裁决。 [消歧规则](../team/B-阶段1需求消歧规则.md)
- `r1_to_design_spec` 把裁决写入 `design_decisions`，并把 `unresolved` 一并带入细化与四角色语义评审 prompt；前端设计规格页展示裁决和待确认项。
- 语义评审要求风险引用具体接口、字段和错误码。确定性校验检查错误码、操作引用和字段枚举。
- 历史报告另记录了小范围试验 `RUN-MINSYNTH-75EEB29E` 和 `RUN-GOLDEN-98EA4E0E`。复核时应提供原始运行 JSON。
- 人工逐条覆盖已实现：`PATCH /api/runs/{run_id}/design-decisions/{decision_id}` 可覆盖裁决值并填写理由，`{"reset": true}` 恢复默认；覆盖后生成新基线并使旧细化/语义评审失效。当前 `unresolved` 仍以警告展示，不强制阻断进入细化。

## 4. 复核命令

```powershell
python workflow_runtime/verify_stage1.py --structure-only
python workflow_runtime/verify_stage1.py --archive 路径/运行记录.json
```

完整验收会重建被评审规格，核对结构状态、内容哈希和签核。CI 执行确定性验证，真实评审由配置模型的服务执行。
