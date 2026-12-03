"""从已保存的教材交换 r6 证据准备一份待真实复审的候选。"""

from __future__ import annotations

import argparse
import json
import sys
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "b02-workflow-agent"))

from backend.adapters import r1_content_hash  # noqa: E402
from backend.contract_consistency import find_issues, repair  # noqa: E402
from backend.phase_bridge import r1_to_design_spec  # noqa: E402
from workflow_runtime.canonical import canonical_hash  # noqa: E402

FIXTURES = ROOT / "b01-spec-planner" / "docs" / "fixtures"
DEFAULT_OUTPUT = ROOT / "work" / "stage1-review"


def revise_contract(original: dict) -> dict:
    contract = deepcopy(original)
    operations = {item["op_id"]: item for item in contract["operations"]}
    def semantics(op_id: str) -> dict:
        operation = operations[op_id]
        current = operation.get("semantics")
        if not isinstance(current, dict):
            current = {"original": current} if current else {}
            operation["semantics"] = current
        return current

    upload = semantics("OP-R2")
    upload["sensitive_failure"] = (
        "422 TEXTBOOK_SENSITIVE_CONTENT 的 error.details 返回 matched_types 与 check_id。"
        "check_id 引用 rejected 的 SensitiveTextCheck，不返回原文本，也不创建教材。"
    )
    semantics("OP-R2-MINE")["contact_mask"] = (
        "contact_value_masked 由 Textbook.contact_value 临时派生。11 位数字手机保留前三和后四位，"
        "中间用四个星号；长度至少 3 的微信号保留首尾字符，中间固定三个星号；其余返回三个星号。"
    )

    listing = operations["OP-R3-LIST"]
    listing["semantics"]["order"] = (
        "先执行来源 IP 限流，再检查统一登录会话、活跃账号和实名身份，最后执行用户限流和查询。"
        "未登录或无效会话只计 IP 限额；没有超额时返回相应 401 或 403。"
        "每次请求只记录最终的限流、鉴权拒绝或成功事件之一。"
    )
    listing["semantics"]["visibility"] = "公开指满足访问条件的校园用户可见；列表仅返回 published 教材。"
    semantics("OP-R3-LIST-AUTH-DENIED")["scope"] = (
        "仅描述 IP 未超限时会话无效的 401 分支；实名和账号状态拒绝按 OP-R3-LIST 的 403 分支。"
    )
    semantics("OP-R3-LIST-RATE-LIMITED")["mapping"] = (
        "先判断 IP 维度；IP 已超限时返回 429 TEXTBOOK_LIST_RATE_LIMITED_IP。"
        "通过鉴权后若用户超额，返回 429 TEXTBOOK_LIST_RATE_LIMITED_USER。"
    )

    identifier = deepcopy(operations["OP-R1-PAGE-GUARD"]["request_fields"][0])
    identifier["bound_ref"] = "OP-R3-DETAIL.request.textbook_id"
    identifier["operation_ref"] = "OP-R3-DETAIL"
    contract["field_bounds"][identifier["bound_ref"]] = {
        "name": "textbook_id", "type": identifier["type"], "required": True,
        "source": identifier["source"], **identifier["bounds"],
    }
    detail_fields = []
    for field in listing["response_fields"]:
        if field["name"].startswith("items[]."):
            detail_fields.append({**field, "name": field["name"].removeprefix("items[].")})
    detail_fields.append({"name": "disclaimer", "type": "string", "required": True,
                          "bounds": {"min_length": 1, "max_length": 500}, "source": "requirement"})
    contract["operations"].append({
        "op_id": "OP-R3-DETAIL", "name": "查询已发布教材详情", "method": "GET",
        "path": "/api/textbooks/{textbook_id}", "authenticated": True, "req_refs": ["R3", "R6"],
        "request_fields": [identifier], "response_fields": detail_fields, "required": ["textbook_id"],
        "status": 200, "data": "object",
        "semantics": {
            "auth": "与 OP-R3-LIST 共用鉴权和限流顺序、限额及错误码。",
            "visibility": "缺失或未发布（含下架、已完成）返回 404 TEXTBOOK_NOT_FOUND。",
            "projection": "只返回约定字段和平台不承担交易担保的说明，联系方式由授权接口单独读取。",
            "audit": "按 OP-R3-LIST 的审计口径记录最终分支；不写联系信息明文。",
        },
    })
    semantics("OP-R4-CONTACT")["visibility_rule"] = (
        "教材必须为 published。发布者可读取自己的联系方式；其他活跃实名用户须持有"
        "指向自己的 active 授权且 expires_at>now。过期、撤回或未授权均返回 visible=false，"
        "并省略 contact_type、contact_value 与 expires_at。"
    )
    semantics("OP-R5-TAKEDOWN")["visibility"] = (
        "下架后 OP-R3-LIST 排除此教材，OP-R3-DETAIL 返回 404 TEXTBOOK_NOT_FOUND，"
        "OP-R4-SEND 和 OP-R4-GRANT 返回 410 TEXTBOOK_BLOCKED。"
    )
    report = semantics("OP-R5-REPORT")
    report["validation"] = "reason 超出约定枚举时返回 400 REPORT_REASON_INVALID。"
    contract["errors"]["REPORT_DETAIL_INVALID"] = 422
    audit_actions = next(field["bounds"]["enum"]
                         for entity in contract["data_model"] if entity["entity"] == "AuditLog"
                         for field in entity["fields"] if field["name"] == "action")
    audit_query = operations["OP-R5-AUDIT-LOGS"]
    for field in [*audit_query["request_fields"], *audit_query["response_fields"]]:
        if field["name"] in ("action", "items[].action"):
            field["bounds"]["enum"] = list(audit_actions)
            if field.get("bound_ref") in contract["field_bounds"]:
                contract["field_bounds"][field["bound_ref"]]["enum"] = list(audit_actions)

    semantics("OP-R6-MATCH-CREATE")["validation"] = (
        "教材缺失返回 404 TEXTBOOK_NOT_FOUND，下架返回 410 TEXTBOOK_BLOCKED，已完成返回 409 MATCH_STATE_INVALID。"
        "先拒绝自我撮合并返回 403 MATCH_SELF_FORBIDDEN，再检查对方不存在或不是发布者，"
        "分别返回 404 USER_NOT_FOUND、400 MATCH_COUNTERPART_INVALID。"
    )
    semantics("OP-R6-COMPLETE")["conflict"] += (
        "若当前 Match 尚未完成而教材已被另一撮合标记为 completed，返回 409 MATCH_STATE_INVALID；"
        "本 Match 已完成且参与方再次确认时继续按幂等约定返回 200。"
    )
    for name in ("OP-R7-ARCH", "OP-R7-HEALTH"):
        operation = operations[name]
        operation["evidence_policy"] = (
            "未执行采样时状态为 planned_not_run，省略实测值。已实测时状态为 measured，"
            "并返回采样时间、负载和对应证据。阈值始终为设计目标。"
        )
        for field in operation["response_fields"]:
            if field["name"].endswith("_p95_ms") and "target" not in field["name"]:
                field["required"] = False
    fixed, _ = repair(contract)
    return fixed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    source = json.loads((FIXTURES / "campus-textbook-exchange.spec.json").read_text(encoding="utf-8"))
    historic = json.loads((FIXTURES / "campus-textbook-exchange.evidence.json").read_text(encoding="utf-8"))
    contract = revise_contract(source["contract"])
    issues = find_issues(contract)
    if issues:
        for issue in issues:
            print(issue["detail"], file=sys.stderr)
        return 1
    r1 = historic["r1"]
    run_id = "RUN-TEXTBOOK-REVIEW-" + canonical_hash(contract)[:10].upper()
    now = datetime.now(timezone.utc).isoformat()
    run = {
        "run_id": run_id, "idea": source["title"], "status": "COMPLETED", "stage": "COMPLETED",
        "mode": "minimal", "round": 1, "max_rounds": 1, "scenario": "normal", "constraints": "",
        "created_at": now, "updated_at": now, "events": [], "source_baseline": source["baseline"],
        "blackboard": {
            "r1": r1, "semantic_review": historic["semantic_review"],
            "design_refinement": {
                "contract": contract, "summary": "基于 r6 契约与已记录的语义风险准备的复审候选",
                "generation_source": "rules", "r1_sha256": r1_content_hash(r1),
            },
        },
    }
    spec = r1_to_design_spec(run)
    review = spec["design_review"]
    if review["structural_status"] != "PASSED":
        print("候选结构校验失败", review["failed_checks"], file=sys.stderr)
        return 1
    spec.pop("baseline", None)
    spec.pop("phase1_source", None)
    spec["generation_source"] = "rules"
    spec["review_candidate"] = {"source_baseline": source["baseline"], "run_id": run_id}
    args.output_dir.mkdir(parents=True, exist_ok=True)
    run_path = args.output_dir / f"{run_id}.json"
    if not run_path.exists():
        run_path.write_text(json.dumps(run, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    spec_path = args.output_dir / "campus-textbook-exchange.candidate.spec.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{run_path}\n{spec_path}\n结构 PASSED，语义 PENDING_AGENT_REVIEW")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
