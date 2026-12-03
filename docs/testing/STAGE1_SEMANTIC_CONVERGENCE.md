# 阶段一语义收敛验收报告

> 记录 2026-12-02 对"作业 1 设计规格语义评审收敛"的攻坚结果。区分**原始真实案例**与**消歧后确定性合成案例**，不把后者冒充前者。

## 1. 语义"通过"的严格口径

只有同时满足以下条件，`design_review.semantic_status` 才允许为 `PASSED`（见 `phase_bridge.apply_semantic_review`）：

1. 四角色均返回 `status=PASSED`、`stance ∈ {Agree, Conditional}` 且各有理由；
2. `review_source=llm`（真实模型，非规则）；
3. 结构评审 `structural_status=PASSED`；
4. `reviewed_sha256` 与当前规格内容哈希一致（内容变则旧评审失效）。

只满足结构、或只满足部分签核数量，都不算通过。

## 2. 原始真实案例：仍为 PENDING（如实保留）

| 字段 | 结果 |
|---|---|
| run_id | `RUN-71011FF33D`（校园二手教材交换平台，真实 DeepSeek 讨论） |
| 结构评审 | `PASSED` |
| 语义评审 | **`PENDING_AGENT_REVIEW`**（历史风险未关闭，未改写为通过） |

原因（本轮结论）：

- 需求本身存在**自相矛盾**：R3 描述"待办与进行中"、验收"未完成"；R2"任意成员可切换"与 R7"成员仅可操作自己相关"权限口径冲突。任何契约都无法同时满足矛盾的两边。
- 语义评审（真实模型）对矛盾需求必然判 PENDING；这不是措辞可修的机械问题。

该案例保持 C2，语义结论以既有 `campus-textbook-exchange.evidence.json` 为准，本报告不覆盖。

## 3. 攻坚机制（三步）

1. **需求消歧**（`backend/requirement_disambiguation.py`）：把权限主体、状态口径、隔离策略、外键错误码等歧义转成明确裁决，逐条可追溯、可人工覆盖（见 `docs/team/B-阶段1需求消歧规则.md`）。该规则由 `phase_bridge.r1_to_design_spec` 在 R1 → 设计规格时确定性执行，`design_decisions` 与 `unresolved` 会进入设计细化和四角色语义评审的 prompt，不再只是孤立原型。
2. **语义评审 prompt 加固**（`backend/adapters.py`）：强制每条 risks 引用契约原文（op_id/字段/错误码），禁止声称契约包含实际没有的规则；契约已定义的裁决视为既定。
3. **确定性设计合成**（`workflow_runtime/run_full_synth_case.py`）：按消歧裁决生成逐边界闭合的契约，尤其把 R5 提醒做成幂等（去重命中返回 200 + `already_sent`）、独立服务鉴权错误码、去重键持久化，消除自相矛盾。

## 4. 消歧后的完整 7 条案例：语义 PASSED

| 字段 | 结果 |
|---|---|
| run_id | `RUN-FULLSYNTH-B8A8729B` |
| 需求来源 | 真实讨论 `RUN-5AC5BBFBB1` 的全部 7 条（创建/状态/我的任务/筛选/提醒/动态流/角色），需求文本按消歧裁决做了明确化改写 |
| 结构评审 | `PASSED` |
| 语义评审 | **`PASSED`**，四角色 `Agree × 4`，0 风险 |
| 规格规模 | 11 个接口 / 4 个实体 / 14 个错误码 |
| 基线 | `BL-RUN-FULLSYNTH-B8A8729B`，含 sha256 与确认角色 |
| 来源标注 | 基线 `generation_source=llm`（继承 R1 的真实讨论来源）；契约 `design_generation_source=deterministic-synth`，不冒充模型生成 |
| 消歧结果 | 3 条默认裁决（权限主体、状态口径、外键错误码），`unresolved=0` |
| 可复现证据 | `b01-spec-planner/docs/fixtures/team-todo-fullsynth.evidence.json`（入库快照） |

消歧口径（需团队确认的默认裁决，均可人工覆盖）：

- **未完成 = 待办 + 进行中 + 阻塞**（用户确认）；
- 状态切换 = owner / assignee / 管理员；改派/删除 = 管理员或 owner；
- 跨团队/不存在统一 404（防泄露）；
- 提醒接口 = 服务凭据（X-Service-Token）调用，无用户会话，不返回 401。

同时保留两个更小切片作为旁证：`RUN-MINSYNTH-75EEB29E`（真实 R1 的 R1+R2，PASSED）、`RUN-GOLDEN-98EA4E0E`（手写极简，PASSED）。

## 5. 复现

```powershell
# 1) 启动真实服务（需在界面内配置 DeepSeek Key，Key 只在进程内存）
cd b02-workflow-agent
python -m backend.app --host 127.0.0.1 --port 7120 --execution-mode runner

# 2) 生成消歧后的完整 7 条契约（打印新的 RUN-FULLSYNTH-<id>）
cd ..
python workflow_runtime/run_full_synth_case.py

# 3) 对新 run 触发真实四角色语义评审
#    POST http://127.0.0.1:7120/api/runs/<RUN_ID>/semantic-review

# 4) 把语义通过结果导出为可入库证据（审查后提交）
python workflow_runtime/export_stage1_evidence.py <RUN_ID> \
    --case-id team-todo-fullsynth \
    --out b01-spec-planner/docs/fixtures/team-todo-fullsynth.evidence.json

# 5) 阶段一验收（确定性校验自检 + 校验入库证据的签核/来源/结构/内容哈希）
python workflow_runtime/verify_stage1.py
```

`verify_stage1.py` 优先读取入库 evidence，因此干净克隆（没有本地 `data/RUN-*.json`）也能通过；
本地运行库只作为开发机附加证据，不作为 CI 前提。

## 6. 诚实边界

1. **原始教材案例仍 PENDING**；本轮通过的是"消歧后需求 + 确定性设计 + 加固评审"的合成案例，不冒充原始案例自收敛。
2. 合成案例的需求文本按消歧裁决改写（R3 由用户拍板，其余为默认裁决），团队应审阅并留痕；改写事实记录在证据的 `provenance` 与 R1 的 `generation_note` 中。
3. 语义评审依赖真实模型与有效 Key（有费用）；CI 默认不调用真实模型，只校验已入库证据。
4. `run_full_synth_case.py` 属确定性设计合成，`generation_source=deterministic-synth`，不标记为模型生成；它证明"干净、自洽的契约可稳定通过真实语义评审"，不证明"LLM 对任意矛盾需求都能自动消歧"。
5. 消歧规则是关键词/正则的确定性原型，不是语义理解；人工逐条覆盖的 UI 入口尚未实现，团队评审时应把默认裁决当作可推翻的假设。
