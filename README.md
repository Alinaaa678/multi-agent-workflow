# 通用多智能体协作开发平台

本仓库实现一个可适配不同业务系统的多智能体协作开发平台。平台将需求讨论、设计规格、任务编排、Agent 执行与证据验收串成可追溯的开发流程，并提供 Web 工作台查看任务依赖图（DAG）、运行状态和交付物。

## 核心流程

1. 提交项目想法，由多智能体讨论需求与建设方案。确认 R1 需求基线后，可生成供任务规划使用的设计规格。
2. 从设计规格生成带依赖和验收条件的任务。也可以直接导入符合契约的 JSON 或 Markdown 设计规格。
3. 编排器按依赖调度 Agent，独立质量门核验产物与测试证据。工作台展示执行过程、交付物和事件回放。

## 快速开始

安装 Python 3.12 或更高版本、Node.js 22.12 或更高版本，以及 npm。前端目录提供 `.nvmrc`（22.12.0），并在 `package.json` 中声明 `engines.node >= 22.12.0`。

```sh
git clone https://github.com/soverwth/multi-agent-workflow.git
cd multi-agent-workflow/frontend
npm ci
npm run build

cd ../b02-workflow-agent
python -m backend.app --host 127.0.0.1 --port 7100
```

打开工作台，从「项目主理人」发起需求讨论，或从「规格与计划」用示例规格启动任务运行，再到「编排与执行」查看任务图。[本地工作台](http://127.0.0.1:7100/)

## 验证

在仓库根目录运行以下两条命令。

```sh
python workflow_runtime/verify_contracts.py
python -m workflow_runtime pipeline --scenario success
```

成功场景使用校园失物招领示例和确定性的模拟执行，预期 24 项任务全部通过。更多场景见 [闭环运行说明](workflow_runtime/README.md)。

## 当前状态（2026-12-03）

当前稳定分支为 `main` / `integration`。本机最新核对结果：

| 检查 | 结果 |
| --- | --- |
| 契约一致性 | 11/11 通过 |
| 闭环 success | 24/24 任务，186 事件，回放一致 |
| 跨模块闭环 | 13 passed |
| 最终验收（跳过 CI） | 12/12 通过 |
| B01 / B02 / B03 / B06 | 54 / 225 / 57 / 80 passed |
| B04 | 685 passed、1 skipped（可选 Docker 集成测试） |
| 前端 | Node 22.12.0 下 26 tests、build、lint 通过 |

已知边界：案例台账当前最高为 C2，C3 待补；教材案例语义评审仍为 `PENDING_AGENT_REVIEW`；阶段一语义验收在干净 clone 上需要显式 `--archive` 才能复核。完整清单见 [交付与答辩检查清单](docs/testing/DELIVERY_CHECKLIST.md)。

## 项目结构

| 模块 | 职责 |
| --- | --- |
| [B01 规格规划](b01-spec-planner/) | 规格归一化、任务分解、计划校验 |
| [B02 流程编排](b02-workflow-agent/) | 需求讨论、任务调度、HTTP API |
| [B03 共享黑板](b03/) | 状态、事件与检查点持久化 |
| [B04 Agent 执行](b04-agent-integration/) | 模型适配、执行网关与受控工具 |
| [B05 Web 工作台](frontend/) | DAG、运行记录与交付物展示 |
| [B06 质量验收](b06-quality-consensus/) | 证据校验、缺陷记录与回归验收 |

## 文档

- [项目需求规格](docs/PROJECT_REQUIREMENTS.md)
- [任务编排与规格契约](docs/TASK_ORCHESTRATION.md)
- [集成运行与回归测试](docs/INTEGRATION.md)
- [大模型 API 接入](docs/LLM_INTEGRATION.md)
- [GitHub 协作与分支流程](docs/BRANCHING.md)
- [课程作业与当前能力](docs/HOMEWORK_SCOPE.md)
- [案例成熟度与验收记录](docs/CASES.md)
- [观测数据与回溯契约](docs/OBSERVATION.md)
