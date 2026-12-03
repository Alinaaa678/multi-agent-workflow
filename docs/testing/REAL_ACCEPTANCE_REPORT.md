# 真实模型（REAL）验收报告

> 本报告只记录真实模型与真实 runner 的结果。CI、一键闭环和模拟编排仍属于 TEST，不能替代 REAL；浏览器静态打开也不能替代核心交互验收。

## 1. 验收口径

REAL 验收必须显式配置模型 Key，并以 `--execution-mode runner` 启动服务。真实模型不可用时必须报错，不得静默回退 mock。

案例从 C2 升到 C3 必须同时满足：

1. 规格来自真实讨论，基线含 `generation_source=llm` 与可追溯 R1；
2. 任务由 `execution_mode=runner` 执行，提交事件明确为 `simulated=false`；
3. 产生真实网页文件，事件回放与快照一致；
4. 在浏览器中实际操作核心功能，而不只是检查 HTTP 200 或静态文本。

## 2. 校园二手教材交换平台：真实设计复审

| 字段 | 实际结果 |
|---|---|
| 真实讨论 run_id | `RUN-71011FF33D` |
| 模型 | DeepSeek `deepseek-chat`（OpenAI-compatible） |
| R1 | `R1-9a279b38511a`，`CONFIRMED`，四角色确认 |
| 原基线 | `BL-RUN-71011FF33D` |
| 最新可复核细化基线 | `BL-RUN-71011FF33D-r6`，revision 6，父链指向 `BL-RUN-71011FF33D-r5` |
| 最新细化基线 SHA-256 | `fbe3ef91b386266aa8f8b1ca5060e3820417548dcf071da1f716e7bdf3d58c15` |
| 结构评审 | `PASSED` |
| 语义评审 | `PENDING_AGENT_REVIEW`；四个角色均真实签核，不把签核数量等同于通过 |
| 模型调用 | 证据快照登记 180 次，均属于上述真实讨论运行 |
| usage 合计 | 输入 2201544 tokens；输出 329181 tokens |
| 用户插话 | 两条消息分别在 INTAKE、DIVERGE 阶段边界消费，保留 `consumed_at` 与 `applied_to` |

真实细化已生成具体操作、错误码、操作级字段边界、响应信封、数据模型和非功能约束。请求字段使用 `op_id.request.<field>` 绑定到具体操作，同名字段在发布与查询操作中的必填性不会互相覆盖；模型重复使用的操作编号按确定顺序唯一化，并保留 `model_op_id`。带旧风险的修订按单条需求分为操作段与数据模型段，大旧数据模型进一步按单实体生成，未变化实体由系统确定性保留；同名实体经真实模型合并且不得丢失字段或需求引用，恢复调用仍缺字段时从原始模型定义补齐并登记来源。复审会收到上一轮风险与签核并逐项核对。

r2、r3、r4、r5 与最新可复核 r6 的真实语义结论均保留为 `PENDING_AGENT_REVIEW`，没有把历史失败改写成通过。r6 的主要剩余风险是：列表鉴权与限流／审计顺序不一致；跨操作 blocked 错误码与状态机冲突；`REPORT_DETAIL_INVALID` 状态码及 `REPORT_REASON_INVALID` 登记不一致；`OP-R3-DETAIL` 等引用未闭合；联系方式默认可见性与显式授权语义不完整；审计查询枚举未覆盖全部动作；缺失字段响应结构、掩码算法及撮合完成边界不完整；未实测占位值与证据状态未完全分离。完整签核理由与风险见 `campus-textbook-exchange.evidence.json`。

2026-12-01 早期一次 r6 修订因 DeepSeek 返回 HTTP 402 `insufficient_balance_error` 而中止；后续真实调用成功生成上述 r6。之后的 r7 尝试先后遇到 HTTP 503 `Service is too busy`、同名 `AuditLog` 合并连续漏字段、R5 数据模型段在 4096 与 8192 tokens 下输出截断；采用单实体修订后，又在跨批合并时发现 `REPORT_DETAIL_INVALID` 的 422／400 定义冲突。上述 r7 尝试均未生成 r7 基线，也未覆盖 r6 规格与证据；技术失败不作为语义通过或业务失败的证据。

该案例保持 **C2**。r6 重新执行的 mock 消费验证为 `TASK-RUN-94710369`：44/44 任务成功、345 个事件、DAG 44 节点 / 442 边、回放一致。静态检查仍发现 `OP-R3-DETAIL` 与 `OP-R6` 两个悬空操作引用。mock 只证明下游可消费 r6 规格，不构成真实网页证据，也不消除上述语义风险。

### 复审候选（2026-12-03）

``python workflow_runtime/prepare_textbook_review.py`` 从已归档的 r6 准备独立运行 JSON 和未发布的候选规格。
候选补齐详情接口、列表鉴权与限流顺序、联系方式授权、举报错误码、审计枚举、撮合状态和未实测指标规则。
确定性结构检查通过，mock 下游运行 45/45 项通过且回放一致。候选状态为 ``PENDING_AGENT_REVIEW``，等待四角色真实复审。
原 r6 运行、哈希和签核作为候选的来源。

## 3. 校园活动报名与签到工具：真实 runner 与浏览器

最终成功运行不覆盖旧失败历史。`TASK-RUN-C3-20261130112341` 的阻断证据保存在 `work/_validation/campus-activity-signup.failed-TASK-RUN-C3-20261130112341.json`；`TASK-RUN-C3-20261130134157` 的最终交付质量失败证据保存在 `work/_validation/campus-activity-signup.failed-TASK-RUN-C3-20261130134157.final-delivery-quality.json`。后者记录了 T21 网络/截断技术恢复后成功，以及 T23 最终 `CHECKS_FAILED`；业务/质量失败没有被技术恢复绕过。

| 字段 | 实际结果 |
|---|---|
| 真实讨论来源 | `RUN-577464C9A0` |
| 输入基线 | `BL-RUN-577464C9A0`，`generation_source=llm` |
| 输入基线 SHA-256 | `079af8fedbf3a872f84b80fc780e4454be4915707ff749888c5e43253ae045c3` |
| 真实 runner run_id | `TASK-RUN-C3-20261130151957` |
| 计划与执行 | `PLAN-project-13b8f32d-v1.0`；23/23 任务 `SUCCEEDED`；`simulated=false` |
| 事件与回放 | 182 个事件；`consistent=true`；无 mismatches |
| 模型调用 | DeepSeek `deepseek-chat`，24 次 |
| usage 合计 | 输入 380507 tokens；输出 49475 tokens |
| 产物 | 24 个当前交付文件；逐个 SHA-256 见 `campus-activity-signup.c3.json` |
| 原始 `index.html` SHA-256 | `8d3a74ee3e2203178bce22ec801a4a549ccdf979108fc3c79038850859ffc61a` |
| 集成补丁后 `index.html` SHA-256 | `cf99cb3d556b13c083a6148f0ab2b4d2e909c73124eb2e638ce50f2b6529cd4e` |
| 预览 | `http://127.0.0.1:7100/preview/TASK-RUN-C3-20261130151957/` |
| 浏览器核心交互 | **PASS**，下表逐项实测；案例登记为 **C3** |

### 3.1 中间静态报告与最终运行时证据的边界

T22 的原始 JSON 报告保持不改：它是对中间候选产物的静态审查，`runtime=UNVERIFIED`，两个静态用例 FAIL，并列出 6 个开放 blocker。该报告不能被改写成通过，也不能单独用来宣称最终网页可用。最终 C3 结论来自同一运行的 T23 单页交付、下述明确登记的集成补丁，以及补丁后浏览器实际操作；两类证据分别保存。

首次浏览器操作发现原始 runner 页面允许未登录用户直接进入活动列表，不满足 R1。随后仅对未入库的 T23 `index.html` 施加 **Agent 辅助的 runner 后集成补丁**：未登录访问非登录页时跳转统一登录并保存原目标，登录后返回；学生访问汇总时回到活动列表并提示仅组织者可查看。原始 T23 事件及产物哈希不变，补丁后哈希单独登记，不把补丁伪装成模型原始输出。

### 3.2 补丁后浏览器逐项实测

| 需求 | 实际操作 | 观察结果 | 结论 |
|---|---|---|---|
| R1 | 未登录点击“创建活动”；组织者登录 | 回到统一登录并提示先登录；登录成功后返回创建活动原目标页 | PASS |
| R1 / R6 | 学生点击“汇总” | 回到活动列表，提示“仅组织者可查看报名与签到汇总” | PASS |
| R2 | 空表单提交；创建 ACT-003 与已截止的 ACT-004 | 显示活动名称、人数上限、截止时间、开始时间四项错误；创建后列表展示人数上限与截止时间 | PASS |
| R3 | 学生 1 报名 ACT-003 | 报名成功，列表显示已报名 1 / 上限 1 | PASS |
| R3 | 学生 1 报名 ACT-004 | 拒绝并提示“已超过报名截止时间” | PASS |
| R3 | 学生 2 在满员时报名 ACT-003 | 拒绝并提示“人数已达上限 1” | PASS |
| R5 | 组织者给当时未报名的学生 2 签到 | 拒绝并提示“该学生未报名此活动” | PASS |
| R4 | 学生 1 取消 ACT-003；学生 2 再报名 | 学生 1 的记录显示“已取消”；学生 2 随后报名成功，证明名额已释放 | PASS |
| R5 | 组织者给学生 2 连续签到两次 | 首次“签到成功”；第二次提示“已签到，请勿重复核验” | PASS |
| R6 | 组织者查询 ACT-003 汇总 | 报名人数 1、签到人数 1、未签到 0、未签到名单无 | PASS |
| R7 | 组织者查询 ACT-003 审计 | 学生 1 报名/取消、学生 2 报名、组织者签到共 4 条，均带操作者与时间 | PASS |
| R7 | 学生 1 查询同一活动审计 | 仅显示学生 1 自己的报名与取消记录，不出现学生 2 | PASS |

限制：通过的是本地内存单页演示的核心交互，不是生产系统验收；真实 SSO、后端持久化、并发、性能与其他未测边界仍不宣称通过。机器可读逐项记录、初始问题、补丁类型与当前产物哈希见 `campus-activity-signup.c3.json`。

## 4. 复现步骤

```powershell
# 1) 启动统一服务；另在 7100 页面保存并启用有效模型 Key
cd b02-workflow-agent
python -m backend.app --host 127.0.0.1 --port 7100 --execution-mode runner

# 2) 在仓库根目录运行；真实调用会产生模型费用
# 复用已确认的真实教材讨论，只重跑设计细化与语义复审
$env:TEXTBOOK_EXISTING_RUN_ID = "RUN-71011FF33D"
python workflow_runtime/run_real_c2_textbook.py

# 3) 创建全新的活动真实运行
python workflow_runtime/run_real_c3_activity.py
```

服务中断后可设置 `C3_EXISTING_RUN_ID` 恢复同一活动运行；不得为“干净成功证据”覆盖失败记录。本报告的原始执行证据位于 `work/_validation/`，入库案例证据仅保存可复现记录与产物哈希，大体积网页产物本身默认不入库。
