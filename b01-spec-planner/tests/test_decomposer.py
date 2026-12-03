"""C-7 任务分解模块测试：base 回归底线、enhanced 规则、hybrid 回落与确定性。"""

from __future__ import annotations

import json
from pathlib import Path

from b01.decomposer import decompose
from b01.dynamic_planner import build_tasks_from_spec, build_plan_from_spec
from b01.plan_validator import validate_plan
from b01.spec_input import load_spec

FIXTURE = Path(__file__).resolve().parents[1] / "docs" / "fixtures" / "campus-lost-found.spec.json"


def spec():
    return load_spec(FIXTURE)


class BrokenLlm:
    model = "fake-broken"

    def complete_json(self, prompt: str) -> dict:
        return {"estimates": {"T-not-exist": 1}, "extra_dependencies": {}}


def stable(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def test_base_matches_legacy_task_mapping():
    result = decompose(spec())
    assert stable(result.tasks) == stable(build_tasks_from_spec(spec()))
    assert result.decomposition_meta["applied_rules"] == []


def test_enhanced_splits_api_impl_and_acceptance():
    result = decompose(spec(), mode="enhanced")
    rules = result.decomposition_meta["applied_rules"]
    assert "split_api_impl" in rules and "split_acceptance" in rules
    api_tasks = [task for task in result.tasks if task["task_id"].endswith("-api")]
    impl_tasks = [task for task in result.tasks if task["task_id"].endswith("-impl")]
    assert len(api_tasks) == 3 and len(impl_tasks) == 3
    assert len({task["task_id"] for task in result.tasks}) == len(result.tasks)
    subtasks = [task for task in result.tasks if ".a" in task["task_id"]]
    assert len(subtasks) >= 3
    assert validate_plan(build_plan_from_spec(spec(), decomposition_mode="enhanced")).ok


def test_enhanced_infers_write_scope_and_base_keeps_default():
    base = decompose(spec()).tasks
    enhanced = decompose(spec(), mode="enhanced").tasks
    impl = next(task for task in enhanced if task["task_id"].endswith("-impl"))
    assert impl["write_scope"][0].endswith("/**")
    assert base[0]["write_scope"] == build_tasks_from_spec(spec())[0]["write_scope"]


def test_hybrid_falls_back_when_model_output_invalid():
    fallback = decompose(spec(), mode="enhanced")
    result = decompose(spec(), mode="hybrid", llm_client=BrokenLlm())
    assert stable(result.tasks) == stable(fallback.tasks)
    assert any(item["id"] == "A-FALLBACK" for item in result.assumptions)
    assert result.decomposition_meta["mode"] == "hybrid"


def test_all_modes_are_deterministic():
    for mode in ("base", "enhanced", "hybrid"):
        first = decompose(spec(), mode=mode)
        second = decompose(spec(), mode=mode)
        assert stable(first.as_dict()) == stable(second.as_dict())
