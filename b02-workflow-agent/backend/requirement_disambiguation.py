"""阶段一需求消歧（确定性原型）。

在 R1 之后、设计细化之前，把需求里的可判定性歧义转成明确的 `design_decisions`。
只做确定性规则匹配，不调用模型；每条裁决可追溯、可人工覆盖。
见 docs/team/B-阶段1需求消歧规则.md。
"""

from __future__ import annotations

import re
from typing import Any

# R1 权限主体
_PERMISSION_ANY = re.compile(r"任意成员|所有成员|任一成员|成员可|成员可以")
_PERMISSION_OWN = re.compile(r"(?:仅|只能)(?:可|能)?操作(?:自己|本人|相关)|仅限(?:本人|自己|相关)")
_PERMISSION_ADMIN = re.compile(r"管理员")
# R2 状态口径
_STATE_WORDS = ("待办", "进行中", "阻塞", "完成", "未完成", "已完成")
# R4 隔离
_ISOLATION = re.compile(r"跨团队|团队隔离|多租户|数据隔离|其他团队")
# R5 外键引用
_REF_FIELD = re.compile(r"负责人|assignee|owner|发布者|成员")


def _text(req: dict[str, Any]) -> str:
    acceptance = req.get("acceptance") or []
    if isinstance(acceptance, str):
        acceptance = [acceptance]
    return f"{req.get('description') or ''}；{'；'.join(str(a) for a in acceptance)}"


def _decision(category: str, applies_to: list[str], question: str, resolution: str, value: Any) -> dict[str, Any]:
    return {
        "category": category,
        "applies_to": applies_to,
        "question": question,
        "resolution": resolution,
        "value": value,
        "source": f"rule:{category}.default",
        "confidence": "default",
        "overridable": True,
    }


def disambiguate(requirements: list[dict[str, Any]], constraints: str = "") -> dict[str, Any]:
    """对 R1 需求做确定性消歧。

    返回 {decisions, unresolved, summary}：
    - decisions：可自动消歧的裁决（默认值，可人工覆盖）
    - unresolved：规则命中但无法唯一定论的歧义（阻断进入细化，交人工确认）
    """
    decisions: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []

    any_perm_reqs: list[str] = []
    own_perm_reqs: list[str] = []
    state_reqs: list[str] = []
    isolation_reqs: list[str] = []
    ref_reqs: list[str] = []
    state_enum_seen = False

    for req in requirements:
        rid = str(req.get("req_id") or "")
        text = _text(req)
        if _PERMISSION_ANY.search(text):
            any_perm_reqs.append(rid)
        if _PERMISSION_OWN.search(text):
            own_perm_reqs.append(rid)
        if any(word in text for word in _STATE_WORDS):
            state_reqs.append(rid)
            if all(word in text for word in ("待办", "进行中", "阻塞", "完成")):
                state_enum_seen = True
        if _ISOLATION.search(text):
            isolation_reqs.append(rid)
        if _REF_FIELD.search(text):
            ref_reqs.append(rid)

    # R1 权限主体
    if any_perm_reqs:
        decisions.append(_decision(
            "permission_scope", sorted(set(any_perm_reqs)),
            "“任意成员可操作”与角色约束的权限主体如何统一？",
            "permission_matrix",
            {"status_switch": "任意当前团队成员（按需求原文）", "manage": "管理员", "override_note": "若存在“仅自己相关”约束需先人工裁决"},
        ))
    if any_perm_reqs and own_perm_reqs:
        unresolved.append({
            "category": "permission_conflict",
            "applies_to": sorted(set(any_perm_reqs) | set(own_perm_reqs)),
            "rule": "R1",
            "detail": f"“任意成员可操作”({','.join(any_perm_reqs)})与“仅自己相关”({','.join(own_perm_reqs)})互相矛盾，需人工确认权限口径后再进入细化。",
        })

    # R2 状态口径
    if state_reqs:
        decisions.append(_decision(
            "state_scope", sorted(set(state_reqs)),
            "“未完成/已完成”等状态词对应的明确状态子集？",
            "state_subset",
            {
                "enum_seen": state_enum_seen,
                "未完成": ["待办", "进行中", "阻塞"],
                "已完成": ["完成"],
                "note": "若某视图原文限定“待办与进行中”，以原文为准并可人工覆盖。",
            },
        ))

    # R4 跨团队隔离
    if isolation_reqs:
        decisions.append(_decision(
            "isolation_strategy", sorted(set(isolation_reqs)),
            "跨团队/越权访问的错误策略：404（防泄露）还是 403（明确越权）？",
            "uniform_404",
            {"policy": "uniform_404", "note": "统一 404 避免泄露存在性；若需明确越权可人工改为 403+审计。"},
        ))

    # R5 外键引用
    if ref_reqs:
        decisions.append(_decision(
            "reference_error_map", sorted(set(ref_reqs)),
            "被引用实体“不存在”与“不属于当前团队”的错误码如何区分？",
            "partitioned",
            {"not_found": 404, "not_in_team": 403, "note": "两码分离，不复用状态机错误码。"},
        ))

    for index, item in enumerate(decisions, 1):
        item["decision_id"] = f"DD-{index:02d}"

    return {
        "decisions": decisions,
        "unresolved": unresolved,
        "summary": {
            "requirements": len(requirements),
            "decisions": len(decisions),
            "unresolved": len(unresolved),
            "categories": sorted({d["category"] for d in decisions}),
        },
    }
