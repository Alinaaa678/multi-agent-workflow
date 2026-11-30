"""B 对 A 的新增修改要求：动态澄清、模型可插拔、意见写回、R1 终态、语义评审、可视化证据。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT.parent
for candidate in (ROOT, REPO / "b03"):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from backend.adapters import ROLES, LocalAgentGateway  # noqa: E402
from backend.controller import DiscussionController  # noqa: E402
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
                        "description": "用户可以发布并查询物品信息。",
                        "priority": "Must",
                        "acceptance": ["标题不超过 80 字且必填", "发布后可以按编号查询"],
                    },
                    {
                        "req_id": "REQ-02",
                        "description": "用户可以提交认领申请并保护联系方式。",
                        "priority": "Must",
                        "acceptance": ["未授权用户不能查看联系方式", "申请状态变化可追踪"],
                    },
                ],
                "open_questions": [],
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
        if "结构化批判" in system:
            round_number = int(payload.get("round") or 1)
            resolving = round_number > 1
            return {
                "objections": [] if resolving or role != "质疑者" else [{
                    "target_id": "C001",
                    "category": "fact",
                    "content": "目标用户与使用频率缺少事实证据。",
                    "severity": "medium",
                    "evidence": "当前没有用户调研记录。",
                    "status": "open",
                }],
                "resolved_ids": [
                    item["objection_id"] for item in payload.get("objections", [])
                    if item.get("status") in ("open", "responded")
                ] if resolving else [],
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
