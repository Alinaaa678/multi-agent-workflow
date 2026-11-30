"""B 对 A 的新增修改要求：动态澄清、模型可插拔、意见写回、R1 终态、语义评审、可视化证据。"""

from __future__ import annotations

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
