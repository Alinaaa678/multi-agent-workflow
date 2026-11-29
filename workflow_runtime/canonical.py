"""跨工作块共用的规范化 JSON 哈希。"""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_hash(value: Any) -> str:
    """键排序、无空白、UTF-8 的 JSON SHA-256；不得混入时间戳。"""
    body = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(body).hexdigest()
