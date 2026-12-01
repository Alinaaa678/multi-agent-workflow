"""D-5：使用已有 C2 活动规格执行真实 runner，不回退 mock。

脚本只登记真实执行、哈希、模型调用与 HTTP 可打开性。核心交互必须由浏览器
另行验证后写入 browser_verification；脚本本身不会把静态检查冒充交互验收。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:7100"
FIXTURE = ROOT / "b01-spec-planner" / "docs" / "fixtures" / "campus-activity-signup.spec.json"
EVIDENCE = ROOT / "work" / "_validation" / "campus-activity-signup.c3.json"
TRACKED_EVIDENCE = FIXTURE.with_name("campus-activity-signup.c3.json")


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


def save(evidence: dict) -> None:
    serialized = json.dumps(evidence, ensure_ascii=False, indent=2) + "\n"
    EVIDENCE.write_text(serialized, encoding="utf-8")
    TRACKED_EVIDENCE.write_text(serialized, encoding="utf-8")


def artifact_inventory(run_id: str) -> list[dict]:
    root = ROOT / "work" / "deliverables" / run_id
    if not root.is_dir():
        return []
    result = []
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        body = path.read_bytes()
        result.append({
            "path": path.relative_to(root).as_posix(),
            "bytes": len(body),
            "sha256": hashlib.sha256(body).hexdigest(),
        })
    return result


def main() -> None:
    health = request("GET", "/api/health")
    if health["task_api"].get("execution_mode") != "runner":
        raise RuntimeError("7100 不是 runner 模式；拒绝用 mock 生成 C3 证据。")
    if not health["llm"].get("enabled"):
        raise RuntimeError("7100 的真实模型仍未启用；未创建 C3 运行。")
    spec = json.loads(FIXTURE.read_text(encoding="utf-8"))
    if spec.get("generation_source") != "llm" or not spec.get("phase1_source"):
        raise RuntimeError("活动规格缺少真实讨论来源，不能从 C0/C1 直接冒充 C3。")

    import os
    existing_run_id = os.getenv("C3_EXISTING_RUN_ID", "").strip()
    if existing_run_id:
        evidence = json.loads(EVIDENCE.read_text(encoding="utf-8"))
        if evidence.get("run_id") != existing_run_id:
            raise RuntimeError("恢复运行与现有证据文件的 run_id 不一致。")
        run_id = existing_run_id
        created = {
            "plan": evidence["plan"],
            "run": request("GET", f"/api/task-runs/{run_id}")["run"],
        }
        technical_markers = ("大模型 API 连接失败", "大模型输出达到 max_tokens 上限")
        failed_technical = [
            item["task_id"] for item in created["run"]["tasks"]
            if item["state"] == "FAILED"
            and any(marker in str(item.get("error") or "") for marker in technical_markers)
        ]
        for task_id in failed_technical:
            recovered = request("POST", f"/api/task-runs/{run_id}/recover", {"task_id": task_id})["recovery"]
            created["run"] = recovered["run"]
            print(
                f"TECHNICAL_RECOVERY={task_id} NEXT_ATTEMPT={recovered['next_attempt_id']} "
                f"DOWNSTREAM={recovered['resumed_downstream']}",
                flush=True,
            )
        print(f"RESUME_RUN_ID={run_id}", flush=True)
    else:
        run_id = "TASK-RUN-C3-" + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        evidence = {
            "case": "校园活动报名与签到工具",
            "maturity": "C2_REAL_EXECUTION_PENDING_BROWSER",
            "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "run_id": run_id,
            "model": health["llm"],
            "source": {
                "fixture": FIXTURE.relative_to(ROOT).as_posix(),
                "phase1_source": spec["phase1_source"],
                "baseline": spec.get("baseline"),
            },
            "browser_verification": {"status": "PENDING", "checks": []},
        }
        created = request("POST", "/api/task-runs/from-spec", {
            "spec_path": FIXTURE.relative_to(ROOT).as_posix(),
            "source_metadata": spec["phase1_source"],
            "run_id": run_id,
        })
    evidence["plan"] = created["plan"]
    evidence["run"] = created["run"]
    save(evidence)
    print(f"RUN_ID={run_id}", flush=True)
    print(f"PLAN={created['plan']['plan_id']} TASKS={created['plan']['task_count']}", flush=True)

    max_steps = created["plan"]["task_count"] * 4 + 30
    for index in range(max_steps):
        current = evidence["run"]
        if current["status"] in ("SUCCEEDED", "FAILED", "BLOCKED"):
            break
        stepped = request("POST", f"/api/task-runs/{run_id}/step", {})
        evidence["run"] = stepped["run"]
        evidence["artifacts"] = artifact_inventory(run_id)
        save(evidence)
        snapshot = stepped["run"]
        print(
            f"STEP={index + 1} STATUS={snapshot['status']} "
            f"DONE={snapshot['completed']}/{snapshot['total']} DISPATCHED={stepped['dispatched']}",
            flush=True,
        )
        if not stepped["dispatched"] and not stepped["transitions"]:
            break

    run = request("GET", f"/api/task-runs/{run_id}")["run"]
    events = request("GET", f"/api/task-runs/{run_id}/events?limit=5000")["events"]
    model_calls = request("GET", f"/api/task-runs/{run_id}/model-calls?limit=5000")["model_calls"]
    replay = request("POST", f"/api/task-runs/{run_id}/replay", {})["replay"]
    evidence.update({
        "run": run,
        "events": events,
        "model_calls": model_calls,
        "usage_total": {
            "input_tokens": sum((item.get("usage") or {}).get("input_tokens", 0) for item in model_calls),
            "output_tokens": sum((item.get("usage") or {}).get("output_tokens", 0) for item in model_calls),
        },
        "replay": replay,
        "artifacts": artifact_inventory(run_id),
    })
    save(evidence)

    if run["status"] != "SUCCEEDED":
        failed = [
            {"task_id": item["task_id"], "state": item["state"], "error": item.get("error"), "known_issues": item.get("known_issues")}
            for item in run["tasks"] if item["state"] != "SUCCEEDED"
        ]
        raise RuntimeError("真实 runner 未完成：" + json.dumps(failed, ensure_ascii=False))
    submitted = [item for item in events if item["type"] == "TASK_OUTPUT_SUBMITTED"]
    assert len(submitted) == run["total"], (len(submitted), run["total"])
    assert all(item["payload"].get("execution_mode") == "runner" for item in submitted)
    assert all(item["payload"].get("simulated") is False for item in submitted)
    assert replay["consistent"] and not replay["mismatches"], replay
    assert model_calls and all(item["run_id"] == run_id for item in model_calls)
    assert any(item["path"] == "index.html" for item in evidence["artifacts"])

    preview_path = run.get("deliverable_url")
    assert preview_path == f"/preview/{run_id}/", preview_path
    with urlopen(BASE + preview_path, timeout=15) as response:
        html = response.read().decode("utf-8")
        assert response.status == 200 and "<html" in html.lower() and "<script" in html.lower()
    evidence["preview"] = {
        "url": preview_path,
        "http_status": 200,
        "html_sha256": hashlib.sha256(html.encode("utf-8")).hexdigest(),
        "static_structure": "PASS",
        "interaction": "PENDING_BROWSER_VERIFICATION",
    }
    save(evidence)
    print(f"PREVIEW={BASE + preview_path}", flush=True)
    print(f"MODEL_CALLS={len(model_calls)} USAGE={evidence['usage_total']}", flush=True)
    print("REAL_EXECUTION=PASS; BROWSER_INTERACTION=PENDING", flush=True)


if __name__ == "__main__":
    main()
