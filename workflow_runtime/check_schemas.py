"""机器可读契约与代码常量的最小一致性检查（C-3）。

不引入 jsonschema 等新依赖：只读取 docs/contracts/*.json，断言其中的枚举、
正则与代码里的唯一常量一致，避免 B04/B06/前端各自漂移。

用法：
    python workflow_runtime/check_schemas.py
    python -m unittest workflow_runtime.test_schema_consistency
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from workflow_runtime.bootstrap import load_module  # noqa: E402

CONTRACTS = "docs/contracts"
SCHEMA_FILES = (
    "task-plan.schema.json",
    "task.schema.json",
    "task-status.schema.json",
    "task-event.schema.json",
    "api-error.schema.json",
)

TASK_REQUIRED_FIELDS = {
    "role_id", "block_id", "task_id", "project_id", "req_refs", "design_refs",
    "spec_version", "contract_version", "goal", "inputs", "outputs", "depends_on",
    "capability", "write_scope", "acceptance", "required_test_ids", "priority",
    "timeout", "retry_budget", "escalation_target",
}


class SchemaMismatch(AssertionError):
    """Schema 与代码常量不一致。"""


def check(condition: Any, message: str) -> None:
    if not condition:
        raise SchemaMismatch(message)


def load_schemas(root: Path = REPO) -> dict[str, dict[str, Any]]:
    base = Path(root) / CONTRACTS
    schemas: dict[str, dict[str, Any]] = {}
    for name in SCHEMA_FILES:
        path = base / name
        check(path.is_file(), f"缺少契约文件: {path}")
        try:
            schemas[name] = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise SchemaMismatch(f"{name} 不是合法 JSON: {error}") from error
    return schemas


def frontend_statuses(root: Path = REPO) -> list[str]:
    """从 TypeScript 常量文件抓 ALL_STATUSES 数组（不执行 TS）。"""
    path = Path(root) / "frontend" / "src" / "constants" / "status.ts"
    check(path.is_file(), f"缺少前端状态常量: {path}")
    text = path.read_text(encoding="utf-8")
    match = re.search(r"ALL_STATUSES[^=]*=\s*\[(.*?)\]", text, re.S)
    check(match is not None, "无法从 status.ts 解析 ALL_STATUSES")
    values = re.findall(r"'([^']+)'|\"([^\"]+)\"", match.group(1))
    return [a or b for a, b in values]


def frontend_labels(root: Path = REPO) -> set[str]:
    path = Path(root) / "frontend" / "src" / "constants" / "status.ts"
    text = path.read_text(encoding="utf-8")
    match = re.search(r"statusLabels[^=]*=\s*\{(.*?)\n\}", text, re.S)
    check(match is not None, "无法从 status.ts 解析 statusLabels")
    return set(re.findall(r"^\s*([A-Z_]+):", match.group(1), re.M))


def verify_schema_consistency(root: Path = REPO) -> dict[str, Any]:
    """返回一致性检查摘要；不一致时抛 SchemaMismatch。"""
    root = Path(root)
    schemas = load_schemas(root)
    status_schema = schemas["task-status.schema.json"]
    event_schema = schemas["task-event.schema.json"]
    plan_schema = schemas["task-plan.schema.json"]
    task_schema = schemas["task.schema.json"]
    error_schema = schemas["api-error.schema.json"]

    orchestrator = load_module("b02", "backend.task_orchestrator")
    gateway = load_module("b04", "b04.gateway")
    gate = load_module("b06", "multiagent_quality.task_gate")

    enum = list(status_schema.get("enum") or [])
    check(enum, "task-status.schema.json 缺少 enum")
    check(set(enum) == set(orchestrator.TASK_STATES) and len(enum) == len(orchestrator.TASK_STATES),
          f"九态枚举不一致: schema={enum} b02={list(orchestrator.TASK_STATES)}")
    ts = frontend_statuses(root)
    check(ts == enum, f"前端 ALL_STATUSES 与 Schema 不一致: {ts} != {enum}")
    check(set(status_schema.get("statusLabels") or {}) == set(enum),
          "statusLabels 的键与九态枚举不一致")
    check(frontend_labels(root) == set(enum), "前端 statusLabels 的键与九态枚举不一致")

    transitions = {
        state: sorted(values) for state, values in (status_schema.get("transitions") or {}).items()
    }
    code_transitions = {
        state: sorted(values) for state, values in orchestrator.ALLOWED_TRANSITIONS.items()
    }
    check(transitions == code_transitions, "合法迁移表与 b02 ALLOWED_TRANSITIONS 不一致")

    schema_events = set(event_schema.get("eventTypes", {}).get("enum") or [])
    check(schema_events == set(orchestrator.EVENT_TYPES),
          f"事件类型不一致: schema={sorted(schema_events)} b02={list(orchestrator.EVENT_TYPES)}")
    check(set(event_schema.get("bindingEvents", {}).get("enum") or []) == set(orchestrator.BINDING_EVENTS),
          "绑定事件集合与 b02 BINDING_EVENTS 不一致")
    check(set(event_schema.get("commitEvents", {}).get("enum") or []) == set(orchestrator.COMMIT_EVENTS),
          "提交事件集合与 b02 COMMIT_EVENTS 不一致")

    def resolve(node: dict[str, Any]) -> dict[str, Any]:
        for _ in range(5):
            if "$ref" not in node:
                return node
            ref = node["$ref"]
            check(ref.startswith("#/$defs/"), f"不支持的 Schema 引用: {ref}")
            node = plan_schema["$defs"][ref.rsplit("/", 1)[-1]]
        raise SchemaMismatch("Schema $ref 循环引用")

    def sha256_pattern() -> str:
        snapshot = resolve(plan_schema["properties"]["input_snapshot"])
        return resolve(snapshot["properties"]["spec_sha256"])["pattern"]

    pattern = sha256_pattern()
    check(gateway.SHA256_PATTERN.pattern == pattern,
          f"B04 哈希正则与 Schema 不一致: {gateway.SHA256_PATTERN.pattern}")
    check(gate.SHA256_PATTERN.pattern == pattern,
          f"B06 哈希正则与 Schema 不一致: {gate.SHA256_PATTERN.pattern}")

    check("REVISION_CONFLICT" in error_schema["$defs"]["errorCode"]["enum"],
          "api-error.schema.json 缺少 REVISION_CONFLICT")
    check(error_schema["statusCodes"]["REVISION_CONFLICT"] == 409,
          "REVISION_CONFLICT 应映射 409")

    check(set(task_schema.get("required") or []) == TASK_REQUIRED_FIELDS,
          "task.schema.json 必填字段与 TASK_ORCHESTRATION.md §2 不一致")
    check({"task", "decision", "checkpoint", "join"}
          == set(task_schema["properties"]["node_type"]["enum"]), "节点类型枚举不完整")
    check({"dep", "pass", "fail", "loop"}
          == set(task_schema["properties"]["edge_type"]["enum"]), "边类型枚举不完整")
    for field in ("revision", "input_hash"):
        check(field in plan_schema["properties"], f"task-plan.schema.json 缺少 {field}")

    return {
        "ok": True,
        "schemas": len(schemas),
        "statuses": len(enum),
        "events": len(schema_events),
        "sha256_pattern": pattern,
    }


def main() -> int:
    try:
        result = verify_schema_consistency()
    except SchemaMismatch as error:
        print(f"FAILED: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    print(f"OK: {result['schemas']} 份 Schema 与代码常量一致")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
