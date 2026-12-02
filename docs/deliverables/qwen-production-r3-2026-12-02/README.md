# Qwen3.8-Flash 生产 HTTP 补交验收

任务 `QWEN-PROD-HTTP-1`（D-1），2026-12-02。

R1 和 R2 因生产执行链路故障停在中途。修复阶段收尾与 Docker 工作线程的授权读取后，R3 经正式审批和独立放行，通过生产 HTTP 入口跑完六个阶段，运行状态为 `SUCCEEDED`，B06 决策为 `ACCEPT`。本次重新提交补齐前两轮缺失的生产闭环和验收证据。

## 重新提交原因

| 运行 | 生产结果与修复 | 真实 API 调用 | 观测 Token |
| --- | --- | ---: | ---: |
| R1 | Coding 收尾读取工具操作标识时取错列，流水线阻断。修复后按记录的 `ref` 核验工具操作并完成阶段收尾。 | 2 | 9,210 |
| R2 | Coding 和 Review 完成；Test 的 Docker 工作线程读取 SQLite 授权失败，工具结果进入 `TOOL_RESULT_UNKNOWN`。生产 SQLite 连接改为支持跨线程访问，并通过重入锁串行化访问。 | 4 | 20,744 |
| R3 | 部署两项修复后重新申请，经审批与放行走生产 HTTP，完成全流程并通过 B06。 | **10** | **77,182** |

R1、R2 的历史用量按 6 个唯一供应商请求核对，合计 29,954 Token。两轮模型票据已结算，B03 历史预留保留，账目未重复扣减。两次修复的隔离验证未新增供应商调用，原运行状态保持原样。

## R3 生产证据

- 运行 ID 为 `TASK-RUN-QWEN-PROD-HTTP-20261202-LIVE-R3`，部署版本为 `qwen-production-533017898020c420`。
- 正式控制面审批后登记执行授权、Grant、Lease 和免费额度预算票据。单独放行后，B03 按阶段准入签发派发授权。HTTP 事件 `TASK_ACCEPTED` 与 `TASK_COMPLETED` 均记录 B06 `ACCEPT`，无阻断项。
- DashScope 的 10 个唯一供应商请求均返回 `qwen3.8-flash`。Codex、Mock、付费回退记录均为零。审批记录确认已启用免费额度用完即停，并设置本次运行 120,000 Token 本地停止阈值、每次输出上限 768 Token。供应商账单与实时余额未独立核验。

| 阶段 | 结果 | 调用 | Token |
| --- | --- | ---: | ---: |
| Coding | PASS，生成首版候选 | 2 | 9,140 |
| Review | PASS，原始模型输出符合 Review JSON 契约 | 1 | 6,034 |
| Test | 如预期 FAIL，Docker 运行了 4 项固定测试，触发修复 | 2 | 12,248 |
| Fix | PASS，生成最终候选 | 2 | 18,013 |
| Retest | PASS，Docker 中 4 项固定测试全部通过 | 2 | 19,605 |
| Final Review（`re_review`） | PASS，原始 JSON 合约校验通过 | 1 | 12,142 |
| **合计** | **生产运行 SUCCEEDED，B06 ACCEPT** | **10** | **77,182** |

## 代码、测试和 SHA

- B06 验收的最终任务候选提交为 `caccf22e3a4ad30fd3bd65aabc7d84fba00cd838`。Retest、Final Review 和 B06 验收事件指向同一 SHA。首版候选为 `b0ac29401a4427aca31786ecb79ca689afc1dab4`。归档的 [候选源码和固定测试](source/) 直接取自最终 Git 树，固定测试与申请冻结的 SHA-256 一致。
- 生产部署锁重新核验通过，覆盖 109 个文件。阶段收尾和 SQLite 跨线程修复文件的摘要与部署证据一致。Review 和 Final Review 的原始 JSON 均通过契约校验。生产控制面、DashScope 配置与修复代码在原生产工作区核验，GitHub 交付包附候选代码、生产指纹及验收记录。

| 核对项目 | 命令或证据 | 结果 |
| --- | --- | --- |
| 生产控制面和 HTTP 回归 | 在生产源码的 `b02-workflow-agent/` 下运行 `python -B -m pytest tests/test_qwen_control_plane.py tests/test_qwen_production.py -q` | 本次复跑 15 项通过 |
| 部署锁 | 在生产源码根目录运行 `python -B b04-agent-integration/tools/qwen_deployment_verify.py --lock configs/qwen-deployment-lock.json` | 本次复核 109 个文件通过 |
| 候选固定测试 | 在 [source/](source/) 运行 `python -B -m unittest discover -s tests -p test_contract.py` | 本次复跑 4 项通过 |
| 生产 Docker Test / Retest | `TC-WORDCOUNT-CONTRACT`，见验收摘要中的测试日志摘要 | 首版失败，Fix 后 4 项通过 |
| 历次回归 | 见验收摘要中 JUnit 记录及 SHA-256 | 错误和失败均为 0，跳过数按原记录保留 |

[验收证据摘要](evidence/acceptance.json) 记录逐阶段和逐调用用量、HTTP 事件、B06 决策以及原始工件摘要。[归档清单](MANIFEST.json) 记录所附文件的 SHA-256。公开交付时移除了供应商请求标识、授权标识、私有路径和账户余额。
