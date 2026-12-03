from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.requirement_disambiguation import disambiguate  # noqa: E402


def req(req_id, description, acceptance=None):
    return {"req_id": req_id, "description": description, "acceptance": acceptance or []}


class DisambiguationTests(unittest.TestCase):
    def test_permission_any_member(self):
        result = disambiguate([req("R2", "任务支持状态流转，任意成员可一键切换状态。")])
        cats = {d["category"] for d in result["decisions"]}
        self.assertIn("permission_scope", cats)
        self.assertEqual([], result["unresolved"])

    def test_permission_conflict_is_unresolved(self):
        result = disambiguate([
            req("R2", "任意成员可切换任务状态。"),
            req("R7", "管理员的成员两级；成员仅可操作自己相关任务。"),
        ])
        self.assertEqual(1, len(result["unresolved"]))
        self.assertEqual("permission_conflict", result["unresolved"][0]["category"])
        self.assertEqual({"R2", "R7"}, set(result["unresolved"][0]["applies_to"]))

    def test_view_scope_is_not_a_permission_restriction(self):
        result = disambiguate([
            req("R1", "成员可创建任务。"),
            req("R3", "我的任务视图仅看到自己负责的未完成任务。"),
        ])
        self.assertEqual([], result["unresolved"])

    def test_state_scope_undefined(self):
        result = disambiguate([req("R3", "按负责人展示当前成员未完成任务。")])
        cats = {d["category"] for d in result["decisions"]}
        self.assertIn("state_scope", cats)

    def test_isolation_strategy(self):
        result = disambiguate([req("R1", "团队数据必须隔离，跨团队不可见。")])
        decision = next(d for d in result["decisions"] if d["category"] == "isolation_strategy")
        self.assertEqual("uniform_404", decision["value"]["policy"])

    def test_reference_error_map(self):
        result = disambiguate([req("R1", "创建任务时必须指定负责人。")])
        decision = next(d for d in result["decisions"] if d["category"] == "reference_error_map")
        self.assertEqual(404, decision["value"]["not_found"])
        self.assertEqual(403, decision["value"]["not_in_team"])

    def test_clean_requirement_has_no_decisions(self):
        result = disambiguate([req("RX", "系统需要输出一张帮助海报。")])
        self.assertEqual([], result["decisions"])
        self.assertEqual([], result["unresolved"])

    def test_summary_counts(self):
        result = disambiguate([
            req("R1", "团队隔离，创建任务需指定负责人。"),
            req("R2", "任意成员可切换状态。"),
        ])
        self.assertGreaterEqual(result["summary"]["decisions"], 2)
        for decision in result["decisions"]:
            self.assertTrue(decision["decision_id"].startswith("DD-"))
            self.assertTrue(decision["overridable"])
            self.assertEqual("default", decision["confidence"])


if __name__ == "__main__":
    unittest.main()
