"""B04 runner 与 B06 受控测试之间的签名证据桥。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

SIGNED_LOG_DIR = ".b06-evidence"


def load_key(env_name: str = "B06_EVIDENCE_KEY") -> bytes | None:
    """从环境变量读取至少 32 字节的十六进制密钥。"""
    raw = os.environ.get(env_name, "").strip()
    if not raw:
        return None
    try:
        key = bytes.fromhex(raw)
    except ValueError:
        return None
    return key if len(key) >= 32 else None


def evidence_context(
    run: dict[str, Any], task_id: str, attempt_id: int, candidate_commit: str
) -> dict[str, Any]:
    return {
        "run_id": run["run_id"], "plan_version": run["plan_version"],
        "input_snapshot": run["input_snapshot"], "task_id": task_id,
        "attempt_id": attempt_id, "candidate_commit": candidate_commit,
    }


def build_evidence(
    *,
    artifact_root: Path,
    deliverables_root: Path,
    context: dict[str, Any],
    suite_path: str,
    required_test_ids: list[str],
    required_artifacts: list[str],
    key: bytes | None = None,
) -> dict[str, Any] | None:
    if not suite_path or not required_test_ids:
        return None
    secret = key if key is not None else load_key()
    if secret is None:
        return None
    suite_file = Path(suite_path).resolve(strict=True)
    if suite_file.is_relative_to(deliverables_root.resolve()):
        raise ValueError("签名测试套件必须在生成产物目录之外。")
    suite = json.loads(suite_file.read_text(encoding="utf-8"))
    if not isinstance(suite, dict) or not isinstance(suite.get("cases"), list):
        raise ValueError("签名测试套件缺少 cases 数组。")
    cases = [case for case in suite["cases"]
             if isinstance(case, dict) and case.get("test_id") in required_test_ids]
    if not cases:
        return None
    artifacts = suite.get("required_artifacts", [])
    if not isinstance(artifacts, list):
        raise ValueError("签名测试套件的 required_artifacts 必须是数组。")

    from multiagent_quality.runner import run_suite

    selected = {**suite, "cases": cases,
                "required_artifacts": list(dict.fromkeys([*artifacts, *required_artifacts]))}
    return run_suite(selected, context=context, root=artifact_root, key=secret, log_directory=SIGNED_LOG_DIR)


def make_evidence_verifier(deliverables_root: Path):
    root = deliverables_root.resolve()

    def verify(*, task, run, result, envelope):
        secret = load_key()
        if secret is None:
            return None
        from multiagent_quality.evidence import check_evidence

        run_root = (root / run["run_id"]).resolve()
        run_root.relative_to(root)
        artifacts = {item["path"]: item["sha256"] for item in result["artifacts"]}
        outcome = check_evidence(
            envelope, key=secret, artifact_root=run_root,
            expected_context=evidence_context(run, task["task_id"], result["attempt_id"], result["candidate_commit"]),
            required_test_ids=task.get("required_test_ids") or [],
            required_artifacts=list(artifacts),
        )
        if outcome["accepted"]:
            signed = {item["path"]: item["sha256"] for item in envelope["report"]["artifacts"]}
            if any(signed.get(path) != digest for path, digest in artifacts.items()):
                return {"accepted": False, "reasons": ["候选产物摘要与已签名测试报告不一致。"]}
        return outcome

    return verify
