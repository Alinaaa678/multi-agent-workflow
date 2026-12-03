"""跨工作块共用的规范化 JSON 哈希。

同一内容必须得到同一 hash：键排序、无多余空白、UTF-8、不编码中文。
计划 input_hash 只覆盖 tasks / spec_version / contract_version，
不含 plan_id 与时间戳，便于判断“规格内容是否真的变了”。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_hash(value: Any) -> str:
    """键排序、无空白、UTF-8 的 JSON SHA-256；不得混入时间戳。"""
    payload = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def plan_input_hash(plan: dict[str, Any]) -> str:
    """计算计划的内容哈希；缺字段时按空值处理，保持确定性。"""
    return canonical_hash({
        "tasks": plan.get("tasks") or [],
        "spec_version": plan.get("spec_version") or "",
        "contract_version": plan.get("contract_version") or "",
    })
