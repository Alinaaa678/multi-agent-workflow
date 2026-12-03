from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:7100"
FIXTURE = ROOT / "b01-spec-planner" / "docs" / "fixtures" / "campus-textbook-exchange.spec.json"
EVIDENCE = FIXTURE.with_name("campus-textbook-exchange.evidence.json")
FIRST_MESSAGE = "首期仅面向校内实名用户；教材公开列表不得展示手机号、学号或精确宿舍位置。"
SECOND_MESSAGE = "交换仅支持当面交割和免费交换，不接支付；发布教材必须有书名、ISBN、成色和联系方式可见范围。"


def request(method: str, path: str, payload: dict | None = None, timeout: int = 600) -> dict:
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = Request(
        BASE + path,
        data=body,
        method=method,
        headers={"Accept": "application/json", "Content-Type": "application/json"},
    )
    try:
        with urlopen(req, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {path} -> HTTP {error.code}: {detail}") from error


def messages(run_id: str) -> list[dict]:
    return request("GET", f"/api/runs/{run_id}/messages")["messages"]


def main() -> None:
    health = request("GET", "/api/health")
    if not health["llm"].get("enabled"):
        raise RuntimeError("7100 的真实模型仍未启用；未创建案例。")

    # 可复用已经完成的真实讨论，仅重跑本轮新增的契约细化与语义复审。
    # 这样语义验收不会为了覆盖旧证据而重复产生整轮讨论费用。
    import os
    existing_run_id = os.getenv("TEXTBOOK_EXISTING_RUN_ID", "").strip()
    if existing_run_id:
        run_id = existing_run_id
        final = request("GET", f"/api/runs/{run_id}")["run"]
        print(f"REUSE_REAL_RUN_ID={run_id}", flush=True)
    else:
        run = request("POST", "/api/runs", {
            "idea": "校园二手教材交换平台",
            "constraints": "移动端、隐私、成本可控、复用统一登录",
            "scenario": "normal",
            "max_rounds": 2,
            "mode": "full",
        })["run"]
        run_id = run["run_id"]
        print(f"RUN_ID={run_id}", flush=True)

        first = request("POST", f"/api/runs/{run_id}/messages", {"content": FIRST_MESSAGE})["message"]
        intake = request("POST", f"/api/runs/{run_id}/step", {})
        assert intake["run"]["stage"] == "DIVERGE" and intake["run"]["status"] == "READY", intake
        first_stored = next(item for item in messages(run_id) if item["message_id"] == first["message_id"])
        assert first_stored["consumed_at"] and first_stored["applied_to"] == f"BL-{run_id}", first_stored
        assert intake["run"]["blackboard"]["generation_sources"]["request_framing"] == "llm"
        print(f"FIRST_CONSUMED=INTAKE:{first['message_id']}", flush=True)

        second = request("POST", f"/api/runs/{run_id}/messages", {"content": SECOND_MESSAGE})["message"]
        divergence = request("POST", f"/api/runs/{run_id}/step", {})
        assert divergence["run"]["stage"] == "CLUSTER" and divergence["run"]["status"] == "READY", divergence
        second_stored = next(item for item in messages(run_id) if item["message_id"] == second["message_id"])
        assert second_stored["consumed_at"] and second_stored["applied_to"] == f"BL-{run_id}", second_stored
        assert len(divergence["run"]["blackboard"]["claims"]) == 4
        assert all(item["generation_source"] == "llm" for item in divergence["run"]["blackboard"]["claims"])
        print(f"SECOND_CONSUMED=DIVERGE:{second['message_id']}", flush=True)

        final = request("POST", f"/api/runs/{run_id}/until-control-point", {})["run"]
    if final["status"] != "COMPLETED" or not final["blackboard"].get("r1"):
        raise RuntimeError(f"真实讨论未发布 R1：{final['status']} {final['stage']} {final.get('failure')}")
    r1 = final["blackboard"]["r1"]
    assert r1["status"] == "CONFIRMED" and r1["generation_source"] == "llm", r1
    assert len(r1["confirmed_by"]) == 4
    print(f"R1_CONFIRMED={r1['r1_id']}", flush=True)

    previous_spec = request("GET", f"/api/runs/{run_id}/design-spec")["design_spec"]
    reuse_refinement = os.getenv("TEXTBOOK_REUSE_REFINEMENT", "").strip() == "1"
    if reuse_refinement:
        refined = previous_spec
        print(f"REUSE_REFINED_BASELINE={refined['baseline']['baseline_id']}", flush=True)
    else:
        refined = request("POST", f"/api/runs/{run_id}/refine-design", {})["design_spec"]
        # 多次修订必须链接到调用前的最新版，而不是永远链接到最初基线。
        assert refined["baseline"]["parent_baseline_id"] == previous_spec["baseline"]["baseline_id"]
        assert refined["baseline"]["revision"] == previous_spec["baseline"]["revision"] + 1
    assert refined["generation_source"] == "llm"
    assert refined["baseline"]["generation_source"] == "llm"
    assert refined["baseline"]["r1_sha256"] == r1["sha256"]
    assert refined["design_review"]["structural_status"] == "PASSED", refined["design_review"]
    print(f"DESIGN_REFINED={refined['baseline']['baseline_id']}", flush=True)

    reviewed = request("POST", f"/api/runs/{run_id}/semantic-review", {})["design_spec"]
    spec = request("GET", f"/api/runs/{run_id}/design-spec")["design_spec"]
    latest = request("GET", f"/api/runs/{run_id}")["run"]
    model_calls = request("GET", f"/api/task-runs/{run_id}/model-calls?limit=5000")["model_calls"]
    assert spec["generation_source"] == "llm" and spec["baseline"]["generation_source"] == "llm"
    assert spec["baseline"]["baseline_id"] == refined["baseline"]["baseline_id"]
    assert spec["baseline"]["r1_sha256"] == r1["sha256"]
    assert reviewed["design_review"]["semantic_review"]["review_source"] == "llm"
    assert len(reviewed["design_review"]["semantic_review"]["signoffs"]) == 4
    assert model_calls and all(item["run_id"] == run_id for item in model_calls)

    stored_messages = messages(run_id)
    consumed_events = [
        event for event in latest["events"]
        if event["type"] == "MESSAGES_CONSUMED"
    ]
    evidence = {
        "case": "校园二手教材交换平台",
        "maturity": "C2",
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": health["llm"],
        "run_id": run_id,
        "status": latest["status"],
        "r1": r1,
        "generation_sources": latest["blackboard"].get("generation_sources", {}),
        "messages": stored_messages,
        "message_boundary_events": consumed_events,
        "decisions": latest["blackboard"]["decisions"],
        "claims": latest["blackboard"]["claims"],
        "objections": latest["blackboard"]["objections"],
        "proposal_signoffs": latest["blackboard"]["signoffs"],
        "design_refinement": latest["blackboard"].get("design_refinement"),
        "semantic_review": reviewed["design_review"]["semantic_review"],
        "design_review": spec["design_review"],
        "baseline": spec["baseline"],
        "phase1_source": spec["phase1_source"],
        "model_calls": model_calls,
        "usage_total": {
            "input_tokens": sum((item.get("usage") or {}).get("input_tokens", 0) for item in model_calls),
            "output_tokens": sum((item.get("usage") or {}).get("output_tokens", 0) for item in model_calls),
        },
        "note": "语义结论按四角色真实输出记录；PENDING_AGENT_REVIEW 不得改写为 PASSED。阶段二 mock 不构成 C3。",
    }
    FIXTURE.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    EVIDENCE.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"FIXTURE={FIXTURE}", flush=True)
    print(f"EVIDENCE={EVIDENCE}", flush=True)
    print(f"SEMANTIC={spec['design_review']['semantic_status']}", flush=True)
    print("REAL_C2=PASS", flush=True)


if __name__ == "__main__":
    main()
