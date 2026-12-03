"""把本地阶段一运行导出为可入库、可复核的语义证据快照。

用法（仓库根目录）：
    python workflow_runtime/export_stage1_evidence.py RUN-FULLSYNTH-B8A8729B \
        --case-id team-todo-fullsynth \
        --out b01-spec-planner/docs/fixtures/team-todo-fullsynth.evidence.json

只读取本地运行文件，不改写运行；语义结论原样保留，不做任何“补通过”处理。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "b02-workflow-agent"))

from backend.phase_bridge import apply_semantic_review, r1_to_design_spec  # noqa: E402

DATA = ROOT / "b02-workflow-agent" / "data"


def _trim_run(run: dict[str, Any]) -> dict[str, Any]:
    board = run.get("blackboard") or {}
    r1 = board.get("r1") or {}
    return {
        "run_id": run.get("run_id"),
        "idea": run.get("idea"),
        "constraints": run.get("constraints"),
        "stage": run.get("stage"),
        "status": run.get("status"),
        "r1": {
            "version": r1.get("version"),
            "r1_id": r1.get("r1_id"),
            "revision": r1.get("revision"),
            "sha256": r1.get("sha256"),
            "status": r1.get("status"),
            "generation_source": r1.get("generation_source"),
            "generation_note": r1.get("generation_note"),
            "confirmation_note": r1.get("confirmation_note"),
            "derived_from_run": r1.get("derived_from_run"),
            "confirmed_by": r1.get("confirmed_by") or [],
            "requirements": r1.get("requirements") or [],
        },
    }


def export(run_id: str, case_id: str, case_kind: str, description: str) -> dict[str, Any]:
    run = json.loads((DATA / f"{run_id}.json").read_text(encoding="utf-8"))
    review = (run.get("blackboard") or {}).get("semantic_review") or {}
    spec = apply_semantic_review(r1_to_design_spec(run, None), review)
    return {
        "schema": "stage1.evidence.v1",
        "case_id": case_id,
        "case_kind": case_kind,
        "description": description,
        "provenance": {
            "source_run_file": f"b02-workflow-agent/data/{run_id}.json（本地运行库，未入库）",
            "source_discussion_run": "RUN-5AC5BBFBB1",
            "requirements_note": (
                "需求编号与来源为真实讨论 RUN-5AC5BBFBB1；需求文本按确定性消歧裁决改写，"
                "改写口径见产物中的 design_decisions。"
            ),
            "design_note": (
                "契约按已裁决口径确定性合成，generation_source=deterministic-synth，"
                "不冒充模型生成。"
            ),
            "semantic_review_note": (
                "四角色语义评审为真实模型输出；reviewed_sha256 绑定当前规格内容，"
                "内容变化即失效。"
            ),
        },
        "run": _trim_run(run),
        "design_spec": spec,
        "semantic_review": review,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_id")
    parser.add_argument("--case-id", required=True)
    parser.add_argument("--case-kind", default="synthetic-disambiguated")
    parser.add_argument("--description", default="")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    evidence = export(args.run_id, args.case_id, args.case_kind, args.description)
    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    review = evidence["semantic_review"]
    print(f"WROTE {out.relative_to(ROOT)}")
    print(
        f"case={args.case_id} run={args.run_id} "
        f"semantic={review.get('semantic_status')} source={review.get('review_source')} "
        f"baseline={evidence['design_spec']['baseline']['baseline_id']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
