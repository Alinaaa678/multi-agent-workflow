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
        self.calls.append({"system": system, "user": user, "context": context})
        if "需求分析 Agent" in system:
            import json

            answers = json.loads(user).get("answers") or []
            return {
                "problem": "围绕校园失物招领形成可评审 MVP",
                "assumptions": ["使用频率待验证"],
                "open_questions": [f"第 {len(answers) + 1} 轮：请确认隐私边界与失败处理要求。"],
                "needs_more_context": len(answers) < 1,
            }
        if "语义评审 Agent" in system:
            return {
                "status": "PASSED",
                "summary": "四角色完成语义评审，需求与设计条目一致。",
                "signoffs": [
                    {"role": role, "stance": "Agree", "reason": f"{role} 已复核语义一致性。"}
                    for role in ROLES
                ],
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

    def test_incomplete_semantic_review_cannot_pass(self):
        spec = r1_to_design_spec(self.completed_run(), self.history)
        reviewed = apply_semantic_review(spec, {
            "semantic_status": "PASSED",
            "signoffs": [],
            "review_source": "llm",
            "reviewed_sha256": "abc",
        })
        self.assertEqual("PENDING_AGENT_REVIEW", reviewed["design_review"]["semantic_status"])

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
