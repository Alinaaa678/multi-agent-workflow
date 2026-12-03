"""阶段1验收脚本：确定性契约校验自检 + 至少一个语义评审真实通过案例。

用法（仓库根目录）：
    python workflow_runtime/verify_stage1.py

退出码 0 = 通过；非 0 = 失败。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "b02-workflow-agent"))

from backend.contract_consistency import find_issues, repair  # noqa: E402

DATA = ROOT / "b02-workflow-agent" / "data"
REQUIRED_ROLES = {"产品经理", "用户研究员", "技术架构师", "质疑者"}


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


def main() -> int:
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

    # 2) 至少一个语义评审真实通过案例
    passed_runs: list[str] = []
    for path in sorted(DATA.glob("RUN-*.json")):
        try:
            run = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        review = (run.get("blackboard") or {}).get("semantic_review") or {}
        signoffs = review.get("signoffs") or []
        if (
            review.get("semantic_status") == "PASSED"
            and review.get("review_source") == "llm"
            and {s.get("role") for s in signoffs if isinstance(s, dict)} == REQUIRED_ROLES
            and all(s.get("stance") in ("Agree", "Conditional") for s in signoffs if isinstance(s, dict))
        ):
            passed_runs.append(run.get("run_id"))
    if not passed_runs:
        failures.append("未找到 semantic_status=PASSED 且四角色签核的真实运行。")
    else:
        print(f"语义通过案例：{', '.join(passed_runs)}")

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print("OK: 阶段1验收通过（确定性校验自检 + 语义评审通过案例）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
