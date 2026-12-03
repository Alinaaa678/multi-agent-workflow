"""C-4 图语义增强与校验测试。"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from b01.dynamic_planner import augment_graph_semantics
from b01.plan_validator import validate_plan

FIXTURE = Path(__file__).resolve().parents[1] / "docs" / "fixtures" / "campus-lost-found.plan.json"


def base_plan() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_augment_keeps_original_plan_untouched():
    plan = base_plan()
    before = json.dumps(plan, ensure_ascii=False, sort_keys=True)
    augmented = augment_graph_semantics(plan)
    assert json.dumps(plan, ensure_ascii=False, sort_keys=True) == before
    types = {task["node_type"] for task in augmented["tasks"]}
    assert {"decision", "checkpoint", "join"} <= types
    assert validate_plan(augmented).ok


def test_decision_requires_route_pass_and_fail():
    augmented = augment_graph_semantics(base_plan())
    decision = next(task for task in augmented["tasks"] if task["node_type"] == "decision")
    decision.pop("route")
    report = validate_plan(augmented)
    assert not report.ok
    assert any("route.pass" in reason for reason in report.reasons)


def test_checkpoint_must_not_declare_write_scope():
    augmented = augment_graph_semantics(base_plan())
    checkpoint = next(task for task in augmented["tasks"] if task["node_type"] == "checkpoint")
    checkpoint["write_scope"] = ["work/forbidden/"]
    report = validate_plan(augmented)
    assert not report.ok
    assert any("must not declare write_scope" in reason for reason in report.reasons)


def test_loop_edge_must_point_upstream():
    plan = base_plan()
    plan["tasks"][0]["edge_type"] = "loop"
    plan["tasks"][0]["depends_on"] = [plan["tasks"][-1]["task_id"]]
    report = validate_plan(plan)
    assert not report.ok
    assert any("loop edge" in reason for reason in report.reasons)


def test_legacy_plan_without_node_type_is_still_valid():
    plan = base_plan()
    assert "node_type" not in plan["tasks"][0]
    assert validate_plan(copy.deepcopy(plan)).ok
