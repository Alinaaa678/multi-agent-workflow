from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.contract_consistency import find_issues, repair  # noqa: E402


def _base_contract() -> dict:
    return {
        "operations": [
            {
                "op_id": "OP-R1", "name": "创建待办", "method": "POST", "path": "/api/todos",
                "authenticated": True, "req_refs": ["R1"],
                "request_fields": [{"name": "title", "type": "string", "required": True, "bounds": {"min_length": 1}, "source": "requirement", "bound_ref": "OP-R1.request.title"}],
                "response_fields": [{"name": "todo_id", "type": "string", "required": True, "bounds": {}, "source": "requirement", "bound_ref": ""}],
                "required": ["title"], "status": 201, "data": "object",
                "semantics": "标题为空返回 400 TODO_TITLE_REQUIRED；成功返回 201。",
                "errors": ["TODO_TITLE_REQUIRED", "AUTH_REQUIRED"],
            }
        ],
        "errors": {"TODO_TITLE_REQUIRED": 400, "AUTH_REQUIRED": 401},
        "field_bounds": {"OP-R1.request.title": {"name": "title", "type": "string", "required": True, "min_length": 1, "source": "requirement"}},
        "response_envelope": {"data": {"type": "object"}, "error": {"type": "object"}, "meta": {"type": "object"}},
        "data_model": [{"entity": "Todo", "req_refs": ["R1"], "fields": [{"name": "todo_id", "type": "string", "required": True, "bounds": {}, "source": "requirement", "bound_ref": ""}]}],
        "nonfunctional": [{"id": "NF-1", "requirement": "性能", "target": "P95<500ms", "measurement_status": "planned_not_run"}],
    }


class ContractConsistencyTests(unittest.TestCase):
    def test_clean_contract_has_no_issues(self):
        self.assertEqual([], find_issues(_base_contract()))

    def test_detects_unregistered_error_code_in_errors_list(self):
        contract = _base_contract()
        contract["operations"][0]["errors"].append("UNREGISTERED_CODE")
        issues = find_issues(contract)
        self.assertTrue(any(i["kind"] == "unregistered_error" and i["code"] == "UNREGISTERED_CODE" for i in issues))

    def test_detects_unregistered_error_code_in_semantics(self):
        contract = _base_contract()
        contract["operations"][0]["semantics"] += " 越权时返回 403 TODO_FORBIDDEN。"
        issues = find_issues(contract)
        self.assertTrue(any(i["kind"] == "unregistered_error" and i["code"] == "TODO_FORBIDDEN" for i in issues))

    def test_detects_status_mismatch(self):
        contract = _base_contract()
        contract["operations"][0]["semantics"] = "标题为空返回 422 TODO_TITLE_REQUIRED。"
        issues = find_issues(contract)
        self.assertTrue(any(i["kind"] == "status_mismatch" and i["code"] == "TODO_TITLE_REQUIRED" and i["expected"] == 400 and i["actual"] == 422 for i in issues))

    def test_repair_closes_all_issues(self):
        contract = _base_contract()
        contract["operations"][0]["errors"].append("UNREGISTERED_CODE")
        contract["operations"][0]["semantics"] += " 越权时返回 403 TODO_FORBIDDEN。标题为空返回 422 TODO_TITLE_REQUIRED。"
        fixed, count = repair(contract)
        self.assertGreaterEqual(count, 1)
        self.assertEqual([], find_issues(fixed))
        self.assertIn("UNREGISTERED_CODE", fixed["errors"])
        self.assertIn("TODO_FORBIDDEN", fixed["errors"])
        self.assertEqual(400, fixed["errors"]["TODO_TITLE_REQUIRED"])

    def test_detects_dangling_op_ref(self):
        contract = _base_contract()
        contract["operations"][0]["semantics"] += " 状态迁移参见 OP-R9-DETAIL。"
        issues = find_issues(contract)
        self.assertTrue(any(i["kind"] == "dangling_op_ref" and i["code"] == "OP-R9-DETAIL" for i in issues))

    def test_repair_fills_enum_gap(self):
        contract = _base_contract()
        contract["operations"][0]["response_fields"][0]["bounds"] = {"enum": ["open", "completed"]}
        contract["operations"][0]["response_fields"][0]["bound_ref"] = "OP-R1.response.todo_id"
        contract["field_bounds"]["OP-R1.response.todo_id"] = {"name": "todo_id", "type": "string", "required": True, "source": "requirement"}
        issues = find_issues(contract)
        self.assertTrue(any(i["kind"] == "enum_gap" for i in issues))
        fixed, _ = repair(contract)
        self.assertEqual([], find_issues(fixed))
        self.assertEqual(["open", "completed"], fixed["field_bounds"]["OP-R1.response.todo_id"]["enum"])


if __name__ == "__main__":
    unittest.main()
