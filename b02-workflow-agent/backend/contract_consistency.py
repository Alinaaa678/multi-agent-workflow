"""设计契约的确定性一致性校验与修复。

LLM 生成的契约会留下悬空引用、未登记错误码、状态码不一致等确定性问题。
本模块负责：1) 找出这些问题（可单测）；2) 做高置信度的确定性修复。
不涉及语义判断——语义结论仍由四角色 agent 评审给出。
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

# 错误码：全大写、下划线，长度 >= 3。排除常见的非错误码标识符。
_CODE_RE = re.compile(r"\b[A-Z][A-Z0-9_]{2,}\b")
_NON_CODE = {
    "GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS",
    "HTTP", "HTTPS", "JSON", "XML", "API", "REST", "URL", "URI",
    "ISBN", "UID", "UUID", "MVP", "SHA", "HMAC", "AES", "RSA",
    "CAS", "SSO", "OIDC", "OAUTH", "JWT", "TLS", "CORS", "CSRF",
    "AI", "DAG", "C2", "C3", "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8",
    "ID", "OK", "PASSED", "PENDING", "CONFIRMED", "FAIL", "PASS", "FAILED",
    "BLOCKED", "STOPPED", "COMPLETED", "READY", "RUNNING", "REVIEWING",
}
_STATUS_CODE_RE = re.compile(r"(?P<status>\d{3})\s+(?P<code>[A-Z][A-Z0-9_]{2,})")
# 完整操作引用：至少两段（如 OP-R4-SEND），避免把 OP-Rx 通配/简写误判为悬空。
_OP_REF_RE = re.compile(r"OP-[A-Z0-9]+(?:-[A-Z0-9]+)+")


def _code_candidates(text: str) -> set[str]:
    return {
        m.group(0) for m in _CODE_RE.finditer(text)
        if m.group(0) not in _NON_CODE and not m.group(0).startswith(("OP-",))
    }


def find_issues(contract: dict[str, Any]) -> list[dict[str, Any]]:
    """返回契约中的确定性一致性问题。"""
    issues: list[dict[str, Any]] = []
    operations = list(contract.get("operations") or [])
    errors = dict(contract.get("errors") or {})
    field_bounds = dict(contract.get("field_bounds") or {})
    operation_ids = {str(op.get("op_id")) for op in operations if isinstance(op, dict)}

    for op in operations:
        if not isinstance(op, dict):
            continue
        op_id = str(op.get("op_id") or "?")

        # 1) errors 列表里未登记的错误码
        for code in op.get("errors") or []:
            if isinstance(code, str) and code not in errors:
                issues.append({
                    "kind": "unregistered_error", "op_id": op_id, "code": code,
                    "detail": f"{op_id} 引用了未登记错误码 {code}。",
                })

        # 2) 语义文本中的错误码与状态码
        blob = " ".join(str(op.get(k) or "") for k in ("semantics", "auth_semantics"))
        for code in _code_candidates(blob):
            if code not in errors:
                # 只在明确带状态码时判定为错误码引用，避免误伤普通缩写
                if re.search(rf"\b\d{{3}}\s+{re.escape(code)}\b", blob):
                    issues.append({
                        "kind": "unregistered_error", "op_id": op_id, "code": code,
                        "detail": f"{op_id} 语义中引用了未登记错误码 {code}。",
                    })

        # 3) "NNN CODE" 状态码与 errors 表不一致
        for m in _STATUS_CODE_RE.finditer(blob):
            code = m.group("code")
            status = int(m.group("status"))
            if code in errors and errors[code] != status:
                issues.append({
                    "kind": "status_mismatch", "op_id": op_id, "code": code,
                    "expected": errors[code], "actual": status,
                    "detail": f"{op_id} 语义中 {code} 用 {status}，errors 表登记为 {errors[code]}。",
                })

        # 4) 悬空操作引用（≥ 两段的完整 op_id 未被登记）
        full_blob = json.dumps(op, ensure_ascii=False)
        for ref in set(_OP_REF_RE.findall(full_blob)):
            if ref not in operation_ids:
                issues.append({
                    "kind": "dangling_op_ref", "op_id": op_id, "code": ref,
                    "detail": f"{op_id} 引用了未登记的操作 {ref}。",
                })

        # 5) 有限状态枚举缺口：字段声明了 enum，但 field_bounds 未登记对应枚举
        for key in ("request_fields", "response_fields"):
            for field in op.get(key) or []:
                if not isinstance(field, dict):
                    continue
                enum = (field.get("bounds") or {}).get("enum")
                bound_ref = field.get("bound_ref")
                if enum and bound_ref and bound_ref in field_bounds:
                    bound = field_bounds[bound_ref]
                    if isinstance(bound, dict) and not bound.get("enum"):
                        issues.append({
                            "kind": "enum_gap", "op_id": op_id, "code": bound_ref,
                            "detail": f"{op_id} 的字段 {bound_ref} 有枚举，但 field_bounds 未登记。",
                        })

    return issues


def repair(contract: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """对高置信度问题做确定性修复；返回 (新契约, 修复条数)。"""
    import copy
    fixed = copy.deepcopy(contract)
    operations = list(fixed.get("operations") or [])
    errors = dict(fixed.get("errors") or {})
    count = 0

    # 先扫一遍所有文本，为未登记错误码推断状态码
    status_hints: dict[str, int] = {}
    for op in operations:
        if not isinstance(op, dict):
            continue
        blob = " ".join(str(op.get(k) or "") for k in ("semantics", "auth_semantics"))
        for m in _STATUS_CODE_RE.finditer(blob):
            status_hints.setdefault(m.group("code"), int(m.group("status")))

    for op in operations:
        if not isinstance(op, dict):
            continue
        op_id = str(op.get("op_id") or "?")
        blob = " ".join(str(op.get(k) or "") for k in ("semantics", "auth_semantics"))

        # 1) 补登记未登记错误码
        for code in list(op.get("errors") or []):
            if isinstance(code, str) and code not in errors:
                errors[code] = status_hints.get(code, 400)
                count += 1
        for m in _STATUS_CODE_RE.finditer(blob):
            code = m.group("code")
            if code not in errors:
                errors[code] = int(m.group("status"))
                count += 1

    # 2) 语义文本中的状态码与 errors 表对齐（以 errors 表为准）
    def align_status(match: re.Match) -> str:
        code = match.group("code")
        status = int(match.group("status"))
        if code in errors and errors[code] != status:
            return f"{errors[code]} {code}"
        return match.group(0)

    for op in operations:
        if not isinstance(op, dict):
            continue
        for key in ("semantics", "auth_semantics"):
            value = str(op.get(key) or "")
            if not value:
                continue
            changed = _STATUS_CODE_RE.sub(align_status, value)
            if changed != value:
                op[key] = changed
                count += 1

    # 3) 有限状态枚举回填：字段有 enum 而 field_bounds 缺省时补登记
    field_bounds = dict(fixed.get("field_bounds") or {})
    for op in operations:
        if not isinstance(op, dict):
            continue
        for key in ("request_fields", "response_fields"):
            for field in op.get(key) or []:
                if not isinstance(field, dict):
                    continue
                enum = (field.get("bounds") or {}).get("enum")
                bound_ref = field.get("bound_ref")
                if enum and bound_ref and bound_ref in field_bounds:
                    bound = field_bounds[bound_ref]
                    if isinstance(bound, dict) and not bound.get("enum"):
                        bound["enum"] = list(enum)
                        count += 1

    fixed["operations"] = operations
    fixed["errors"] = errors
    fixed["field_bounds"] = field_bounds
    return fixed, count
