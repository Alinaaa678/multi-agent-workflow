"""阶段1验收脚本：确定性契约校验自检 + 至少一个语义评审真实通过案例。

证据来源有两类：
1. 入库的 `*.evidence.json` 快照（可复现，CI 使用）；
2. 本地运行库 `b02-workflow-agent/data/RUN-*.json`（开发机附加证据，未入库）。

用法（仓库根目录）：
    python workflow_runtime/verify_stage1.py

退出码 0 = 通过；非 0 = 失败。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "b02-workflow-agent"))

from backend.contract_consistency import find_issues, repair  # noqa: E402
from workflow_runtime.canonical import canonical_hash  # noqa: E402

DATA = ROOT / "b02-workflow-agent" / "data"
EVIDENCE_PATHS = (
    ROOT / "b01-spec-planner" / "docs" / "fixtures",
    ROOT / "docs" / "testing" / "evidence",
)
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


def _review_is_valid(spec: dict[str, Any], review: dict[str, Any]) -> bool:
    signoffs = [item for item in review.get("signoffs") or [] if isinstance(item, dict)]
    expected_sha256 = canonical_hash({
        "requirements": spec.get("requirements", []),
        "design_entries": spec.get("design_entries", []),
        "contract": spec.get("contract", {}),
    })
    return bool(
        review.get("semantic_status") == "PASSED"
        and review.get("review_source") == "llm"
        and {item.get("role") for item in signoffs} == REQUIRED_ROLES
        and all(item.get("stance") in ("Agree", "Conditional") for item in signoffs)
        and all(bool(str(item.get("reason") or "").strip()) for item in signoffs)
        and review.get("reviewed_sha256") == expected_sha256
        and (spec.get("design_review") or {}).get("structural_status") == "PASSED"
        and (spec.get("design_review") or {}).get("semantic_status") == "PASSED"
    )


def _evidence_files() -> list[Path]:
    files: list[Path] = []
    for directory in EVIDENCE_PATHS:
        if directory.is_dir():
            files.extend(sorted(directory.glob("*.evidence.json")))
    return files


def _check_evidence(path: Path, failures: list[str]) -> str | None:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as error:
        failures.append(f"{path.name} 无法解析：{error}")
        return None
    if record.get("schema") != "stage1.evidence.v1":
        # 其他工作块也可能有 *.evidence.json（例如 C3 执行证据），不在此脚本口径内。
        return None
    spec = record.get("design_spec") or {}
    review = record.get("semantic_review") or {}
    baseline = spec.get("baseline") or {}
    if not spec or not review:
        failures.append(f"{path.name} 缺少 design_spec 或 semantic_review。")
        return None
    if not _review_is_valid(spec, review):
        failures.append(f"{path.name} 的语义评审未满足通过口径（签核/来源/结构/内容哈希）。")
        return None
    if not baseline.get("baseline_id") or not baseline.get("sha256"):
        failures.append(f"{path.name} 的基线缺少 baseline_id 或 sha256。")
        return None
    if {role for role in baseline.get("confirmed_by") or []} != REQUIRED_ROLES:
        failures.append(f"{path.name} 的基线确认角色不是四角色完整签核。")
        return None
    return (
        f"{record.get('case_id') or path.stem} "
        f"({baseline['baseline_id']}, {record.get('case_kind') or 'unknown'})"
    )


def _check_local_runs() -> list[str]:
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
    if passed_runs:
        print(f"本地运行语义通过：{', '.join(passed_runs)}")
    return passed_runs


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

    # 2) 可复现证据：入库的 *.evidence.json
    evidence_passed = [
        label for path in _evidence_files()
        if (label := _check_evidence(path, failures))
    ]
    for label in evidence_passed:
        print(f"入库证据语义通过：{label}")

    # 3) 开发机附加证据：本地运行库（未入库，不作为 CI 前提）
    local_passed = _check_local_runs()

    if not evidence_passed and not local_passed:
        failures.append("未找到可复核的语义通过证据（入库 evidence 或本地运行）。")

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print("OK: 阶段1验收通过（确定性校验自检 + 语义评审通过证据）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
