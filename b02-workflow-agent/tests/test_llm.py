from __future__ import annotations

import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))

from workflow_runtime.canonical import canonical_hash
from backend.adapters import RequirementGateway
from backend.errors import AgentExecutionError
from backend.llm import LLMConfig, OpenAICompatibleClient


class FakeResponse:
    def __init__(self, payload: dict):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.payload


class LlmAdapterTests(unittest.TestCase):
    def test_openai_compatible_json_response_is_parsed(self):
        client = OpenAICompatibleClient(LLMConfig(base_url="https://example.test", model="demo", api_key="secret", enabled=True))
        payload = {"choices": [{"message": {"content": '{"requirements": []}'}}]}
        with patch("backend.llm.urlopen", return_value=FakeResponse(payload)):
            self.assertEqual({"requirements": []}, client.complete_json(system="system", user="user"))

    def test_length_finish_reason_reports_truncation_before_json_parse(self):
        client = OpenAICompatibleClient(LLMConfig(
            base_url="https://example.test", model="demo", api_key="secret", enabled=True
        ))
        payload = {"choices": [{
            "message": {"content": '{"requirements": ['}, "finish_reason": "length",
        }]}
        with patch("backend.llm.urlopen", return_value=FakeResponse(payload)):
            with self.assertRaisesRegex(AgentExecutionError, "max_tokens.*JSON 不完整"):
                client.complete_json(system="system", user="user")

    def test_public_config_never_exposes_api_key(self):
        client = OpenAICompatibleClient(LLMConfig(api_key="secret", enabled=True))
        public = client.config.public()
        self.assertTrue(public["key_configured"])
        self.assertNotIn("secret", json.dumps(public))

    def test_local_fallback_changes_requirements_by_idea(self):
        gateway = RequirementGateway(OpenAICompatibleClient(LLMConfig(enabled=False)))
        common = {"constraints": "", "problem": "", "proposal_draft": "", "claims": [], "objections": [], "open_questions": [], "decisions": []}
        chat = gateway.prepare_draft({**common, "idea": "我想制作一个聊天社交系统"})
        lost = gateway.prepare_draft({**common, "idea": "我想制作一个校园失物招领系统"})
        self.assertNotEqual(
            [item["description"] for item in chat["requirements"]],
            [item["description"] for item in lost["requirements"]],
        )
        self.assertNotEqual(len(chat["requirements"]), len(lost["requirements"]))
        self.assertEqual("local-heuristic", chat["generation_source"])
        self.assertEqual("local-heuristic", lost["generation_source"])

    def test_normalize_requirements_keeps_string_constraints_whole(self):
        raw = [{
            "req_id": "REQ-01",
            "description": "用户可以登录。",
            "acceptance": ["登录成功后生成会话"],
            "constraints": "必须复用统一登录\n不得公开手机号",
        }, {
            "req_id": "REQ-02",
            "description": "用户可以发布信息。",
            "acceptance": ["发布成功后立即可见"],
            "constraints": ["仅校内实名用户"],
        }]
        normalized = RequirementGateway._normalize_requirements(raw)
        self.assertEqual(["必须复用统一登录", "不得公开手机号"], normalized[0]["constraints"])
        self.assertEqual(["仅校内实名用户"], normalized[1]["constraints"])

    def test_normalize_requirements_accepts_list_constraints(self):
        raw = [{
            "req_id": "REQ-01",
            "description": "用户可以登录。",
            "acceptance": ["登录成功后生成会话"],
            "constraints": ["仅校内实名用户", "控制成本"],
        }, {
            "req_id": "REQ-02",
            "description": "用户可以发布信息。",
            "acceptance": ["发布成功后立即可见"],
            "constraints": [],
        }]
        normalized = RequirementGateway._normalize_requirements(raw)
        self.assertEqual(["仅校内实名用户", "控制成本"], normalized[0]["constraints"])
        self.assertEqual([], normalized[1]["constraints"])

    def test_complete_json_records_stable_model_call_artifact(self):
        records = []
        client = OpenAICompatibleClient(
            LLMConfig(base_url="https://example.test", model="demo", api_key="secret", enabled=True),
            model_call_recorder=records.append,
        )
        payload = {
            "choices": [{"message": {"content": '{"requirements": []}'}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 5},
        }
        context = {"run_id": "RUN-LLM-1", "node_id": "PROPOSAL_REVIEW", "role": "产品经理"}
        with patch("backend.llm.urlopen", return_value=FakeResponse(payload)):
            first = client.complete_json(system="system", user="user", context=context)
            second = client.complete_json(system="system", user="user", context=context)
        self.assertEqual(first, second)
        self.assertEqual(2, len(records))
        self.assertEqual(records[0]["input_hash"], records[1]["input_hash"])
        self.assertEqual(records[0]["output_hash"], records[1]["output_hash"])
        self.assertEqual(canonical_hash({"system": "system", "user": "user"}), records[0]["input_hash"])
        self.assertEqual(canonical_hash(first), records[0]["output_hash"])
        self.assertEqual({"input_tokens": 12, "output_tokens": 5}, records[0]["usage"])
        self.assertGreaterEqual(records[0]["latency_ms"], 0)
        self.assertEqual("success", records[0]["status"])
        self.assertEqual("RUN-LLM-1", records[0]["run_id"])

    def test_failed_call_is_recorded_and_original_exception_reraised(self):
        records = []
        client = OpenAICompatibleClient(
            LLMConfig(enabled=False),
            model_call_recorder=records.append,
        )
        with self.assertRaisesRegex(AgentExecutionError, "未启用或缺少 API Key"):
            client.complete_json(system="system", user="user", context={"run_id": "RUN-LLM-2"})
        self.assertEqual(1, len(records))
        self.assertEqual("failed", records[0]["status"])
        self.assertEqual("AgentExecutionError", records[0]["error_code"])
        self.assertIsNone(records[0]["output_hash"])
        self.assertRegex(records[0]["input_hash"], r"^[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()
