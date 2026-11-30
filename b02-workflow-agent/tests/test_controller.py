from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.adapters import ROLES, LocalAgentGateway, RequirementGateway
from backend.controller import DiscussionController
from backend.errors import InvalidTransition, WorkflowError
from backend.exporter import export_run
from backend.store import BlackboardStore


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=ROOT)
        self.store = BlackboardStore(Path(self.temporary.name) / "data")
        self.controller = DiscussionController(self.store)

    def tearDown(self):
        self.temporary.cleanup()

    def create(self, scenario="normal", max_rounds=2):
        return self.controller.create_run("构建一个可验证的通用产品协作流程", "首期不收集敏感信息", scenario, max_rounds)

    def test_normal_flow_publishes_r1_without_human_gate(self):
        run = self.create()
        seen_statuses = []
        for _ in range(20):
            run = self.controller.run_until_control_point(run["run_id"])
            seen_statuses.append(run["status"])
            if run["status"] in ("COMPLETED", "STOPPED", "BLOCKED"):
                break
        self.assertNotIn("WAITING_HUMAN", seen_statuses)
        self.assertEqual("COMPLETED", run["status"])
        self.assertEqual("COMPLETED", run["stage"])
        self.assertEqual(4, len(run["blackboard"]["claims"]))
        self.assertEqual(4, len(run["blackboard"]["signoffs"]))
        self.assertEqual("R1", run["blackboard"]["r1"]["version"])
        self.assertEqual("CONFIRMED", run["blackboard"]["r1"]["status"])
        self.assertEqual(list(ROLES), run["blackboard"]["r1"]["confirmed_by"])
        self.assertTrue(self.controller.replay(run["run_id"])["passed"])

    def test_independent_divergence_uses_four_isolated_roles(self):
        gateway = LocalAgentGateway()
        calls = []
        original = gateway.independent

        def observe(idea, constraints, scenario, extra_context=None, run_id=""):
            calls.append((idea, constraints, scenario))
            return original(idea, constraints, scenario, extra_context, run_id=run_id)

        gateway.independent = observe
        controller = DiscussionController(self.store, agents=gateway)
        run = controller.create_run("任意产品想法")
        controller.step(run["run_id"])
        run = controller.step(run["run_id"])
        self.assertEqual(1, len(calls))
        self.assertEqual({item["role"] for item in run["blackboard"]["claims"]}, set(ROLES))
        self.assertTrue(all("首轮未读取其他角色答案" in item["reason"] for item in run["blackboard"]["claims"]))

    def test_value_conflict_auto_debates_and_records_tradeoff(self):
        run = self.create("value_conflict")
        run = self.controller.run_until_control_point(run["run_id"])
        self.assertNotEqual("WAITING_HUMAN", run["status"])
        self.assertEqual("COMPLETED", run["status"])
        high = next(item for item in run["blackboard"]["objections"] if item["severity"] == "high")
        self.assertIn(high["status"], ("responded", "resolved"))
        self.assertIsNotNone(high["resolution_ref"])
        decisions = run["blackboard"]["decisions"]
        self.assertTrue(any(item.get("kind") == "tradeoff" for item in decisions))
        self.assertTrue(any(item.get("decided_by") == "agent:auto" for item in decisions))
        self.assertIn("AUTO_DEBATE", [event["type"] for event in run["events"]])
        self.assertTrue(self.controller.replay(run["run_id"])["passed"])

    def test_budget_exhaustion_stops_without_fake_consensus(self):
        run = self.create("budget_exhaustion", max_rounds=2)
        run = self.controller.run_until_control_point(run["run_id"])
        self.assertEqual("STOPPED", run["status"])
        self.assertEqual("EVALUATE", run["stage"])
        self.assertGreater(run["latest_consensus"]["open_count"], 0)
        self.assertIsNone(run["blackboard"]["r1"])
        self.assertIn("BUDGET_STOPPED", [event["type"] for event in run["events"]])
        self.assertTrue(self.controller.replay(run["run_id"])["passed"])
        with self.assertRaises(InvalidTransition):
            self.controller.confirm_requirements(run["run_id"])

    def test_pause_resume_preserves_checkpoint(self):
        run = self.create()
        run = self.controller.pause(run["run_id"])
        self.assertEqual("PAUSED", run["status"])
        with self.assertRaises(InvalidTransition):
            self.controller.step(run["run_id"])
        run = self.controller.resume(run["run_id"])
        self.assertEqual("READY", run["status"])
        self.assertEqual("INTAKE", run["stage"])
        run = self.controller.step(run["run_id"])
        self.assertEqual("DIVERGE", run["stage"])
        self.assertTrue(self.controller.replay(run["run_id"])["passed"])

    def test_agent_failure_blocks_without_inventing_claims(self):
        run = self.create("agent_failure")
        run = self.controller.run_until_control_point(run["run_id"])
        self.assertEqual("BLOCKED", run["status"])
        self.assertEqual("DIVERGE", run["stage"])
        self.assertEqual([], run["blackboard"]["claims"])
        self.assertIn("RUN_BLOCKED", [event["type"] for event in run["events"]])

    def test_invalid_role_output_is_blocked(self):
        class BrokenGateway(LocalAgentGateway):
            def independent(self, idea, constraints, scenario, extra_context=None, run_id=""):
                return super().independent(idea, constraints, "normal", extra_context, run_id=run_id)[:3]

        controller = DiscussionController(self.store, agents=BrokenGateway())
        run = controller.create_run("任意产品想法")
        controller.step(run["run_id"])
        run = controller.step(run["run_id"])
        self.assertEqual("BLOCKED", run["status"])
        self.assertIn("四个不同角色", run["failure"]["message"])

    def test_store_reload_and_replay_match_checkpoint(self):
        run = self.create()
        run = self.controller.run_until_control_point(run["run_id"])
        reloaded = DiscussionController(self.store).get(run["run_id"])
        self.assertEqual(run["stage"], reloaded["stage"])
        self.assertEqual(run["events"], reloaded["events"])
        replay = self.controller.replay(run["run_id"])
        self.assertEqual(replay["replayed_state"], replay["checkpoint_state"])
        self.assertEqual(len(run["events"]), replay["event_count"])

    def test_export_contains_design_and_honest_boundaries(self):
        run = self.create()
        run = self.controller.run_until_control_point(run["run_id"])
        report = export_run(run, self.controller.replay(run["run_id"]), "markdown")
        self.assertIn("## 阶段迁移表", report["content"])
        self.assertIn("## 控制伪代码", report["content"])
        self.assertIn("停止、暂停或等待人类均不等于共识通过", report["content"])
        self.assertIn("## 已确认 R1", report["content"])

    def test_create_run_rejects_unknown_mode(self):
        with self.assertRaises(WorkflowError):
            self.controller.create_run("构建未知模式演示", mode="turbo")

    def test_full_mode_publishes_r1(self):
        run = self.controller.create_run("构建完整模式演示", mode="full")
        run = self.controller.run_until_control_point(run["run_id"])
        self.assertEqual("full", run["mode"])
        self.assertEqual("COMPLETED", run["status"])
        self.assertEqual("CONFIRMED", run["blackboard"]["r1"]["status"])
        self.assertNotIn("STAGE_SKIPPED", [event["type"] for event in run["events"]])

    def test_simplified_mode_skips_proposal_review(self):
        run = self.controller.create_run("构建简化模式演示", mode="simplified")
        run = self.controller.run_until_control_point(run["run_id"])
        self.assertEqual("COMPLETED", run["status"])
        skipped_event = next(event for event in run["events"] if event["type"] == "STAGE_SKIPPED")
        self.assertIn("PROPOSAL_REVIEW", skipped_event["payload"]["skipped"])
        self.assertNotIn(
            "PROPOSAL_REVIEW",
            [event["after"]["stage"] for event in run["events"]],
        )
        self.assertIsNotNone(run["blackboard"]["r1"])
        self.assertEqual("CONFIRMED", run["blackboard"]["r1"]["status"])

    def test_minimal_mode_completes_within_three_steps(self):
        run = self.controller.create_run("构建极简模式演示", mode="minimal")
        for _ in range(3):
            run = self.controller.step(run["run_id"])
        self.assertEqual("COMPLETED", run["status"])
        self.assertEqual("COMPLETED", run["stage"])
        skipped_event = next(event for event in run["events"] if event["type"] == "STAGE_SKIPPED")
        self.assertEqual(
            ["CRITIQUE", "EVALUATE", "PROPOSAL_REVIEW", "HUMAN_CONFIRMATION"],
            skipped_event["payload"]["skipped"],
        )
        self.assertIsNotNone(run["blackboard"]["r1"])
        self.assertEqual("CONFIRMED", run["blackboard"]["r1"]["status"])
        self.assertTrue(self.controller.replay(run["run_id"])["passed"])

    @staticmethod
    def _r1_draft():
        return {
            "requirements": [{"req_id": "R-01", "priority": "must", "acceptance": ["结果可验证"]}],
            "generation_source": "test",
            "signoffs": [
                {"role": role, "stance": "Agree", "reason": "已复核需求与验收条件。"}
                for role in ROLES
            ],
        }

    def test_publish_rejects_missing_role(self):
        draft = self._r1_draft()
        draft["signoffs"] = draft["signoffs"][:-1]
        with self.assertRaises(WorkflowError):
            RequirementGateway.publish(draft, list(ROLES))

    def test_publish_rejects_disagree(self):
        draft = self._r1_draft()
        draft["signoffs"][0]["stance"] = "Disagree"
        with self.assertRaises(WorkflowError):
            RequirementGateway.publish(draft, list(ROLES))

    def test_publish_records_roles_in_confirmed_by(self):
        r1 = RequirementGateway.publish(self._r1_draft(), list(ROLES))
        self.assertEqual(list(ROLES), r1["confirmed_by"])
        self.assertEqual("CONFIRMED", r1["status"])
        self.assertTrue(all(item["status"] == "CONFIRMED" for item in r1["requirements"]))

    def test_publish_creates_stable_content_addressed_r1_baseline(self):
        first = RequirementGateway.publish(self._r1_draft(), list(ROLES))
        second = RequirementGateway.publish(self._r1_draft(), list(reversed(ROLES)))
        self.assertRegex(first["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(f"R1-{first['sha256'][:12]}", first["r1_id"])
        self.assertEqual(1, first["revision"])
        self.assertIsNone(first["parent_r1_id"])
        self.assertEqual(first["sha256"], second["sha256"])
        self.assertEqual(first["r1_id"], second["r1_id"])

        changed_draft = self._r1_draft()
        changed_draft["requirements"][0]["acceptance"] = ["结果必须由浏览器实测验证"]
        changed = RequirementGateway.publish(changed_draft, list(ROLES))
        self.assertNotEqual(first["sha256"], changed["sha256"])
        self.assertNotEqual(first["r1_id"], changed["r1_id"])


if __name__ == "__main__":
    unittest.main()
