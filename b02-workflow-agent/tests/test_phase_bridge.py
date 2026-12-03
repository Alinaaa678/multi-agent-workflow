from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent / "b03"))

from b03_implementation.baseline_history import BaselineHistory
from backend.adapters import ROLES
from backend.controller import DiscussionController
from backend.errors import WorkflowError
from backend.phase_bridge import apply_semantic_review, normalize_priority, r1_to_design_spec
from backend.store import BlackboardStore
from workflow_runtime.canonical import design_review_hash


class PhaseBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=ROOT)
        self.store = BlackboardStore(Path(self.temporary.name) / "data")
        self.controller = DiscussionController(self.store)
        self.history = BaselineHistory(Path(self.temporary.name) / "baselines.db")

    def confirmed_run(self, idea: str = "制作一个通用协作系统"):
        run = self.controller.create_run(idea)
        run = self.controller.run_until_control_point(run["run_id"])
        return self.controller.confirm_requirements(run["run_id"], list(ROLES))

    def tearDown(self):
        self.temporary.cleanup()

    def test_unconfirmed_discussion_cannot_enter_phase_two(self):
        run = self.controller.create_run("制作一个通用协作系统")
        with self.assertRaises(WorkflowError):
            r1_to_design_spec(run)

    def test_confirmed_r1_becomes_b01_design_spec(self):
        run = self.controller.create_run("制作一个通用协作系统", "先完成 MVP")
        run = self.controller.run_until_control_point(run["run_id"])
        run = self.controller.confirm_requirements(run["run_id"], list(ROLES))

        spec = r1_to_design_spec(run)

        self.assertEqual("b01.spec.v1", spec["schema_version"])
        self.assertRegex(spec["project_id"], r"^project-[0-9a-f]{8}$")
        self.assertEqual("制作一个通用协作系统", spec["title"])
        self.assertEqual(run["run_id"], spec["phase1_source"]["run_id"])
        self.assertEqual("R1", spec["phase1_source"]["r1_version"])
        self.assertIn(spec["generation_source"], {"local-heuristic", "unknown"})
        self.assertEqual(len(run["blackboard"]["r1"]["requirements"]), len(spec["requirements"]))
        self.assertEqual(len(spec["requirements"]), len(spec["design_entries"]))
        self.assertTrue(all(item["req_refs"] for item in spec["design_entries"]))

    def test_priority_is_normalized_to_b01_contract_values(self):
        """回归：真实模型返回 P0/P1 时，桥接必须归一化为 must|should|may。

        早期实现只做 .lower()，模型一旦输出 P0，B01 的 normalize_spec 就会以
        "priority 必须是 must|should|may" 拒绝整份设计规格（HTTP 400），
        导致真实模型演示无法进入第二阶段。
        """
        run = self.controller.create_run("制作短视频软件")
        run = self.controller.run_until_control_point(run["run_id"])
        run = self.controller.confirm_requirements(run["run_id"], list(ROLES))
        # 模拟真实模型的优先级写法
        run["blackboard"]["r1"]["requirements"][0]["priority"] = "P0"
        run["blackboard"]["r1"]["requirements"][1]["priority"] = "P1"
        run["blackboard"]["r1"]["requirements"][2]["priority"] = "P2"

        spec = r1_to_design_spec(run)

        priorities = [item["priority"] for item in spec["requirements"]]
        self.assertEqual(["must", "should", "may"], priorities[:3])
        self.assertTrue(all(item in {"must", "should", "may"} for item in priorities))

    def test_priority_alias_table(self):
        cases = {
            "P0": "must", "p1": "should", "P2": "may",
            "Must": "must", "SHOULD": "should", "may": "may",
            "高": "must", "中": "should", "低": "may",
            "high": "must", "medium": "should", "low": "may",
            "must-have": "must",
            "": "must", None: "must", "unexpected": "must",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(expected, normalize_priority(raw))

    def test_contract_has_operations_for_every_requirement(self):
        spec = r1_to_design_spec(self.confirmed_run())
        operations = spec["contract"]["operations"]
        self.assertEqual(len(spec["requirements"]), len(operations))
        self.assertEqual(
            {item["req_id"] for item in spec["requirements"]},
            {ref for operation in operations for ref in operation["req_refs"]},
        )
        self.assertTrue(spec["contract"]["errors"])
        self.assertTrue(spec["contract"]["field_bounds"])
        self.assertEqual({"data", "error", "meta"}, set(spec["contract"]["response_envelope"]))
        self.assertEqual(len(spec["requirements"]), len(spec["contract"]["data_model"]))
        self.assertIn("所有写接口需鉴权", spec["contract"]["nonfunctional"])

    def test_contract_refs_nonempty(self):
        spec = r1_to_design_spec(self.confirmed_run())
        operation_ids = {item["op_id"] for item in spec["contract"]["operations"]}
        for entry in spec["design_entries"]:
            self.assertTrue(entry["contract_refs"])
            self.assertTrue(set(entry["contract_refs"]) <= operation_ids)
            self.assertNotIn("具体技术方案由设计规格评审补充", entry["rule"])

    def test_contract_is_deterministic(self):
        run = self.confirmed_run()
        first = r1_to_design_spec(run)
        second = r1_to_design_spec(run)
        self.assertEqual(
            json.dumps(first, ensure_ascii=False, sort_keys=True),
            json.dumps(second, ensure_ascii=False, sort_keys=True),
        )

    def test_baseline_has_hash_and_revision(self):
        run = self.confirmed_run()
        spec = r1_to_design_spec(run, self.history)
        baseline = spec["baseline"]
        self.assertEqual(f"BL-{run['run_id']}", baseline["baseline_id"])
        self.assertEqual(1, baseline["revision"])
        self.assertIsNone(baseline["parent_baseline_id"])
        self.assertRegex(baseline["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(spec["project_id"], baseline["project_id"])
        self.assertEqual(list(run["blackboard"]["r1"]["confirmed_by"]), baseline["confirmed_by"])
        self.assertEqual(baseline, {key: value for key, value in spec["phase1_source"].items() if key != "run_id"})

    def test_same_input_same_hash(self):
        run = self.confirmed_run()
        first = r1_to_design_spec(run, self.history)
        second = r1_to_design_spec(run, self.history)
        self.assertEqual(first["baseline"]["sha256"], second["baseline"]["sha256"])
        self.assertEqual(first["baseline"]["baseline_id"], second["baseline"]["baseline_id"])
        self.assertEqual(1, second["baseline"]["revision"])

    def test_rerun_increments_revision_with_parent(self):
        run = self.confirmed_run()
        first = r1_to_design_spec(run, self.history)
        run["blackboard"]["r1"]["requirements"][0]["description"] = "修改核心流程并保留完整验收条件。"
        second = r1_to_design_spec(run, self.history)
        self.assertEqual(2, second["baseline"]["revision"])
        self.assertEqual(first["baseline"]["baseline_id"], second["baseline"]["parent_baseline_id"])
        self.assertNotEqual(first["baseline"]["sha256"], second["baseline"]["sha256"])
        self.assertNotEqual(first["baseline"]["r1_sha256"], second["baseline"]["r1_sha256"])
        self.assertNotEqual(first["baseline"]["r1_id"], second["baseline"]["r1_id"])
        self.assertEqual(2, second["baseline"]["r1_revision"])
        self.assertEqual(first["baseline"]["r1_id"], second["baseline"]["parent_r1_id"])
        self.assertEqual(2, self.history.latest(run["run_id"])["revision"])
        self.assertEqual(2, self.history.latest_r1(run["run_id"])["revision"])

    def test_design_spec_exposes_deterministic_disambiguation(self):
        run = self.confirmed_run()
        requirement = run["blackboard"]["r1"]["requirements"][0]
        requirement["description"] = "任意成员可创建任务并按负责人查看，跨团队数据不可见。"
        requirement["acceptance"] = ["未完成任务可按状态筛选", "标题不超过 80 字且必填"]
        spec = r1_to_design_spec(run)

        decisions = spec["design_decisions"]
        self.assertTrue(decisions)
        self.assertTrue(all(item.get("decision_id") for item in decisions))
        self.assertTrue(all(item["source"].startswith("rule:") for item in decisions))
        self.assertEqual(
            {"permission_scope", "state_scope", "isolation_strategy", "reference_error_map"},
            {item["category"] for item in decisions},
        )
        self.assertEqual(len(decisions), spec["disambiguation"]["summary"]["decisions"])

    def _disambiguated_run(self):
        run = self.confirmed_run()
        requirement = run["blackboard"]["r1"]["requirements"][0]
        requirement["description"] = "任意成员可创建任务并按负责人查看，跨团队数据不可见。"
        requirement["acceptance"] = ["未完成任务可按状态筛选", "标题不超过 80 字且必填"]
        return run

    def test_user_override_changes_decision_and_baseline_hash(self):
        run = self._disambiguated_run()
        before = r1_to_design_spec(run, self.history)
        decision_id = before["design_decisions"][0]["decision_id"]
        run["blackboard"]["design_decision_overrides"] = {
            decision_id: {
                "value": {"manage": "仅管理员"},
                "reason": "团队确认权限收窄",
                "resolution": "permission_matrix",
                "decided_by": "user",
                "decided_at": "2026-12-03T00:00:00+08:00",
            },
        }

        after = r1_to_design_spec(run, self.history)

        decision = next(item for item in after["design_decisions"] if item["decision_id"] == decision_id)
        self.assertEqual("user:override", decision["source"])
        self.assertEqual("confirmed", decision["confidence"])
        self.assertEqual("团队确认权限收窄", decision["override_reason"])
        self.assertEqual("仅管理员", decision["value"]["manage"])
        self.assertIn("original_value", decision)
        self.assertNotEqual(before["baseline"]["sha256"], after["baseline"]["sha256"])
        self.assertEqual(2, after["baseline"]["revision"])
        self.assertEqual(1, after["disambiguation"]["summary"]["overrides"])
        self.assertIn(decision_id, after["disambiguation"]["overrides"])

    def test_empty_override_map_keeps_baseline_hash(self):
        run = self._disambiguated_run()
        before = r1_to_design_spec(run)
        run["blackboard"]["design_decision_overrides"] = {}

        after = r1_to_design_spec(run)

        self.assertEqual(before["baseline"]["sha256"], after["baseline"]["sha256"])

    def test_override_is_bound_into_semantic_review_hash(self):
        run = self._disambiguated_run()
        baseline = r1_to_design_spec(run)
        decision_id = baseline["design_decisions"][0]["decision_id"]
        run["blackboard"]["design_decision_overrides"] = {
            decision_id: {
                "value": {"manage": "仅管理员"},
                "reason": "团队确认权限收窄",
                "decided_by": "user",
                "decided_at": "2026-12-03T00:00:00+08:00",
            },
        }
        overridden = r1_to_design_spec(run)
        self.assertEqual("PASSED", overridden["design_review"]["structural_status"])
        review = {
            "semantic_status": "PASSED",
            "status": "PASSED",
            "review_source": "llm",
            "reviewed_sha256": design_review_hash(
                overridden["requirements"],
                overridden["design_entries"],
                overridden["contract"],
                overridden["disambiguation"]["overrides"],
            ),
            "signoffs": [
                {"role": role, "stance": "Agree", "reason": f"{role} 已核对覆盖后的契约。"}
                for role in ROLES
            ],
        }

        passed = apply_semantic_review(overridden, review)
        stale = apply_semantic_review(baseline, review)

        self.assertEqual("PASSED", passed["design_review"]["semantic_status"])
        self.assertEqual("PENDING_AGENT_REVIEW", stale["design_review"]["semantic_status"])

    def test_design_review_separates_structure_from_agent_semantics(self):
        spec = r1_to_design_spec(self.confirmed_run())
        review = spec["design_review"]
        self.assertEqual("PASSED", review["structural_status"])
        self.assertEqual("PENDING_AGENT_REVIEW", review["semantic_status"])
        self.assertEqual([], review["failed_checks"])
        self.assertEqual(6, len(review["checks"]))
        self.assertTrue(all(item["status"] == "PASS" for item in review["checks"]))
        self.assertIn("不代表业务合理性已经通过", review["summary"])

    def test_default_field_bounds_are_explicit_assumptions(self):
        spec = r1_to_design_spec(self.confirmed_run())
        assumptions = spec["design_review"]["assumptions"]
        self.assertTrue(assumptions)
        self.assertTrue(all(item["source"] == "default" for item in assumptions))
        self.assertTrue(all("需后续设计评审确认" in item["detail"] for item in assumptions))

    def test_baseline_links_content_addressed_r1(self):
        run = self.confirmed_run()
        spec = r1_to_design_spec(run)
        baseline = spec["baseline"]
        self.assertEqual(run["blackboard"]["r1"]["sha256"], baseline["r1_sha256"])
        self.assertEqual(run["blackboard"]["r1"]["r1_id"], baseline["r1_id"])
        self.assertEqual(1, baseline["r1_revision"])
        self.assertIsNone(baseline["parent_r1_id"])


if __name__ == "__main__":
    unittest.main()
