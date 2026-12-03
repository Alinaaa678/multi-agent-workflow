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

`python workflow_runtime/prepare_textbook_review.py` 从已归档的 r6 准备独立运行 JSON 和未发布的候选规格。
候选补齐详情接口、列表鉴权与限流顺序、联系方式授权、举报错误码、审计枚举、撮合状态和未实测指标规则。
确定性结构检查通过，mock 下游运行 45/45 项通过且回放一致。候选状态为 ``PENDING_AGENT_REVIEW``，等待四角色真实复审。
原 r6 运行、哈希和签核作为候选的来源。

## 3. 复现步骤

```powershell
# 1) 启动统一服务；另在 7100 页面保存并启用有效模型 Key
cd b02-workflow-agent
python -m backend.app --host 127.0.0.1 --port 7100 --execution-mode runner

# 2) 在仓库根目录运行；真实调用会产生模型费用
# 复用已确认的真实教材讨论，只重跑设计细化与语义复审
$env:TEXTBOOK_EXISTING_RUN_ID = "RUN-71011FF33D"
python workflow_runtime/run_real_c2_textbook.py
```
