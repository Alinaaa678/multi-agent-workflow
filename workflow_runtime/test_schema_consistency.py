"""C-3 回归测试：Schema 与代码常量漂移必须被检查抓到。"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from workflow_runtime.check_schemas import (
    REPO,
    SchemaMismatch,
    verify_schema_consistency,
)


def schema_sandbox() -> tuple[Path, dict[str, Path]]:
    root = Path(tempfile.mkdtemp(prefix="schema-check-"))
    contracts = root / "docs" / "contracts"
    contracts.mkdir(parents=True)
    for path in (REPO / "docs" / "contracts").glob("*.json"):
        shutil.copy(path, contracts / path.name)
    constants = root / "frontend" / "src" / "constants"
    constants.mkdir(parents=True)
    shutil.copy(REPO / "frontend" / "src" / "constants" / "status.ts", constants / "status.ts")
    paths = {
        "status": contracts / "task-status.schema.json",
        "plan": contracts / "task-plan.schema.json",
        "frontend": constants / "status.ts",
    }
    return root, paths


def dump(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


class SchemaConsistencyTests(unittest.TestCase):
    def test_real_contracts_are_consistent(self):
        summary = verify_schema_consistency(REPO)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["statuses"], 9)
        self.assertEqual(summary["events"], 12)

    def test_wrong_status_enum_is_detected(self):
        root, paths = schema_sandbox()
        try:
            data = json.loads(paths["status"].read_text(encoding="utf-8"))
            data["enum"][0] = "PENDING_TYPO"
            dump(paths["status"], data)
            with self.assertRaises(SchemaMismatch):
                verify_schema_consistency(root)
        finally:
            shutil.rmtree(root)

    def test_wrong_sha256_pattern_is_detected(self):
        root, paths = schema_sandbox()
        try:
            data = json.loads(paths["plan"].read_text(encoding="utf-8"))
            data["$defs"]["sha256"]["pattern"] = "^.+$"
            dump(paths["plan"], data)
            with self.assertRaises(SchemaMismatch):
                verify_schema_consistency(root)
        finally:
            shutil.rmtree(root)

    def test_wrong_frontend_status_is_detected(self):
        root, paths = schema_sandbox()
        try:
            text = paths["frontend"].read_text(encoding="utf-8")
            paths["frontend"].write_text(text.replace("'PENDING'", "'WAITING'"), encoding="utf-8")
            with self.assertRaises(SchemaMismatch):
                verify_schema_consistency(root)
        finally:
            shutil.rmtree(root)


if __name__ == "__main__":
    unittest.main()
