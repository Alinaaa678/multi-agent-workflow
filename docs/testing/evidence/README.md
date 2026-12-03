# 证据归档（2026-12-03）

本目录保存可追溯的历史证据，**不代表当前团队的验收基线**，也不替代原始教材案例的语义评审。

## 内容

- `stage3/*.png`：2026-12-03 作业 3 工作台走查截图，用于演示与回溯。
- 阶段一合成案例快照：`b01-spec-planner/docs/fixtures/team-todo-fullsynth.evidence.json`。
  - 案例类型：`synthetic-disambiguated`；
  - 语义评审：`PASSED`（四角色 `Agree`，`review_source=llm`）；
  - 基线：`BL-RUN-FULLSYNTH-B8A8729B`；
  - 来源：真实讨论 `RUN-5AC5BBFBB1` 的 7 条需求，经确定性消歧后合成契约。

## 边界

- 该快照是历史合成案例，**不是**原始教材案例；教材案例仍保持 `PENDING_AGENT_REVIEW`。
- `workflow_runtime/run_full_synth_case.py` 已在主线 `abba564` 中退役；本归档分支基于 `c729e3f`，保留当时的生成脚本与验证脚本，仅用于追溯。
- 当前团队验收仍需要为当前案例入库一份可复核的 PASSED 归档；不能把本目录中的合成快照当作该项完成的替代证据。
