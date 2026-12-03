# 案例成熟度台账（E-7 维护）

>  maturity 口径见主文档 1.5：C0 = 手写规格；C1 = 手写但闭环跑通；
> C2 = 有讨论来源的规格但未真实执行；C3 = 讨论产出 + 真实执行产物 + 可运行网页 + 浏览器核心交互实测。
> 本文件由 D-5 创建案例条目，E-7 每两周重跑后更新成熟度列与哈希。
> 未跑过的案例一律标注"待跑"，不填编造数字。
> 最近核对：2026-12-03。活动报名 C3 已撤，当前最高为 C2；D5 与 Qwen 归档是真实执行证据，但不满足 C3 的“讨论产出 + 浏览器核心交互”口径。

## 成熟度定义

| 级别 | 判定标准 |
|---|---|
| C0 | 手写规格 fixture，仅用于回归/演示输入 |
| C1 | 手写规格，但能在 pipeline 闭环里跑通（B01→B06） |
| C2 | 规格由真实讨论产出（`baseline.generation_source == "llm"`），尚未真实执行 |
| C3 | C2 基础上，`execution_mode == "runner"` 产出真实网页，且核心交互已在浏览器中实际操作通过；仅 HTTP 200 不算 C3 |

## 案例台账

| 案例 | 规格文件 | 成熟度 | 输入 hash (`baseline.sha256` / `input_hash`) | 最近重跑 | 备注 |
|---|---|---|---|---|---|
| 校园失物招领 | `b01-spec-planner/docs/fixtures/campus-lost-found.spec.json` | **C1** | `spec_version=S1-v1.0`（无 baseline 字段，C0 手写升级） | 2026-11-29 | 闭环回归基线：`pipeline --spec` 通过；B01 动态计划默认输入 |
| 校园失物招领拾物扩展 | `campus-lost-found-extension.spec.md` | **C1** | `3d2c4d5d91a87f6e7706083fc685e9e4ba20f6494816b076227683958bb9c495` | 2026-12-03 | B02 规格输入到 DAG；mock 11/11 任务通过，拾物与管理员审核另经实际 HTTP + SQLite 验证 |
| 实验室设备借用 | `b01-spec-planner/docs/fixtures/lab-equipment-loan.spec.md` | **C1** | 待记录 | 待重跑 | md 格式规格，`pipeline --spec` 通过 |
| 四则计算器（L1） | `calculator.spec.json` | **C1** | `1b0aaa576b49b7d9be33487b51d164a8f6fa114eb904a7cf07d8fb2c227ef0c0` | 2026-12-03 | 5 条需求，mock 16/16 任务通过且回放一致 |
| 待办事项（L2） | `todo.spec.json` | **C1** | `59dec16349ea749dff4eef2649b98bdc302b3850f545c78c31c79352e485e606` | 2026-12-03 | 8 条需求，mock 23/23 任务通过且回放一致 |
| 校园二手教材交换 | `campus-textbook-exchange.spec.json` | **C2** | `fbe3ef91b386266aa8f8b1ca5060e3820417548dcf071da1f716e7bdf3d58c15` | 2026-12-01 | 最新可复核细化基线 `BL-RUN-71011FF33D-r6`；结构通过，语义 `PENDING_AGENT_REVIEW`；r6 mock 44/44 成功且回放一致；r7 技术失败未生成新基线 |

## E-7 维护约定

1. 每两周重跑一次上表案例，把 `baseline.sha256` 与计划 `input_hash` 记入"输入 hash"列。
2. C3 案例必须额外记录：run_id、模型 ID、usage 总和、产物 hash、预览 URL（见
   [`REAL_ACCEPTANCE_REPORT.md`](testing/REAL_ACCEPTANCE_REPORT.md)）。
3. 当前台账最高为 C2。C3 需补充一条符合上述真实执行与浏览器验收口径的案例。
4. 本表只记可复现事实；未执行的案例保留"待建/待跑"，不提前标成熟度。

## 复现命令

```powershell
python -m workflow_runtime pipeline --spec b01-spec-planner/docs/fixtures/campus-lost-found.spec.json
python -m workflow_runtime pipeline --spec b01-spec-planner/docs/fixtures/campus-lost-found-extension.spec.md
python -m workflow_runtime pipeline --spec b01-spec-planner/docs/fixtures/lab-equipment-loan.spec.md
python -m workflow_runtime pipeline --spec b01-spec-planner/docs/fixtures/calculator.spec.json
python -m workflow_runtime pipeline --spec b01-spec-planner/docs/fixtures/todo.spec.json
```
