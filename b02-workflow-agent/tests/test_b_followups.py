"""B 对 A 的新增修改要求：动态澄清、模型可插拔、意见写回、R1 终态、语义评审、可视化证据。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT.parent
for candidate in (ROOT, REPO / "b03"):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from backend.adapters import ROLES, LocalAgentGateway, RequirementGateway  # noqa: E402
from backend.controller import DiscussionController  # noqa: E402
from backend.errors import InvalidTransition, WorkflowError  # noqa: E402
from backend.phase_bridge import apply_semantic_review, r1_to_design_spec  # noqa: E402
from backend.store import BlackboardStore  # noqa: E402
from b03_implementation.baseline_history import BaselineHistory  # noqa: E402
from b03_implementation.conversation import ConversationStore  # noqa: E402


class FakeLLM:
    def __init__(self):
        self.calls = []

    def enabled(self):
        return True

    def complete_json(self, *, system, user, context=None):
        import json

        payload = json.loads(user)
        role = (context or {}).get("role")
        self.calls.append({"system": system, "user": user, "context": context})
        if "软件工程需求分析 Agent" in system:
            return {
                "requirements": [
                    {
                        "req_id": "REQ-01",
                        "title": "发布失物信息",
                        "description": "用户可以发布并查询物品信息。",
                        "priority": "Must",
                        "actor": "发布者",
                        "preconditions": ["发布者已登录"],
                        "main_flow": ["填写物品标题并提交", "保存并返回物品编号"],
                        "exception_flows": ["标题缺失时提示修改"],
                        "acceptance": ["标题不超过 80 字且必填", "发布后可以按编号查询"],
                        "constraints": ["仅使用测试账号"] if payload.get("user_context") else [],
                    },
                    {
                        "req_id": "REQ-02",
                        "description": "用户可以提交认领申请并保护联系方式。",
                        "priority": "Must",
                        "acceptance": ["未授权用户不能查看联系方式", "申请状态变化可追踪"],
                    },
                ],
                "scope": {"goals": ["让用户查询失物"], "target_users": ["校内用户"], "out_of_scope": ["跨校信息交换"]},
                "open_questions": ["待明确物品照片数上限"],
            }
        if "需求分析 Agent" in system:
            answers = payload.get("answers") or []
            return {
                "problem": "围绕校园失物招领形成可评审 MVP",
                "assumptions": ["使用频率待验证"],
                "open_questions": [f"第 {len(answers) + 1} 轮：请确认隐私边界与失败处理要求。"],
                "needs_more_context": len(answers) < 1,
            }
        if "独立发散" in system:
            return {
                "claim": f"{role} 的独立范围建议",
                "reason": "只依据输入和本角色职责形成观点。",
                "evidence": "当前只有用户输入，没有外部事实证据。",
                "assumptions": ["首期范围仍需验证"],
                "impact": "影响 Proposal 的范围和验证计划。",
            }
        if (context or {}).get("node_id") == "OBJECTION_GUIDANCE":
            return {"suggestions": [{
                "objection_id": item["objection_id"],
                "plain_summary": "要看看用户能否顺利走完核心流程。",
                "proposal": "先用测试账号走一遍最小流程，保留实际使用频率作为待验证假设。",
                "check": "上线前核对试用日志与访谈记录。",
            } for item in payload["objections"]]}
        if "结构化批判" in system:
            round_number = int(payload.get("round") or 1)
            resolving = round_number > 1
            owned_ids = [
                item["objection_id"] for item in payload.get("objections", [])
                if item.get("status") == "open" and item.get("guidance") and item["raised_by"] == role
            ] if resolving else []
            return {
                "objections": [] if resolving or role != "质疑者" else [{
                    "target_id": "C001",
                    "category": "fact",
                    "content": "目标用户与使用频率缺少事实证据。",
                    "severity": "medium",
                    "evidence": "当前没有用户调研记录。",
                    "status": "open",
                }],
                "resolved_ids": owned_ids,
                "resolution_reasons": dict.fromkeys(owned_ids, "原型范围限定为测试账号，使用频率留待上线前核实。"),
                "stance": {
                    "stance": "Agree" if resolving else "Conditional",
                    "reason": "上一轮异议已回应。" if resolving else "需要补充验证条件。",
                },
            }
        if "Proposal 起草 Agent" in system:
            return {"proposal": "背景与目标：形成可验证的校园失物招领最小流程。MVP：发布、查询和认领。风险：隐私、越权与错误状态。验证计划：以验收条件、角色评审和失败用例核对结果，保留未验证假设。"}
        if "独立审阅 Proposal" in system:
            return {"stance": "Agree", "reason": f"{role} 已阅读方案、异议和决定，确认满足本角色审阅要求。"}
        if "设计契约细化" in system:
            operations = []
            data_model = []
            for requirement in payload["requirements"]:
                req_id = requirement["req_id"]
                request_fields = [{
                    "name": "title", "type": "string", "required": True,
                    "bounds": {"min_length": 1, "max_length": 80}, "source": "acceptance",
                }]
                response_fields = [
                    {"name": "id", "type": "string"},
                    {"name": "title", "type": "string"},
                    {"name": "status", "type": "string"},
                ]
                operations.append({
                    "op_id": f"OP-{req_id}", "name": f"manage{req_id.replace('-', '')}",
                    "method": "POST", "path": f"/api/items/{req_id.lower()}",
                    "authenticated": True, "req_refs": [req_id],
                    "request_fields": request_fields, "response_fields": response_fields,
                    "required": ["title"], "status": 201, "data": "object",
                })
                data_model.append({
                    "entity": f"Item{req_id.replace('-', '')}", "req_refs": [req_id],
                    "fields": [
                        {"name": "id", "type": "string", "pk": True},
                        {"name": "title", "type": "string", "pk": False},
                        {"name": "status", "type": "string", "pk": False},
                    ],
                    "relations": [], "indexes": ["id", "status"],
                })
            return {
                "contract": {
                    "operations": operations,
                    "errors": {"ITEM_INVALID": 400, "ITEM_NOT_FOUND": 404},
                    "field_bounds": {"title": {
                        "type": "string", "min_length": 1, "max_length": 80,
                        "required": True, "source": "acceptance",
                    }},
                    "response_envelope": {
                        "data": "object|null",
                        "error": {"code": "string", "message": "string"}, "meta": {},
                    },
                    "data_model": data_model,
                    "nonfunctional": ["所有写接口需鉴权", "状态变化保留审计记录"],
                },
                "summary": "补齐具体字段、状态与错误契约。",
            }
        if "设计语义评审" in system:
            return {
                "status": "PASSED",
                "stance": "Agree",
                "reason": f"{role} 已复核语义一致性。",
                "summary": "需求、设计条目与接口契约一致。",
                "risks": [],
            }
        raise AssertionError(f"未预期的模型调用：{system[:40]}")


class BFollowUpTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=ROOT)
        data_dir = Path(self.temporary.name) / "data"
        data_dir.mkdir(parents=True)
        self.llm = FakeLLM()
        self.conversation = ConversationStore(data_dir / "conversation.db")
        self.history = BaselineHistory(data_dir / "baseline-history.db")
        self.controller = DiscussionController(
            BlackboardStore(data_dir),
            agents=LocalAgentGateway(self.llm),
            on_event=None,
            conversation=self.conversation,
            baseline_history=self.history,
        )

    def tearDown(self):
        self.temporary.cleanup()

    def completed_run(self, mode="full", idea="构建校园失物招领平台"):
        run = self.controller.create_run(idea, "隐私与失败路径必须可验证", mode=mode)
        return self.controller.run_until_control_point(run["run_id"])

    def test_dynamic_clarification_uses_previous_answer(self):
        run = self.controller.create_run("构建校园失物招领平台")
        first = self.controller.clarify(run["run_id"])
        second = self.controller.clarify(run["run_id"], "首期只允许校内实名用户使用。")
        self.assertIn("第 1 轮", first["blackboard"]["open_questions"][0])
        self.assertIn("第 2 轮", second["blackboard"]["open_questions"][0])
        self.assertEqual(2, len(second["blackboard"]["clarification_history"]))
        self.assertTrue(all(item["generation_source"] == "llm" for item in second["blackboard"]["clarification_history"]))

    def test_pluggable_model_source_is_recorded(self):
        run = self.controller.create_run("构建校园失物招领平台")
        run = self.controller.step(run["run_id"])
        self.assertEqual("llm", run["blackboard"]["generation_sources"]["request_framing"])
        self.assertTrue(any(call["context"].get("role") == "产品经理" for call in self.llm.calls))

    def test_user_feedback_has_response_and_concrete_writeback(self):
        run = self.controller.create_run("构建校园失物招领平台")
        self.controller.add_message(run["run_id"], "隐私范围应覆盖公开列表字段。")
        run = self.controller.step(run["run_id"])
        decision = run["blackboard"]["decisions"][-1]
        self.assertIn("已收到用户意见", decision["response"])
        self.assertTrue(decision["applied_to"].startswith("BL-"))
        self.assertEqual(
            decision["applied_to"],
            self.conversation.list(run["run_id"])[0]["applied_to"],
        )
        run = self.controller.run_until_control_point(run["run_id"])
        spec = r1_to_design_spec(run, self.history)
        self.assertEqual(spec["baseline"]["baseline_id"], decision["applied_to"])

    def test_architect_proposes_before_roles_review_and_requirements_receive_user_feedback(self):
        self.controller.requirements = RequirementGateway(self.llm)
        run_id = self.controller.create_run("构建校园失物招领平台")["run_id"]
        feedback = "首期演示仅使用测试账号。"
        self.controller.add_message(run_id, feedback)
        run = self.controller.run_until_control_point(run_id)
        self.assertEqual("COMPLETED", run["status"])
        objection = run["blackboard"]["objections"][0]
        self.assertIn("试用日志", objection["guidance"]["check"])
        self.assertEqual("resolved", objection["status"])
        self.assertIn("质疑者复核", objection["response"])
        events = [event["type"] for event in run["events"]]
        self.assertLess(events.index("OBJECTION_GUIDANCE_PREPARED"), events.index("CRITIQUE_LOOP"))
        self.assertNotIn("WAITING_HUMAN", [event["after"]["status"] for event in run["events"]])
        requirement_call = next(call for call in self.llm.calls if "软件工程需求分析 Agent" in call["system"])
        self.assertIn(feedback, json.loads(requirement_call["user"])["user_context"])
        r1 = run["blackboard"]["r1"]
        self.assertIn("待明确物品照片数上限", r1["scope"]["open_questions"])
        self.assertIn("填写物品标题并提交", r1["requirements"][0]["main_flow"])
        proposal_review = next(call for call in self.llm.calls if "独立审阅 Proposal" in call["system"])
        self.assertIn("标题缺失时提示修改", json.loads(proposal_review["user"])["requirements_draft"]["requirements"][0]["exception_flows"])
        spec = r1_to_design_spec(run, self.history)
        self.assertEqual(r1["sha256"], spec["baseline"]["r1_sha256"])
        self.assertIn("仅使用测试账号", spec["requirements"][0]["constraints"])

    def test_reconsider_uses_existing_discussion_and_rejects_stale_request(self):
        run_id = self.controller.create_run("构建设备预约工具", max_rounds=1)["run_id"]
        stopped = self.controller.run_until_control_point(run_id)
        self.assertEqual("STOPPED", stopped["status"])
        self.assertIsNone(stopped["blackboard"]["r1"])
        event_id = stopped["events"][-1]["event_id"]
        completed = self.controller.recover(run_id, event_id)
        self.assertEqual("COMPLETED", completed["status"])
        self.assertEqual(stopped["events"], completed["events"][:len(stopped["events"])])
        self.assertEqual(2, completed["max_rounds"])
        self.assertTrue(self.controller.replay(run_id)["passed"])
        with self.assertRaisesRegex(InvalidTransition, "状态已更新"):
            self.controller.recover(run_id, event_id)

    def test_bad_critique_schema_retries_only_the_failed_role(self):
        original = self.llm.complete_json
        attempts = []

        def response(**kwargs):
            context = kwargs.get("context") or {}
            if context.get("node_id") == "CRITIQUE":
                payload = json.loads(kwargs["user"])
                attempts.append((context["role"], bool(payload.get("schema_error"))))
                if payload["round"] == 1 and context["role"] == "用户研究员" and not payload.get("schema_error"):
                    return {"objections": {}}
            return original(**kwargs)

        with patch.object(self.llm, "complete_json", side_effect=response):
            run = self.completed_run()
        self.assertEqual("COMPLETED", run["status"])
        self.assertEqual([("用户研究员", True)], [attempt for attempt in attempts if attempt[1]])

    def test_fast_modes_publish_r1_and_design_spec(self):
        for mode in ("simplified", "minimal"):
            with self.subTest(mode=mode):
                run = self.completed_run(mode=mode)
                self.assertIsNotNone(run["blackboard"]["r1"])
                self.assertEqual("CONFIRMED", run["blackboard"]["r1"]["status"])
                spec = r1_to_design_spec(run, self.history)
                self.assertEqual("PASSED", spec["design_review"]["structural_status"])
                self.assertEqual("PENDING_AGENT_REVIEW", spec["design_review"]["semantic_status"])

    def test_semantic_status_only_passes_after_agent_review(self):
        run = self.completed_run()
        before = r1_to_design_spec(run, self.history)
        self.assertEqual("PENDING_AGENT_REVIEW", before["design_review"]["semantic_status"])
        reviewed = self.controller.semantic_review(run["run_id"])
        self.assertEqual("PASSED", reviewed["design_review"]["semantic_status"])
        self.assertTrue(reviewed["design_review"]["semantic_review"]["reviewed_sha256"])
        stale = r1_to_design_spec(run, self.history)
        stale["requirements"][0]["title"] = "评审后被改写的需求"
        stale_review = apply_semantic_review(stale, reviewed["design_review"]["semantic_review"])
        self.assertEqual("PENDING_AGENT_REVIEW", stale_review["design_review"]["semantic_status"])

    def test_design_refinement_creates_parented_baseline_and_supports_review(self):
        run = self.completed_run()
        before = r1_to_design_spec(run, self.history)
        refined = self.controller.refine_design(run["run_id"])
        self.assertEqual(2, refined["baseline"]["revision"])
        self.assertEqual(before["baseline"]["baseline_id"], refined["baseline"]["parent_baseline_id"])
        self.assertEqual("llm", refined["design_refinement"]["generation_source"])
        self.assertNotIn("payload", refined["contract"]["field_bounds"])
        self.assertNotIn("semantic_review", run["blackboard"])
        reviewed = self.controller.semantic_review(run["run_id"])
        self.assertEqual("PASSED", reviewed["design_review"]["semantic_status"])
        self.assertEqual(refined["baseline"]["baseline_id"], reviewed["baseline"]["baseline_id"])
        refinement_calls = [call for call in self.llm.calls if "设计契约细化" in call["system"]]
        self.assertEqual((len(before["requirements"]) + 1) // 2, len(refinement_calls))
        self.assertTrue(all(len(json.loads(call["user"])["requirements"]) <= 2 for call in refinement_calls))
        self.assertEqual(run["run_id"], refinement_calls[0]["context"]["run_id"])

    def _disambiguated_run(self):
        run = self.completed_run()
        requirement = run["blackboard"]["r1"]["requirements"][0]
        requirement["description"] = "任意成员可创建任务并按负责人查看，跨团队数据不可见。"
        requirement["acceptance"] = ["未完成任务可按状态筛选", "标题不超过 80 字且必填"]
        self.controller.store.save(run)
        return run

    def test_controller_override_decision_records_event_and_resets(self):
        run = self._disambiguated_run()
        before = r1_to_design_spec(run, self.history)
        decision_id = before["design_decisions"][0]["decision_id"]

        updated = self.controller.override_design_decision(run["run_id"], decision_id, {
            "value": {"manage": "仅管理员", "status_switch": "仅负责人"},
            "reason": "团队确认权限收窄",
            "resolution": "permission_matrix",
        })

        decision = next(item for item in updated["design_decisions"] if item["decision_id"] == decision_id)
        self.assertEqual("user:override", decision["source"])
        self.assertEqual("confirmed", decision["confidence"])
        self.assertEqual("团队确认权限收窄", decision["override_reason"])
        self.assertNotEqual(before["baseline"]["sha256"], updated["baseline"]["sha256"])
        self.assertEqual(2, updated["baseline"]["revision"])
        stored = self.controller.store.get(run["run_id"])
        self.assertNotIn("design_refinement", stored["blackboard"])
        self.assertNotIn("semantic_review", stored["blackboard"])
        self.assertEqual("DESIGN_DECISION_OVERRIDDEN", stored["events"][-1]["type"])

        reset = self.controller.override_design_decision(run["run_id"], decision_id, {"reset": True})

        reset_decision = next(item for item in reset["design_decisions"] if item["decision_id"] == decision_id)
        self.assertTrue(reset_decision["source"].startswith("rule:"))
        stored_after = self.controller.store.get(run["run_id"])
        self.assertNotIn("design_decision_overrides", stored_after["blackboard"])
        self.assertEqual("DESIGN_DECISION_RESET", stored_after["events"][-1]["type"])

    def test_override_requires_reason_and_known_decision(self):
        run = self._disambiguated_run()
        before = r1_to_design_spec(run)
        decision_id = before["design_decisions"][0]["decision_id"]

        with self.assertRaises(WorkflowError) as missing_reason:
            self.controller.override_design_decision(run["run_id"], decision_id, {"value": {}})
        self.assertEqual(400, missing_reason.exception.status)

        with self.assertRaises(WorkflowError) as unknown:
            self.controller.override_design_decision(
                run["run_id"], "DD-99", {"value": {}, "reason": "未知裁决"},
            )
        self.assertEqual(404, unknown.exception.status)

    def test_controller_feeds_previous_semantic_review_to_refinement_and_review(self):
        run = self.completed_run()
        self.controller.semantic_review(run["run_id"])
        stored = self.controller.store.get(run["run_id"])
        previous = stored["blackboard"]["semantic_review"]
        refinement_risk = "REQ-01：旧版实体的创建入口尚未闭合。"
        previous.update({
            "semantic_status": "PENDING_AGENT_REVIEW",
            "status": "PENDING_AGENT_REVIEW",
            "risks": [refinement_risk],
        })
        self.controller.store.save(stored)

        self.controller.refine_design(run["run_id"])
        refinement_calls = [
            call for call in self.llm.calls
            if call["context"].get("node_id") == "DESIGN_REFINEMENT"
        ]
        self.assertEqual(len(run["blackboard"]["r1"]["requirements"]), len(refinement_calls))
        for call in refinement_calls:
            payload = json.loads(call["user"])
            self.assertIn(refinement_risk, payload["previous_semantic_risks"])
            self.assertTrue(payload["two_part_output"])
            self.assertEqual(
                "PENDING_AGENT_REVIEW",
                payload["structural_review"]["semantic_status"],
            )
            self.assertEqual(8192, call["context"]["max_tokens"])
        model_calls = [
            call for call in self.llm.calls
            if call["context"].get("node_id") == "DESIGN_MODEL_REFINEMENT"
        ]
        self.assertEqual(len(refinement_calls), len(model_calls))
        self.assertTrue(all(call["context"]["max_tokens"] == 8192 for call in model_calls))

        review_risk = "REQ-02：上一轮隐私风险仍需逐项复核。"
        previous["risks"] = [review_risk]
        stored = self.controller.store.get(run["run_id"])
        stored["blackboard"]["semantic_review"] = previous
        self.controller.store.save(stored)
        before_review_calls = len([
            call for call in self.llm.calls if "设计语义评审" in call["system"]
        ])
        self.controller.semantic_review(run["run_id"])
        review_calls = [
            call for call in self.llm.calls if "设计语义评审" in call["system"]
        ][before_review_calls:]
        self.assertEqual(4, len(review_calls))
        for call in review_calls:
            payload = json.loads(call["user"])
            structural_review = payload["structural_review"]
            self.assertIn(review_risk, structural_review["semantic_review"]["risks"])
            self.assertIn(review_risk, payload["previous_semantic_risks"])
            self.assertTrue(payload["previous_semantic_signoffs"])
            self.assertEqual("PENDING_AGENT_REVIEW", structural_review["semantic_status"])

    def test_design_refinement_batches_at_most_two_requirements(self):
        spec = {
            "title": "分批契约测试",
            "requirements": [
                {"req_id": f"R{index}", "title": f"需求 {index}", "description": f"需求 {index}",
                 "acceptance": ["标题不超过 80 字且必填"]}
                for index in range(1, 6)
            ],
            "contract": {}, "design_review": {},
            "phase1_source": {"run_id": "RUN-REFINE-BATCH"},
        }
        result = LocalAgentGateway(self.llm).refine_design(spec)
        calls = [call for call in self.llm.calls if "设计契约细化" in call["system"]]
        self.assertEqual(3, len(calls))
        payloads = [json.loads(call["user"]) for call in calls]
        self.assertTrue(all(len(payload["requirements"]) <= 2 for payload in payloads))
        self.assertEqual({}, payloads[0]["shared_definitions"]["field_bounds"])
        expected_first = {
            f"OP-R{index}.request.title": {
                "type": "string", "min_length": 1, "max_length": 80,
                "required": True, "source": "acceptance", "operation_ref": f"OP-R{index}",
            }
            for index in (1, 2)
        }
        self.assertEqual(expected_first, payloads[1]["shared_definitions"]["field_bounds"])
        self.assertEqual(4, len(payloads[2]["shared_definitions"]["field_bounds"]))
        self.assertIn("op_id.request.field", calls[1]["system"])
        self.assertEqual(
            {f"R{index}" for index in range(1, 6)},
            {ref for operation in result["contract"]["operations"] for ref in operation["req_refs"]},
        )
        self.assertTrue(all(
            field.get("bound_ref", "").startswith(operation["op_id"] + ".request.")
            for operation in result["contract"]["operations"]
            for field in operation["request_fields"]
        ))

    def test_refinement_and_review_prompts_carry_design_decisions(self):
        decision = {
            "decision_id": "DD-01", "category": "permission_scope", "applies_to": ["R1"],
            "question": "权限主体如何统一？", "resolution": "permission_matrix",
            "value": {"manage": "管理员"}, "source": "rule:permission_scope.default",
            "confidence": "default", "overridable": True,
        }
        spec = {
            "title": "消歧输入",
            "requirements": [{
                "req_id": "R1", "title": "成员可创建任务", "description": "成员可创建任务",
                "acceptance": ["标题不超过 80 字且必填"],
            }],
            "contract": {}, "design_review": {},
            "phase1_source": {"run_id": "RUN-DECISION-INPUT"},
            "design_decisions": [decision],
            "disambiguation": {"unresolved": [], "summary": {"decisions": 1}},
        }
        gateway = LocalAgentGateway(self.llm)

        gateway.refine_design(spec)
        refinement_calls = [call for call in self.llm.calls if "设计契约细化" in call["system"]]
        self.assertTrue(refinement_calls)
        for call in refinement_calls:
            payload = json.loads(call["user"])
            self.assertEqual("DD-01", payload["design_decisions"][0]["decision_id"])
            self.assertIn("design_decisions", call["system"])

        gateway.semantic_review(spec)
        review_calls = [call for call in self.llm.calls if "设计语义评审" in call["system"]]
        self.assertEqual(4, len(review_calls))
        for call in review_calls:
            payload = json.loads(call["user"])
            self.assertEqual("DD-01", payload["design_decisions"][0]["decision_id"])

    def test_refinement_carries_previous_semantic_feedback_and_shared_model(self):
        risk = "技术架构师：R3 引用的 OP-R3-DETAIL 未登记；状态字段缺少枚举，重复实体字段不一致。"
        signoff = {
            "role": "技术架构师", "stance": "Disagree",
            "reason": risk, "generation_source": "llm",
        }
        spec = {
            "title": "旧语义意见闭环",
            "requirements": [
                {"req_id": f"R{index}", "title": f"需求 {index}", "acceptance": ["状态可验证"]}
                for index in range(1, 4)
            ],
            "contract": {
                "operations": [
                    {"op_id": "OP-OLD-R1", "req_refs": ["R1"], "request_fields": []},
                    {"op_id": "OP-OLD-R2", "req_refs": ["R2"], "request_fields": []},
                ],
                "data_model": [
                    {"entity": "OldR1", "req_refs": ["R1"]},
                    {"entity": "OldR2", "req_refs": ["R2"]},
                ],
            },
            "design_review": {
                "structural_status": "PASSED",
                "semantic_review": {"risks": [risk], "signoffs": [signoff]},
            },
            "phase1_source": {"run_id": "RUN-SEMANTIC-FEEDBACK"},
        }
        result = LocalAgentGateway(self.llm).refine_design(spec)
        refinement_calls = [
            call for call in self.llm.calls
            if call["context"].get("node_id") == "DESIGN_REFINEMENT"
        ]
        payloads = [json.loads(call["user"]) for call in refinement_calls]
        self.assertEqual(3, len(payloads))
        self.assertTrue(all(len(payload["requirements"]) == 1 for payload in payloads))
        self.assertTrue(all(payload["two_part_output"] for payload in payloads))
        model_calls = [
            call for call in self.llm.calls
            if call["context"].get("node_id") == "DESIGN_MODEL_REFINEMENT"
        ]
        self.assertEqual(3, len(model_calls))
        self.assertTrue(all(call["context"]["max_tokens"] == 8192 for call in model_calls))
        self.assertTrue(all(call["context"]["max_tokens"] == 8192 for call in refinement_calls))
        self.assertTrue(all("未受本批修订影响的实体由系统原样保留" in call["system"] for call in model_calls))
        self.assertTrue(all(payload["previous_semantic_risks"] == [risk] for payload in payloads))
        self.assertTrue(all(payload["previous_semantic_signoffs"] == [signoff] for payload in payloads))
        self.assertEqual([[], [], ["OP-R3-DETAIL"]], [
            payload["required_new_operation_ids"] for payload in payloads
        ])
        self.assertEqual(["OP-OLD-R1"], [item["op_id"] for item in payloads[0]["current_contract"]["operations"]])
        self.assertEqual(["OldR1"], [item["entity"] for item in payloads[0]["current_contract"]["data_model"]])
        self.assertTrue(all("semantic_review" not in payload["structural_review"] for payload in payloads))
        self.assertEqual([], payloads[0]["shared_definitions"]["data_model"])
        self.assertEqual(
            ["OldR1", "ItemR1"],
            [item["entity"] for item in payloads[1]["shared_definitions"]["data_model"]],
        )
        self.assertTrue({"OldR1", "OldR2"} <= {
            item["entity"] for item in result["contract"]["data_model"]
        })
        self.assertIn("bounds.enum", self.llm.calls[0]["system"])

    def test_large_existing_model_is_refined_one_entity_per_call(self):
        class SingleEntityLLM(FakeLLM):
            def complete_json(self, *, system, user, context=None):
                if (context or {}).get("node_id") == "DESIGN_MODEL_REFINEMENT":
                    self.calls.append({"system": system, "user": user, "context": context})
                    payload = json.loads(user)
                    target = payload["target_entity"]
                    return {"contract": {
                        "data_model": [{
                            "entity": target, "req_refs": ["R1"],
                            "fields": [{"name": "id", "type": "string", "pk": True}],
                            "relations": [], "indexes": ["id"],
                        }],
                        "nonfunctional": [f"{target} 验收计划"] if payload["generate_nonfunctional"] else [],
                    }, "summary": "单实体修订"}
                return super().complete_json(system=system, user=user, context=context)

        spec = {
            "title": "大模型分段",
            "requirements": [{"req_id": "R1", "title": "治理", "acceptance": ["状态可验证"]}],
            "contract": {"data_model": [
                {"entity": name, "req_refs": ["R1"], "fields": [], "relations": [],
                 "indexes": [], "padding": "x" * 2500}
                for name in ("Report", "AuditLog")
            ]},
            "design_review": {"semantic_review": {"risks": ["R1 枚举需要修订"]}},
            "phase1_source": {"run_id": "RUN-SINGLE-ENTITY"},
        }
        llm = SingleEntityLLM()
        result = LocalAgentGateway(llm).refine_design(spec)
        calls = [call for call in llm.calls if call["context"].get("node_id") == "DESIGN_MODEL_REFINEMENT"]
        payloads = [json.loads(call["user"]) for call in calls]
        self.assertEqual(["Report", "AuditLog"], [item["target_entity"] for item in payloads])
        self.assertEqual([True, False], [item["generate_nonfunctional"] for item in payloads])
        self.assertTrue(all(len(item["current_data_model"]) == 1 for item in payloads))
        self.assertTrue(all("【单实体修订】" in call["system"] for call in calls))
        self.assertEqual(["Report", "AuditLog"], [
            item["entity"] for item in result["contract"]["data_model"]
        ])
        self.assertEqual(["Report 验收计划"], result["contract"]["nonfunctional"])

    def test_duplicate_entities_are_reconciled_without_losing_traceability(self):
        class DuplicateEntityLLM(FakeLLM):
            def __init__(self):
                super().__init__()
                self.reconciliation_calls = 0

            def complete_json(self, *, system, user, context=None):
                if "同名实体合并" in system:
                    payload = json.loads(user)
                    self.reconciliation_calls += 1
                    self.calls.append({"system": system, "user": user, "context": context})
                    fields = [
                        {"name": "id", "type": "string", "pk": True},
                        {"name": "title", "type": "string", "pk": False},
                        {"name": "status", "type": "string", "pk": False,
                         "bounds": {"enum": ["published", "completed"]}},
                    ]
                    # 两次真实合并都漏字段，验证最后会从原始模型定义确定性补齐。
                    fields = fields[:-1]
                    if self.reconciliation_calls > 1:
                        assert payload["missing_fields"] == ["status"]
                    return {
                        "entity": {
                            "entity": payload["entity_name"], "req_refs": [], "fields": fields,
                            "relations": [], "indexes": ["id"],
                        },
                        "summary": "合并字段与状态。",
                    }
                result = super().complete_json(system=system, user=user, context=context)
                if "设计契约细化" in system:
                    result["contract"]["data_model"][1]["entity"] = "ItemR1"
                return result

        spec = {
            "title": "共享实体合并",
            "requirements": [
                {"req_id": "R1", "title": "发布", "acceptance": ["标题必填"]},
                {"req_id": "R2", "title": "查询", "acceptance": ["标题可筛选"]},
            ],
            "contract": {}, "design_review": {},
            "phase1_source": {"run_id": "RUN-ENTITY-RECONCILIATION"},
        }
        llm = DuplicateEntityLLM()
        result = LocalAgentGateway(llm).refine_design(spec)
        self.assertEqual(2, llm.reconciliation_calls)
        entities = result["contract"]["data_model"]
        self.assertEqual(1, len(entities))
        self.assertEqual("ItemR1", entities[0]["entity"])
        self.assertEqual(["R1", "R2"], entities[0]["req_refs"])
        self.assertEqual(["id", "title", "status"], [
            field["name"] for field in entities[0]["fields"]
        ])
        self.assertEqual({
            "source": "original_model_definitions", "fields": ["status"],
        }, entities[0]["field_recovery"])

    def test_refinement_output_failures_retry_once_with_compact_request(self):
        from backend.errors import AgentExecutionError

        for first_error in (
            "模拟大模型输出达到 max_tokens 上限",
            "模拟大模型输出不是合法 JSON: 缺少右括号",
        ):
            with self.subTest(first_error=first_error):
                class TruncatedOnceLLM(FakeLLM):
                    def __init__(self):
                        super().__init__()
                        self.truncated = False

                    def complete_json(self, *, system, user, context=None):
                        if "设计契约细化" in system and not self.truncated:
                            self.truncated = True
                            self.calls.append({"system": system, "user": user, "context": context})
                            raise AgentExecutionError(first_error)
                        return super().complete_json(system=system, user=user, context=context)

                llm = TruncatedOnceLLM()
                spec = {
                    "title": "输出预算恢复",
                    "requirements": [{"req_id": "R1", "title": "发布", "acceptance": ["标题必填"]}],
                    "contract": {}, "design_review": {},
                    "phase1_source": {"run_id": "RUN-REFINEMENT-RECOVERY"},
                }
                result = LocalAgentGateway(llm).refine_design(spec)
                self.assertEqual(1, len(result["contract"]["operations"]))
                calls = [call for call in llm.calls if "设计契约细化" in call["system"]]
                self.assertEqual(2, len(calls))
                recovery = json.loads(calls[1]["user"])
                self.assertIn("max_tokens", recovery["output_budget_recovery"])
                self.assertIn("不是合法 JSON", recovery["output_budget_recovery"])
                self.assertIn("输出预算恢复", calls[1]["system"])

    def test_same_field_name_preserves_operation_specific_requiredness(self):
        class ContextualLLM(FakeLLM):
            def complete_json(self, *, system, user, context=None):
                result = super().complete_json(system=system, user=user, context=context)
                if "设计契约细化" in system:
                    for operation in result["contract"]["operations"]:
                        required = operation["op_id"] != "OP-R2"
                        operation["request_fields"][0]["required"] = required
                    result["contract"]["field_bounds"]["title"]["required"] = False
                return result

        spec = {
            "title": "操作级必填性",
            "requirements": [
                {"req_id": "R1", "title": "发布", "acceptance": ["标题必填"]},
                {"req_id": "R2", "title": "查询", "acceptance": ["标题可选筛选"]},
            ],
            "contract": {}, "design_review": {},
            "phase1_source": {"run_id": "RUN-CONTEXTUAL-BOUNDS"},
        }
        result = LocalAgentGateway(ContextualLLM()).refine_design(spec)
        bounds = result["contract"]["field_bounds"]
        self.assertTrue(bounds["OP-R1.request.title"]["required"])
        self.assertFalse(bounds["OP-R2.request.title"]["required"])
        operations = {item["op_id"]: item for item in result["contract"]["operations"]}
        self.assertEqual("OP-R2.request.title", operations["OP-R2"]["request_fields"][0]["bound_ref"])

        class AlreadyScopedLLM(FakeLLM):
            def complete_json(self, *, system, user, context=None):
                result = super().complete_json(system=system, user=user, context=context)
                if "设计契约细化" in system:
                    raw = result["contract"]["field_bounds"].pop("title")
                    for operation in result["contract"]["operations"]:
                        field = operation["request_fields"][0]
                        bound_ref = f"{operation['op_id']}.request.title"
                        field["bound_ref"] = bound_ref
                        result["contract"]["field_bounds"][bound_ref] = dict(raw)
                return result

        scoped = LocalAgentGateway(AlreadyScopedLLM()).refine_design(spec)
        self.assertEqual(
            {"OP-R1.request.title", "OP-R2.request.title"},
            set(scoped["contract"]["field_bounds"]),
        )
        self.assertTrue(all(
            operation["request_fields"][0]["bound_ref"] in scoped["contract"]["field_bounds"]
            for operation in scoped["contract"]["operations"]
        ))

    def test_duplicate_operation_ids_are_unique_before_scoping_field_bounds(self):
        class DuplicateOperationLLM(FakeLLM):
            def __init__(self, qualified):
                super().__init__()
                self.qualified = qualified

            def complete_json(self, *, system, user, context=None):
                result = super().complete_json(system=system, user=user, context=context)
                if "设计契约细化" in system:
                    bounds = result["contract"]["field_bounds"].pop("title")
                    key = "OP-R3.request.title" if self.qualified else "title"
                    result["contract"]["field_bounds"][key] = bounds
                    for index, operation in enumerate(result["contract"]["operations"]):
                        operation["op_id"] = "OP-R3"
                        operation["request_fields"][0]["required"] = index == 0
                return result

        spec = {
            "title": "重复操作编号",
            "requirements": [
                {"req_id": "R1", "title": "发布", "acceptance": ["标题必填"]},
                {"req_id": "R2", "title": "查询", "acceptance": ["标题可选筛选"]},
            ],
            "contract": {}, "design_review": {},
            "phase1_source": {"run_id": "RUN-DUPLICATE-OP"},
        }
        for qualified in (False, True):
            with self.subTest(qualified=qualified):
                result = LocalAgentGateway(DuplicateOperationLLM(qualified)).refine_design(spec)
                operations = result["contract"]["operations"]
                self.assertEqual(["OP-R3", "OP-R3-2"], [item["op_id"] for item in operations])
                self.assertNotIn("model_op_id", operations[0])
                self.assertEqual("OP-R3", operations[1]["model_op_id"])
                self.assertEqual(
                    ["OP-R3.request.title", "OP-R3-2.request.title"],
                    [item["request_fields"][0]["bound_ref"] for item in operations],
                )
                bounds = result["contract"]["field_bounds"]
                self.assertEqual({"OP-R3.request.title", "OP-R3-2.request.title"}, set(bounds))
                self.assertTrue(bounds["OP-R3.request.title"]["required"])
                self.assertFalse(bounds["OP-R3-2.request.title"]["required"])
                self.assertEqual("OP-R3-2", bounds["OP-R3-2.request.title"]["operation_ref"])

    def test_generic_design_refinement_is_rejected_without_new_baseline(self):
        from backend.errors import AgentExecutionError

        run = self.completed_run()
        before = r1_to_design_spec(run, self.history)

        class GenericLLM(FakeLLM):
            def complete_json(self, *, system, user, context=None):
                result = super().complete_json(system=system, user=user, context=context)
                if "设计契约细化" in system:
                    for operation in result["contract"]["operations"]:
                        field = operation["request_fields"][0]
                        field["name"] = "payload"
                        field["source"] = "default"
                    bounds = result["contract"]["field_bounds"].pop("title")
                    bounds["source"] = "default"
                    result["contract"]["field_bounds"]["payload"] = bounds
                return result

        self.controller.agents.llm_client = GenericLLM()
        with self.assertRaisesRegex(AgentExecutionError, "REFINED_FIELD_CONCRETENESS"):
            self.controller.refine_design(run["run_id"])
        after = r1_to_design_spec(run, self.history)
        self.assertEqual(before["baseline"]["baseline_id"], after["baseline"]["baseline_id"])
        self.assertEqual(1, self.history.latest(run["run_id"])["revision"])

    def test_incomplete_semantic_review_cannot_pass(self):
        spec = r1_to_design_spec(self.completed_run(), self.history)
        reviewed = apply_semantic_review(spec, {
            "semantic_status": "PASSED",
            "signoffs": [],
            "review_source": "llm",
            "reviewed_sha256": "abc",
        })
        self.assertEqual("PENDING_AGENT_REVIEW", reviewed["design_review"]["semantic_status"])

    def test_real_model_path_uses_four_isolated_calls_and_run_ids(self):
        run = self.completed_run()
        self.assertEqual("COMPLETED", run["status"])
        divergence = [call for call in self.llm.calls if "独立发散" in call["system"]]
        self.assertEqual(set(ROLES), {call["context"]["role"] for call in divergence})
        self.assertEqual(4, len(divergence))
        self.assertTrue(all("claims" not in call["user"] for call in divergence))
        self.assertTrue(all(call["context"].get("run_id") == run["run_id"] for call in self.llm.calls))
        self.assertTrue(all(item["generation_source"] == "llm" for item in run["blackboard"]["claims"]))
        self.assertTrue(all(item["generation_source"] == "llm" for item in run["blackboard"]["signoffs"]))

    def test_enabled_model_failure_blocks_instead_of_fallback(self):
        class FailingLLM(FakeLLM):
            def complete_json(self, *, system, user, context=None):
                if "独立发散" in system:
                    raise RuntimeError("模拟真实模型连接失败")
                return super().complete_json(system=system, user=user, context=context)

        data_dir = Path(self.temporary.name) / "failed-data"
        controller = DiscussionController(
            BlackboardStore(data_dir),
            agents=LocalAgentGateway(FailingLLM()),
            conversation=ConversationStore(data_dir / "conversation.db"),
        )
        run = controller.create_run("真实失败不得回退")
        controller.step(run["run_id"])
        run = controller.step(run["run_id"])
        self.assertEqual("BLOCKED", run["status"])
        self.assertEqual("DIVERGE", run["stage"])
        self.assertEqual([], run["blackboard"]["claims"])
        self.assertIn("模拟真实模型连接失败", run["failure"]["message"])

    def test_visual_history_and_scorecard_are_available(self):
        run = self.completed_run()
        board = run["blackboard"]
        actions = [item["action"] for item in board["visual_history"]]
        self.assertIn("claims_added", actions)
        self.assertIn("critique_applied", actions)
        self.assertTrue(all("before" in item and "after" in item for item in board["visual_history"]))
        dimensions = {item["dimension"] for item in board["scorecard"]}
        self.assertEqual({"证据充分性", "角色共识", "风险处理"}, dimensions)
        self.assertTrue(all(item["reason"] for item in board["scorecard"]))


if __name__ == "__main__":
    unittest.main()
