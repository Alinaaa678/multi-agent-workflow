# 交付与答辩检查清单

> 适用基线：`main` `4d45c69` / `integration` `30a648f`（2026-12-03）。
> 本文只列可执行检查、演示路径和诚实边界；不替代 REAL 语义评审，也不把 mock 结果当成真实执行证据。

## 1. 环境要求

| 项 | 要求 | 说明 |
|---|---|---|
| Python | 3.12+ | 当前验证环境为 3.13 |
| Node.js | **22.12+** | 本机系统为 22.11；可使用 `nvm use` 或 `npx node@22.12.0` 验证 |
| npm | 随 Node 安装 | 前端构建与测试 |
| 浏览器 | Chrome / Edge | 真实网页与核心交互验收 |

## 2. 基线检查

在仓库根目录执行：

```bash
python workflow_runtime/verify_contracts.py
python workflow_runtime/verify_stage1.py --structure-only
python -m workflow_runtime pipeline --scenario success
python -m workflow_runtime pipeline --scenario retry
python -m workflow_runtime pipeline --scenario blocked
python -m workflow_runtime pipeline --scenario evidence
python -m pytest workflow_runtime/test_closed_loop.py -q
python workflow_runtime/verify_acceptance.py --skip-ci
```

| 检查 | 期望结果 |
|---|---|
| 契约一致性 | 11/11 通过 |
| 阶段一确定性校验 | `verify_stage1.py --structure-only` 通过；语义 PASSED 需 `--archive` |
| success 闭环 | 24/24 任务，186 事件，回放一致 |
| retry | 失败任务有限重试耗尽，下游 BLOCKED |
| blocked | 阻断向下游传播 |
| evidence | 缺测试证据被质量门驳回并登记缺陷 |
| 跨模块闭环 | 13 passed |
| 最终验收 | 12/12 通过（跳过 CI 核验） |

分工作块测试：

```bash
cd b01-spec-planner && python -m pytest -q
cd ../b02-workflow-agent && python -m unittest discover -s tests
cd .. && python -m pytest b03/b03_implementation -q
cd b04-agent-integration && python -m pytest -q
cd ../b06-quality-consensus && python -m pytest -q && python -m tests.smoke
cd ../frontend && npm run build && npm run lint && npm run test
```

| 工作块 | 最近结果 |
|---|---|
| B01 | 54 passed |
| B02 | 225 tests OK |
| B03 | 57 passed |
| B04 | 685 passed、1 skipped（可选 Docker 集成测试） |
| B06 | 80 passed；smoke PASS |
| 前端 | Node 22.12.0 下 26 tests、build、lint 通过 |

## 3. 课堂演示路径

### 3.1 启动统一服务

```bash
cd frontend
npm ci
npm run build

cd ../b02-workflow-agent
python -m backend.app --host 127.0.0.1 --port 7100
```

浏览器打开 `http://127.0.0.1:7100/`。页面、B02 API、任务编排接口和预览都在同一个端口。

### 3.2 从想法到任务 DAG

1. 进入「项目主理人」，输入一个想法，创建讨论运行。
2. 点击「运行到下一个控制点」，展示 A—H 阶段、四角色观点、异议和立场。
3. 到 Agent 确认点后，由四角色共识发布 R1。
4. 查看「需求与方案」中的需求文档、设计规格六块和基线卡。
5. 进入第二阶段，从设计规格启动任务运行。
6. 在「编排与执行」点击「推进一步」或「运行至完成」，展示依赖放行和九态变化。
7. 展示暂停、继续、中止和任务详情。
8. 打开「观测与回溯」查看模型调用工件、时间轴和事件回放。
9. 打开「需求讨论」展示圆桌：点名、追问、要求举证、发起辩论。

### 3.3 模拟与真实

- 「模拟推演」展示真实控制器/编排器生成的历史快照，只读。
- 「真实接口」需要 B02 地址和 `TASK-RUN-...` 编号；连接失败时明确报错，不回退模拟数据。
- 真实 runner 需要配置模型 Key，并以 `--execution-mode runner` 启动；缺模型时明确失败。

## 4. 可展示的证据链

| 证据 | 位置/入口 |
|---|---|
| R1 与设计规格基线 | 基线卡：`baseline_id` / revision / 父链 / SHA-256 |
| 设计规格六块 | 「需求与方案」技术说明 |
| 计划版本与 CAS | `PATCH /api/task-plans/{id}`，旧计划保留 |
| 任务尝试与重试 | 任务详情、`task_attempts` |
| 事件与回放 | 「编排与执行」事件流、`POST /replay` |
| 产物与哈希 | 交付物列表、`work/deliverables/<run_id>/` |
| 质量门 | B06 ACCEPT / REJECT、缺陷登记 |
| 观测与模型调用 | 「观测与回溯」、`/api/task-runs/{id}/observations` |
| 执行圆桌 | 任务级留言与 Agent 回复 |
| 案例台账 | `docs/CASES.md` |

## 5. 诚实边界

答辩时建议主动说明：

1. **当前案例最高为 C2，C3 待补。** 活动报名 C3 已撤；D5 与 Qwen 归档是真实执行证据，但不满足 C3 的“讨论产出 + runner + 浏览器核心交互”口径。
2. **教材案例语义评审仍是 `PENDING_AGENT_REVIEW`。** 不能把结构通过说成语义通过。
3. **阶段一语义验收依赖归档。** 本机 `verify_stage1.py` 可以读到本地运行；干净 clone 默认会失败，需要用 `--archive` 提供 PASSED 运行 JSON。
4. **B04 Windows 时序测试已加固。** 本机全量 685 passed / 1 skipped；可选 Docker 集成测试因未配置镜像而跳过。
5. **前端本地环境。** 本机系统 Node 22.11 低于要求的 22.12；已使用 Node 22.12.0 完成 26 tests、build、lint 验证，建议本机升级或使用 `nvm use`。
6. **生成代码的 `candidate_commit` 不是 Git commit。** 默认 runner 使用内容哈希；`GitWorkspaceSource` 只读取真实 Git 工作区，不创建提交或合并分支。

## 6. 交付前待办

- [x] 使用 Node 22.12.0 完成前端 build / lint / test（本机系统 Node 仍 22.11，建议升级）。
- [x] 加固 B04 Windows 时序测试（事件门控 + 轮询）。
- [ ] 为阶段一语义验收入库一份 PASSED 运行归档；CI 目前只跑 `--structure-only`。历史合成案例快照保存在个人归档分支 `archive/b-stage1-synthetic-20261203`，不作为当前团队验收依据。
- [ ] 决定 C3 方案：恢复活动案例，或重新登记一个“讨论产出规格 + runner + 浏览器核心交互”的案例。
- [x] 更新 `CASES.md` / `HOMEWORK_SCOPE.md` / `STAGE2_STATUS.md` 的当前数字与边界。
- [ ] 确认所有改动已合并到 `main`（本次文档、测试与 CI 修改已整理到个人分支 `feat/b-delivery-closeout`，待团队合并）。

## 7. 三分钟讲法

> 我们做的不是校园失物招领系统，而是一个通用的多智能体软件工程工作流平台。用户给出想法后，多个 Agent 完成需求讨论并形成 R1 和设计规格；系统再把规格分解成任务 DAG，由编排器推进执行，独立质量门核验测试证据，最后在工作台展示执行过程、观测数据和回溯。平台强调全链路可追溯、模拟与真实分离、无人工审批门，换一个领域只需要换规格和测试适配器。
