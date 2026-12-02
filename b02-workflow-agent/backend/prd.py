from __future__ import annotations

import ast
import copy
import json
import re
from typing import Any


_PROPOSAL_LABELS = {
    "title": "方案名称",
    "background": "背景",
    "summary": "方案说明",
    "objectives": "产品目标",
    "mvp": "MVP 范围",
    "scope_in": "首期包含",
    "scope_out": "首期不做",
    "key_flows": "核心流程",
    "privacy_and_security": "隐私与安全",
    "architecture": "技术方案",
    "risks": "风险与应对",
    "risk": "风险",
    "level": "等级",
    "mitigation": "应对措施",
    "validation_plan": "验证计划",
    "hypotheses": "待验证假设",
    "experiments": "验证方式",
    "success_metrics": "成功指标",
    "exit_criteria": "调整条件",
    "open_questions": "开放问题",
}


def parse_proposal(raw: Any) -> dict[str, Any]:
    """把历史运行中的 JSON、Python 字典字符串或 Markdown 统一为可读结构。"""
    if isinstance(raw, dict):
        return copy.deepcopy(raw)
    text = str(raw or "").strip()
    text = re.sub(r"\n?<!--\s*generation_source:[^>]+-->\s*$", "", text).strip()
    if not text:
        return {}
    for parser in (json.loads, ast.literal_eval):
        try:
            parsed = parser(text)
        except (ValueError, SyntaxError, json.JSONDecodeError):
            continue
        if isinstance(parsed, dict):
            return parsed
        if parsed is not None:
            return {"summary": str(parsed)}
    return {"summary": text}


def _coalesce_text_list(value: Any) -> list[str]:
    """把历史上被误拆成单个字符的约束/验收列表重新拼回整句。

    这类数据源于早期需求归一化把字符串按字符迭代；只影响展示与导出，
    不会改写原始运行、也不影响已记录的 R1 哈希。
    """
    if not isinstance(value, list):
        return value
    items = [str(item).strip() for item in value if str(item).strip()]
    if len(items) >= 2 and all(len(item) == 1 for item in items):
        return ["".join(items)]
    return items


def current_prd_revision(run: dict[str, Any]) -> int:
    board = run.get("blackboard") or {}
    r1 = board.get("r1") or {}
    if r1:
        return int(r1.get("revision") or 1)
    return int(board.get("prd_revision") or 0)


def prd_snapshot(run: dict[str, Any], *, note: str = "", edited_at: str = "") -> dict[str, Any]:
    board = run.get("blackboard") or {}
    r1 = board.get("r1") or {}
    draft = board.get("requirements_draft") or {}
    requirements = r1.get("requirements") if r1 else draft.get("requirements")
    source = str(r1.get("generation_source") or draft.get("generation_source") or "local-heuristic")
    requirements = copy.deepcopy(list(requirements or []))
    for item in requirements:
        if isinstance(item, dict):
            for field in ("acceptance", "constraints"):
                if isinstance(item.get(field), list):
                    item[field] = _coalesce_text_list(item[field])
    return {
        "revision": current_prd_revision(run),
        "r1_id": r1.get("r1_id"),
        "parent_r1_id": r1.get("parent_r1_id"),
        "sha256": r1.get("sha256"),
        "status": str(r1.get("status") or draft.get("status") or "DRAFT"),
        "generation_source": source,
        "confirmed_by": list(r1.get("confirmed_by") or []),
        "edited_at": edited_at or str(r1.get("edited_at") or run.get("updated_at") or ""),
        "note": note or ("用户修订版本" if source == "user-edit" else "讨论产出"),
        "overview": {
            "idea": str(run.get("idea") or ""),
            "constraints": str(run.get("constraints") or ""),
            "problem": str(board.get("problem") or ""),
            "assumptions": list(board.get("assumptions") or []),
        },
        "proposal": parse_proposal(board.get("proposal_draft")),
        "requirements": requirements,
        "open_questions": list(board.get("open_questions") or []),
    }


def build_prd_document(run: dict[str, Any]) -> dict[str, Any]:
    """页面、编辑接口与导出共用的 PRD 读模型，不包含流程事件或控制伪代码。"""
    board = run.get("blackboard") or {}
    current = prd_snapshot(run)
    versions = copy.deepcopy(board.get("prd_versions") or [])
    if not versions:
        versions = [copy.deepcopy(current)]
    versions.sort(key=lambda item: int(item.get("revision") or 0), reverse=True)
    return {
        "schema_version": "prd.v1",
        "run_id": run["run_id"],
        "title": str(run.get("idea") or "未命名项目"),
        "updated_at": run.get("updated_at"),
        **current,
        "versions": versions,
    }


def _label(key: Any) -> str:
    return _PROPOSAL_LABELS.get(str(key), str(key).replace("_", " "))


def _scalar(value: Any) -> str:
    if value is None:
        return "未填写"
    if isinstance(value, bool):
        return "是" if value else "否"
    return str(value)


def _append_proposal_value(lines: list[str], value: Any, level: int) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            lines.extend(["", f"{'#' * min(level, 5)} {_label(key)}", ""])
            _append_proposal_value(lines, item, level + 1)
        return
    if isinstance(value, list):
        if not value:
            lines.append("暂无。")
            return
        for item in value:
            if isinstance(item, dict):
                parts = [f"**{_label(key)}**：{_scalar(val)}" for key, val in item.items() if not isinstance(val, (dict, list))]
                lines.append(f"- {'；'.join(parts) if parts else _scalar(item)}")
                for key, nested in item.items():
                    if isinstance(nested, (dict, list)):
                        lines.append("")
                        _append_proposal_value(lines, nested, level + 1)
            elif isinstance(item, list):
                lines.append(f"- {_scalar(item)}")
            else:
                lines.append(f"- {_scalar(item)}")
        return
    lines.append(_scalar(value))


def _source_label(source: str) -> str:
    return {
        "llm": "真实模型讨论",
        "user-edit": "用户修订",
        "local-heuristic": "离线规则讨论",
        "local-offline-fallback": "离线规则讨论",
    }.get(source, source or "未记录")


def prd_markdown(document: dict[str, Any]) -> str:
    overview = document["overview"]
    revision = int(document.get("revision") or 0)
    lines = [
        f"# {document['title']} · 产品需求文档",
        "",
        f"> 文档状态：{document.get('status') or 'DRAFT'} · 版本：r{revision} · 来源：{_source_label(str(document.get('generation_source') or ''))}",
        f"> 项目编号：{document['run_id']}" + (f" · R1：{document['r1_id']}" if document.get("r1_id") else ""),
        "",
        "## 项目概述",
        "",
        f"**项目想法**：{overview.get('idea') or document['title']}",
        "",
        f"**约束与目标**：{overview.get('constraints') or '未填写'}",
        "",
        f"**问题定义**：{overview.get('problem') or '尚未形成'}",
        "",
        "### 关键假设",
        "",
    ]
    assumptions = overview.get("assumptions") or []
    lines.extend([f"- {item}" for item in assumptions] or ["暂无。"])
    if document.get("proposal"):
        lines.extend(["", "## 产品方案"])
        _append_proposal_value(lines, document["proposal"], 3)
    lines.extend(["", "## 功能需求", ""])
    for requirement in document.get("requirements") or []:
        lines.extend([
            f"### {requirement.get('req_id') or 'REQ'} · {requirement.get('description') or '未命名需求'}",
            "",
            f"- **优先级**：{requirement.get('priority') or '未设置'}",
            f"- **状态**：{requirement.get('status') or '未记录'}",
            "",
            "**验收条件**",
            "",
        ])
        acceptance = requirement.get("acceptance") or []
        if isinstance(acceptance, str):
            acceptance = [acceptance]
        lines.extend([f"- {item}" for item in acceptance] or ["- 待补充"])
        constraints = requirement.get("constraints") or []
        if isinstance(constraints, str):
            constraints = [constraints]
        if constraints:
            lines.extend(["", "**约束**", ""])
            lines.extend(f"- {item}" for item in constraints)
        lines.append("")
    if not document.get("requirements"):
        lines.append("讨论尚未产出需求条目。")
    lines.extend(["", "## 开放问题", ""])
    lines.extend([f"- {item}" for item in document.get("open_questions") or []] or ["暂无开放问题。"])
    lines.extend([
        "",
        "## 版本记录",
        "",
        "| 版本 | 来源 | 时间 | 说明 |",
        "|---|---|---|---|",
    ])
    for version in document.get("versions") or []:
        lines.append(
            f"| r{int(version.get('revision') or 0)} | {_source_label(str(version.get('generation_source') or ''))} "
            f"| {version.get('edited_at') or '未记录'} | {str(version.get('note') or '版本快照').replace('|', '／')} |"
        )
    lines.extend(["", "---", "本文档仅包含产品需求与方案，不包含 Agent 控制事件、流程伪代码或执行日志。", ""])
    return "\n".join(lines)


def export_prd(run: dict[str, Any], format: str) -> dict[str, str]:
    document = build_prd_document(run)
    revision = int(document.get("revision") or 0)
    if format == "json":
        return {
            "filename": f"{run['run_id']}_PRD_r{revision}.json",
            "mime": "application/json;charset=utf-8",
            "content": json.dumps(document, ensure_ascii=False, indent=2),
        }
    if format != "markdown":
        raise ValueError("PRD 仅支持 JSON 或 Markdown 导出。")
    return {
        "filename": f"{run['run_id']}_PRD_r{revision}.md",
        "mime": "text/markdown;charset=utf-8",
        "content": prd_markdown(document),
    }
