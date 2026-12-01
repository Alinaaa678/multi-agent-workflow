import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from b03_implementation.conversation import ConversationStore


class TestConversationStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ConversationStore(Path(self.tmp.name) / "conversation.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_append_creates_pending_message(self):
        message = self.store.append(run_id="RUN-1", content="首期优先隐私与可控成本。")
        self.assertIsNotNone(message["message_id"])
        self.assertIsNone(message["consumed_at"])
        pending = self.store.pending("RUN-1")
        self.assertEqual([message["message_id"]], [item["message_id"] for item in pending])

    def test_mark_consumed_records_stage_and_removes_from_pending(self):
        message = self.store.append(run_id="RUN-1", content="请补充失败路径。")
        updated = self.store.mark_consumed(message["message_id"], "CRITIQUE")
        self.assertEqual("CRITIQUE", updated["applied_to"])
        self.assertIsNotNone(updated["consumed_at"])
        self.assertEqual([], self.store.pending("RUN-1"))

    def test_list_is_newest_first_and_validates_roundtable_action(self):
        first = self.store.append(run_id="RUN-1", content="第一条")
        second = self.store.append(
            run_id="RUN-1",
            content="请架构师说明边界",
            role="产品经理",
            kind="roundtable",
            action="call_on",
            target_role="技术架构师",
        )
        rows = self.store.list("RUN-1")
        self.assertEqual(second["message_id"], rows[0]["message_id"])
        self.assertEqual(first["message_id"], rows[1]["message_id"])
        with self.assertRaises(ValueError):
            self.store.append(run_id="RUN-1", content="坏指令", kind="roundtable", action="unknown")

    def test_insertion_order_breaks_timestamp_ties(self):
        with patch(
            "b03_implementation.conversation._now",
            return_value="2026-12-01T06:17:43.000Z",
        ):
            first = self.store.append(
                run_id="RUN-1", content="先插入", message_id="MSG-ZZZZZZZZZZZZ",
            )
            second = self.store.append(
                run_id="RUN-1", content="后插入", message_id="MSG-AAAAAAAAAAAA",
            )
        self.assertEqual(
            [second["message_id"], first["message_id"]],
            [item["message_id"] for item in self.store.list("RUN-1")],
        )
        self.assertEqual(
            [first["message_id"], second["message_id"]],
            [item["message_id"] for item in self.store.pending("RUN-1")],
        )


if __name__ == "__main__":
    unittest.main()
