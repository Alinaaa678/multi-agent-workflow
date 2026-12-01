from __future__ import annotations

import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT.parent
B03_ROOT = REPO / "b03"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(B03_ROOT))

from b03_implementation.conversation import ConversationStore  # noqa: E402
from backend.controller import DiscussionController  # noqa: E402
from backend.store import BlackboardStore  # noqa: E402


class ConversationBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=ROOT)
        data_dir = Path(self.temporary.name) / "data"
        self.conversation = ConversationStore(data_dir / "conversation.db")
        self.controller = DiscussionController(
            BlackboardStore(data_dir),
            conversation=self.conversation,
        )

    def tearDown(self):
        self.temporary.cleanup()

    def test_message_insert_does_not_advance_stage(self):
        run = self.controller.create_run("插入消息不改变状态")
        before = (run["stage"], run["status"])
        message = self.controller.add_message(run["run_id"], "首期优先隐私与可控成本。")
        current = self.controller.get(run["run_id"])
        self.assertEqual(before, (current["stage"], current["status"]))
        self.assertIsNone(message["consumed_at"])
        pending = self.conversation.pending(run["run_id"])
        self.assertEqual([message["message_id"]], [item["message_id"] for item in pending])
        self.assertIsNone(pending[0]["consumed_at"])

    def test_message_is_consumed_at_stage_boundary_and_recorded(self):
        run = self.controller.create_run("阶段边界消费用户插话")
        message = self.controller.add_message(run["run_id"], "请优先覆盖失败路径。")
        run = self.controller.step(run["run_id"])
        stored = self.controller.list_messages(run["run_id"])
        self.assertEqual(1, len(stored))
        self.assertIsNotNone(stored[0]["consumed_at"])
        self.assertTrue(stored[0]["applied_to"].startswith("BL-"))
        self.assertEqual(stored[0]["applied_to"], run["blackboard"]["decisions"][-1]["applied_to"])
        self.assertIn("请优先覆盖失败路径。", run["blackboard"]["user_context"])
        self.assertTrue(any(
            item.get("source_message_id") == message["message_id"]
            for item in run["blackboard"]["decisions"]
        ))
        self.assertIn("MESSAGES_CONSUMED", [event["type"] for event in run["events"]])

    def test_multiple_messages_are_consumed_once(self):
        run = self.controller.create_run("多条插话只消费一次")
        first = self.controller.add_message(run["run_id"], "关注权限边界。")
        second = self.controller.add_message(run["run_id"], "补充成本上限。")
        run = self.controller.run_until_control_point(run["run_id"])
        self.assertEqual([], self.conversation.pending(run["run_id"]))
        consumed = [item["message_id"] for item in self.controller.list_messages(run["run_id"])]
        self.assertEqual({first["message_id"], second["message_id"]}, set(consumed))
        self.assertTrue(all(item["consumed_at"] for item in self.controller.list_messages(run["run_id"])))
    def _roundtable_step(self, action, target_role="技术架构师", content=None):
        run = self.controller.create_run(f"圆桌指令 {action}")
        message = self.controller.add_roundtable_message(
            run["run_id"],
            action,
            content or f"请{target_role}补充{action}。",
            target_role,
        )
        run = self.controller.step(run["run_id"])
        return run, message

    def test_roundtable_call_on_records_target_stance(self):
        run, message = self._roundtable_step(
            "call_on",
            content="[圆桌:call_on] 请技术架构师说明失败处理边界。",
        )
        self.assertIn("ROUNDTABLE_CALL_ON", [event["type"] for event in run["events"]])
        self.assertTrue(any(
            item["role"] == "技术架构师" and "圆桌点名发言" in item["reason"]
            for item in run["blackboard"]["stances"]
        ))
        stored = self.controller.list_messages(run["run_id"])[0]
        self.assertEqual(message["message_id"], stored["message_id"])
        self.assertIsNotNone(stored["consumed_at"])
        self.assertNotEqual("WAITING_HUMAN", run["status"])

    def test_roundtable_follow_up_adds_open_question(self):
        run, _ = self._roundtable_step("follow_up", content="请补充目标用户证据。")
        self.assertIn("ROUNDTABLE_FOLLOW_UP", [event["type"] for event in run["events"]])
        self.assertTrue(any("圆桌追问" in item for item in run["blackboard"]["open_questions"]))
        self.assertNotEqual("WAITING_HUMAN", run["status"])

    def test_roundtable_demand_evidence_adds_high_objection(self):
        run, _ = self._roundtable_step("demand_evidence", target_role="质疑者", content="请给出成本证据。")
        self.assertIn("ROUNDTABLE_DEMAND_EVIDENCE", [event["type"] for event in run["events"]])
        self.assertTrue(any(
            item["category"] == "fact" and item["severity"] == "high" and "圆桌索取证据" in item["content"]
            for item in run["blackboard"]["objections"]
        ))
        self.assertNotEqual("WAITING_HUMAN", run["status"])

    def test_roundtable_debate_records_disagree(self):
        run, _ = self._roundtable_step("debate", target_role="质疑者", content="反对当前范围判断。")
        self.assertIn("ROUNDTABLE_DEBATE", [event["type"] for event in run["events"]])
        self.assertTrue(any(
            item["role"] == "质疑者" and item["stance"] == "Disagree" and "圆桌辩论" in item["reason"]
            for item in run["blackboard"]["stances"]
        ))
        self.assertNotEqual("WAITING_HUMAN", run["status"])

    def test_roundtable_debate_events_keep_replies_from_both_roles(self):
        run = self.controller.create_run("圆桌双角色回应")
        message = self.controller.add_roundtable_message(
            run["run_id"], "debate", "范围还可以缩到哪一步？", "质疑者", "user",
            opponent_role="产品经理",
        )
        run = self.controller.step(run["run_id"])
        event = next(event for event in run["events"] if event["type"] == "ROUNDTABLE_DEBATE")
        self.assertEqual(message["message_id"], event["payload"]["message_id"])
        self.assertEqual(["质疑者", "产品经理"], [reply["role"] for reply in event["payload"]["responses"]])
        self.assertTrue(all(reply["reply"] for reply in event["payload"]["responses"]))
        saved = self.controller.list_messages(run["run_id"])[0]
        self.assertEqual("产品经理", saved["opponent_role"])
        self.assertIsNotNone(saved["consumed_at"])

    def test_roundtable_can_queue_while_a_stage_is_running(self):
        run_id = self.controller.create_run("执行阶段中途插话")["run_id"]
        running = Event()
        release = Event()
        frame = self.controller.agents.frame

        def slow_frame(*args, **kwargs):
            running.set()
            if not release.wait(timeout=12):
                raise TimeoutError("测试阶段未被释放")
            return frame(*args, **kwargs)

        with patch.object(self.controller.agents, "frame", side_effect=slow_frame):
            with ThreadPoolExecutor(max_workers=2) as clients:
                in_progress = clients.submit(self.controller.step, run_id)
                try:
                    self.assertTrue(running.wait(timeout=5))
                    submitted = clients.submit(self.controller.add_roundtable_message, run_id, "follow_up", "请加入权限边界", role="user")
                    message = submitted.result(timeout=5)
                    self.assertIsNone(message["consumed_at"])
                    self.assertEqual(self.conversation.pending_count(run_id), 1)
                finally:
                    release.set()
                self.assertEqual(in_progress.result(timeout=5)["stage"], "DIVERGE")

        self.assertEqual(self.conversation.pending_count(run_id), 1)
        run = self.controller.step(run_id)
        self.assertEqual(self.conversation.pending_count(run_id), 0)
        self.assertTrue(any(event["type"] == "ROUNDTABLE_FOLLOW_UP" for event in run["events"]))

    def test_roundtable_evidence_request_preserves_claim_reference(self):
        run_id = self.controller.create_run("对指定观点要求举证")["run_id"]
        self.controller.step(run_id)
        run = self.controller.step(run_id)
        claim = run["blackboard"]["claims"][-1]
        self.controller.add_roundtable_message(
            run_id, "demand_evidence", "证据来自哪里？", claim["role"], ref_id=claim["claim_id"],
        )
        run = self.controller.step(run_id)
        self.assertEqual(claim["claim_id"], run["blackboard"]["objections"][-1]["target_id"])


if __name__ == "__main__":
    unittest.main()
