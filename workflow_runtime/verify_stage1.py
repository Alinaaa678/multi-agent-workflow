"""阶段1验收脚本：确定性契约校验自检 + 至少一个语义评审真实通过案例。

用法（仓库根目录）：
    python workflow_runtime/verify_stage1.py

退出码 0 = 通过；非 0 = 失败。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "b02-workflow-agent"))

from backend.contract_consistency import find_issues, repair  # noqa: E402
from backend.phase_bridge import apply_semantic_review, r1_to_design_spec  # noqa: E402

DATA = ROOT / "b02-workflow-agent" / "data"


def _clean_contract() -> dict:
    return {
        "operations": [{
            "op_id": "OP-R1", "name": "创建待办", "method": "POST", "path": "/api/todos",
            "authenticated": True, "req_refs": ["R1"],
            "request_fields": [{"name": "title", "type": "string", "required": True, "bounds": {"min_length": 1}, "source": "requirement", "bound_ref": "OP-R1.request.title"}],
            "response_fields": [{"name": "todo_id", "type": "string", "required": True, "bounds": {}, "source": "requirement", "bound_ref": ""}],
            "required": ["title"], "status": 201, "data": "object",
            "semantics": "标题为空返回 400 TODO_TITLE_REQUIRED。",
            "errors": ["TODO_TITLE_REQUIRED", "AUTH_REQUIRED"],
        }],
        "errors": {"TODO_TITLE_REQUIRED": 400, "AUTH_REQUIRED": 401},
        "field_bounds": {"OP-R1.request.title": {"name": "title", "type": "string", "required": True, "min_length": 1, "source": "requirement"}},
        "response_envelope": {"data": {"type": "object"}, "error": {"type": "object"}, "meta": {"type": "object"}},
        "data_model": [{"entity": "Todo", "req_refs": ["R1"], "fields": [{"name": "todo_id", "type": "string", "required": True, "bounds": {}, "source": "requirement", "bound_ref": ""}]}],
        "nonfunctional": [{"id": "NF-1", "requirement": "性能", "target": "P95<500ms", "measurement_status": "planned_not_run"}],
    }


def _verified_run(path: Path) -> str | None:
    snapshot = json.loads(path.read_text(encoding="utf-8"))
    run = snapshot.get("run", snapshot) if isinstance(snapshot, dict) else {}
    if not isinstance(run, dict) or not isinstance(run.get("run_id"), str):
        return None
    board = run.get("blackboard") or {}
    review = board.get("semantic_review")
    if not isinstance(review, dict) or review.get("semantic_status") != "PASSED":
        return None
    spec = r1_to_design_spec(run)
    updated = apply_semantic_review(spec, review)
    return run["run_id"] if updated["design_review"]["semantic_status"] == "PASSED" else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DATA, help="包含 RUN-*.json 的运行目录")
    parser.add_argument("--archive", type=Path, action="append", default=[], help="额外核验归档运行 JSON，可重复")
    parser.add_argument("--structure-only", action="store_true", help="仅运行确定性契约校验自检")
    args = parser.parse_args(argv)
    failures: list[str] = []

    # 1) 确定性校验自检
    clean = _clean_contract()
    if find_issues(clean):
        failures.append("确定性校验误报干净契约。")
    dirty = _clean_contract()
    dirty["operations"][0]["errors"].append("UNREGISTERED_CODE")
    if not any(i["code"] == "UNREGISTERED_CODE" for i in find_issues(dirty)):
        failures.append("确定性校验未发现未登记错误码。")
    fixed, n = repair(dirty)
    if n < 1 or find_issues(fixed):
        failures.append("确定性修复未闭合问题。")

    if not args.structure_only:
        passed_runs: set[str] = set()
        for path in [*sorted(args.data_dir.glob("RUN-*.json")), *args.archive]:
            try:
                run_id = _verified_run(path)
                if run_id:
                    passed_runs.add(run_id)
            except (OSError, ValueError, TypeError, AttributeError, KeyError):
                if path in args.archive:
                    print(f"归档无法复核：{path}")
        if not passed_runs:
            failures.append("缺少绑定当前规格哈希、结构通过且有四角色真实签核的运行记录。")
        else:
            print(f"语义通过案例：{', '.join(sorted(passed_runs))}")

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    if args.structure_only:
        print("OK: 确定性契约校验自检通过。")
    else:
        print("OK: 阶段一确定性自检和真实语义评审验收通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
