"""完整合成：真实任务 R1 的 7 条需求，按已裁决口径生成契约。
已裁决：未完成 = 待办/进行中/阻塞（用户确认）。
"""
import json, sys, uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "b02-workflow-agent"))
from backend.phase_bridge import r1_to_design_spec, _r1_content_hash  # noqa: E402
from backend.store import BlackboardStore  # noqa: E402

S = ["待办", "进行中", "阻塞", "完成"]
ROLE = ["admin", "member"]

# 消歧后的明确口径（与契约严格一致；每条均来自真实需求 + 已裁决默认值，可人工覆盖）
DISAMBIG = {
    "R1": (
        "成员可创建任务，包含标题、负责人、截止时间，默认归属当前团队；创建后出现在团队任务列表。",
        ["成员提交任务后，任务出现在团队任务列表中，负责人、截止时间与提交内容一致。"],
    ),
    "R2": (
        "任务支持待办、进行中、阻塞、完成四种状态；owner、assignee 或管理员可在四态间切换（含从完成回退）。",
        ["owner 或管理员在列表或详情切换状态后，两处同步显示新状态，并记录变更人与时间。"],
    ),
    "R3": (
        "我的任务视图按负责人展示本人待办、进行中、阻塞任务（未完成含待办、进行中、阻塞），按截止时间升序。",
        ["成员进入我的任务页，仅看到自己负责且未完成（待办/进行中/阻塞）的任务，按截止时间升序排列。"],
    ),
    "R4": (
        "支持按负责人和状态筛选团队任务列表。",
        ["选择某负责人与阻塞状态后，列表仅显示该负责人处于阻塞状态的任务。"],
    ),
    "R5": (
        "任务到达截止前 24 小时或状态变为阻塞时，系统向负责人发送一次站内提醒（可通过 notify_id 观察），同一任务同一条件只提醒一次。",
        ["任务到达截止前 24 小时或状态变为阻塞后，负责人收到一次可观察的站内提醒（notify_id），同一条件不重复提醒。"],
    ),
    "R6": (
        "团队动态流按时间倒序展示任务创建、指派与状态变更记录。",
        ["任务创建、指派或状态变更后，动态流顶部出现对应记录。"],
    ),
    "R7": (
        "角色为管理员与成员；管理员不受限，可改派/删除团队任意任务并调整成员角色；成员可切换 owner 或 assignee 等于自己的任务状态，但改派与删除仅限 owner 或管理员（assignee 不可改派/删除）。",
        ["成员无法改派/删除他人任务（返回 403），但可切换自己相关任务的状态；管理员可改派或删除任意任务并调整成员角色。"],
    ),
}


def f(name, type_, required=True, bounds=None, source="requirement", ref=""):
    return {"name": name, "type": type_, "required": required, "bounds": bounds or {}, "source": source, "bound_ref": ref}


def list_q(op):
    return [
        f("limit", "integer", required=False, bounds={"minimum": 1, "maximum": 200}, source="design", ref=f"{op}.request.limit"),
        f("offset", "integer", required=False, bounds={"minimum": 0}, source="design", ref=f"{op}.request.offset"),
    ]


def synth():
    idb = {"min_length": 1, "max_length": 64}
    errors = {
        "TASK_TITLE_REQUIRED": 400, "TASK_DUE_REQUIRED": 400, "DUE_INVALID": 400, "TEAM_REQUIRED": 400,
        "TASK_ASSIGNEE_NOT_FOUND": 404, "TASK_NOT_FOUND": 404, "STATUS_INVALID": 400,
        "PERMISSION_DENIED": 403, "PAGINATION_INVALID": 400,
        "MEMBER_NOT_FOUND": 404, "AUTH_REQUIRED": 401, "LAST_ADMIN_PROTECTED": 400, "SVC_TOKEN_INVALID": 403,
    }
    ops, fb = [], {}

    def add(op):
        ops.append(op)
        for key in ("request_fields", "response_fields"):
            for x in op.get(key) or []:
                if x.get("bound_ref"):
                    b = dict(x["bounds"])
                    b.update({"name": x["name"], "type": x["type"], "required": x["required"], "source": x["source"]})
                    fb[x["bound_ref"]] = b

    add({
        "op_id": "OP-R1-CREATE", "name": "创建任务", "method": "POST", "path": "/api/tasks",
        "authenticated": True, "req_refs": ["R1"],
        "request_fields": [
            f("title", "string", bounds={"min_length": 1, "max_length": 200}, ref="OP-R1-CREATE.request.title"),
            f("assignee_id", "string", bounds=idb, ref="OP-R1-CREATE.request.assignee_id"),
            f("due_at", "string", bounds={"format": "iso8601-datetime"}, ref="OP-R1-CREATE.request.due_at"),
        ],
        "response_fields": [
            f("task_id", "string", bounds=idb), f("team_id", "string", bounds=idb),
            f("owner_id", "string", bounds=idb), f("assignee_id", "string", bounds=idb),
            f("title", "string"), f("due_at", "string"), f("status", "string", bounds={"enum": S}),
        ],
        "required": ["title", "assignee_id", "due_at"], "status": 201, "data": "object",
        "semantics": "team_id 由当前用户所属团队推导，无团队返回 400 TEAM_REQUIRED。owner_id 记录当前用户（创建者），assignee_id 是负责人，二者可不同；assignee_id 必须是当前团队成员，不存在或不属于团队统一返回 404 TASK_ASSIGNEE_NOT_FOUND（防泄露）。标题为空 400 TASK_TITLE_REQUIRED；截止时间为空 400 TASK_DUE_REQUIRED；due_at 非合法 iso8601 返回 400 DUE_INVALID。status 初始待办，changed_by/changed_at 初始 null；成功 201，任务随即出现在团队列表（OP-R1-LIST）并写入 task_created 动态（OP-R6-FEED）。",
        "errors": ["TASK_TITLE_REQUIRED", "TASK_DUE_REQUIRED", "DUE_INVALID", "TEAM_REQUIRED", "TASK_ASSIGNEE_NOT_FOUND", "AUTH_REQUIRED"],
    })
    add({
        "op_id": "OP-R1-LIST", "name": "团队任务列表", "method": "GET", "path": "/api/tasks",
        "authenticated": True, "req_refs": ["R1"], "request_fields": list_q("OP-R1-LIST"),
        "response_fields": [
            f("task_id", "string"), f("assignee_id", "string"), f("title", "string"),
            f("due_at", "string", bounds={"format": "iso8601-datetime"}), f("status", "string", bounds={"enum": S}),
        ],
        "required": [], "status": 200, "data": "list",
        "semantics": "team_id 由当前用户所属团队推导，无团队 400 TEAM_REQUIRED。返回当前团队全部未删除任务，按 due_at 升序、相同再按 task_id 升序；无匹配返回 []；limit 默认 50 上限 200，offset 默认 0；非法/越界 400 PAGINATION_INVALID；响应不含敏感个人信息（手机号/学号等）。",
        "errors": ["AUTH_REQUIRED", "PAGINATION_INVALID", "TEAM_REQUIRED"],
    })
    add({
        "op_id": "OP-R2-TRANSITION", "name": "切换任务状态", "method": "PATCH", "path": "/api/tasks/{task_id}/status",
        "authenticated": True, "req_refs": ["R2"],
        "request_fields": [
            f("task_id", "string", bounds=idb, ref="OP-R2-TRANSITION.request.task_id"),
            f("status", "string", bounds={"enum": S}, ref="OP-R2-TRANSITION.request.status"),
        ],
        "response_fields": [f("task_id", "string"), f("status", "string", bounds={"enum": S}), f("changed_by", "string"), f("changed_at", "string")],
        "required": ["task_id", "status"], "status": 200, "data": "object",
        "semantics": "task_id 路径参数，缺失/非法格式 404 TASK_NOT_FOUND。owner、assignee 或管理员可在四态间任意切换（含完成回退）；既非 owner、assignee 也非管理员的成员切换返回 403 PERMISSION_DENIED。任务不存在、已删除与跨团队不区分、统一 404 TASK_NOT_FOUND（防泄露）；status 不在枚举内 400 STATUS_INVALID。并发切换以最后写入为准；切换到当前状态视为幂等成功并刷新 changed_by/changed_at。changed_by 为当前用户、changed_at 服务端时间；切换后列表/详情即时反映，并写入 status_changed 动态。",
        "errors": ["TASK_NOT_FOUND", "STATUS_INVALID", "PERMISSION_DENIED", "AUTH_REQUIRED"],
    })
    add({
        "op_id": "OP-R3-MY", "name": "我的任务", "method": "GET", "path": "/api/tasks/mine",
        "authenticated": True, "req_refs": ["R3"], "request_fields": list_q("OP-R3-MY"),
        "response_fields": [
            f("task_id", "string"), f("title", "string"),
            f("due_at", "string", bounds={"format": "iso8601-datetime"}), f("status", "string", bounds={"enum": S}),
        ],
        "required": [], "status": 200, "data": "list",
        "semantics": "未完成 = 待办、进行中、阻塞（三者均纳入本视图，已裁决）。team_id 由当前用户所属团队推导；返回当前团队中未删除、assignee_id 等于当前用户且 status 属于未完成的任务，按 due_at 升序、相同再按 task_id 升序；无匹配返回 []；limit 默认 50 上限 200，offset 默认 0；非法/越界 400 PAGINATION_INVALID；响应不含敏感个人信息（手机号/学号等）。",
        "errors": ["AUTH_REQUIRED", "PAGINATION_INVALID"],
    })
    add({
        "op_id": "OP-R4-FILTER", "name": "筛选任务列表", "method": "GET", "path": "/api/tasks/filter",
        "authenticated": True, "req_refs": ["R4"],
        "request_fields": [
            f("assignee_id", "string", required=False, bounds=idb, ref="OP-R4-FILTER.request.assignee_id"),
            f("status", "string", required=False, bounds={"enum": S}, ref="OP-R4-FILTER.request.status"),
            f("limit", "integer", required=False, bounds={"minimum": 1, "maximum": 200}, source="design", ref="OP-R4-FILTER.request.limit"),
            f("offset", "integer", required=False, bounds={"minimum": 0}, source="design", ref="OP-R4-FILTER.request.offset"),
        ],
        "response_fields": [
            f("task_id", "string"), f("assignee_id", "string"), f("title", "string"),
            f("due_at", "string", bounds={"format": "iso8601-datetime"}), f("status", "string", bounds={"enum": S}),
        ],
        "required": [], "status": 200, "data": "list",
        "semantics": "返回当前团队未删除任务，支持 assignee_id 与 status 组合筛选；未提供筛选返回全部。按 due_at 升序、相同再按 task_id 升序；无匹配 []；limit 默认 50 上限 200，offset 默认 0；非法/越界 400 PAGINATION_INVALID；响应不含敏感个人信息（手机号/学号等）。",
        "errors": ["AUTH_REQUIRED", "PAGINATION_INVALID"],
    })
    add({
        "op_id": "OP-R5-REMIND", "name": "发送任务提醒", "method": "POST", "path": "/api/tasks/{task_id}/remind",
        "authenticated": False, "req_refs": ["R5"],
        "request_fields": [
            f("task_id", "string", bounds=idb, ref="OP-R5-REMIND.request.task_id"),
            f("x_service_token", "string", bounds=idb, source="design", ref="OP-R5-REMIND.request.x_service_token"),
        ],
        "response_fields": [f("reminder_id", "string", required=False, bounds=idb), f("notify_id", "string", required=False, bounds=idb), f("sent_to", "string", required=False), f("already_sent", "boolean", required=False)],
        "required": ["task_id"], "status": 200, "data": "object",
        "semantics": "本接口是服务端定时任务调用的内部幂等操作，无用户会话（authenticated=false），不涉及登录态、不返回 401 AUTH_REQUIRED，成功统一返回 200。鉴权顺序：①校验请求头 X-Service-Token（即 request_fields 中的 x_service_token；该字段为 HTTP 请求头参数，非 body 字段）服务凭据（由部署配置注入），x_service_token 缺失、长度越界或格式非法均统一返回 403 SVC_TOKEN_INVALID（先于任务判定）；②鉴权通过后判定任务：不存在或已删除 → 404 TASK_NOT_FOUND（已删除任务不提醒）；③status 为完成 → 不提醒（仅对未完成 待办/进行中/阻塞 提醒），返回 200 且 already_sent=false、reminder_id=null；④条件：due_soon = 0 < (截止时间 - 当前时间) <= 24 小时（恰为 24h 提醒；remaining<=0 已过期不提醒）；blocked = status 为阻塞；若任务 assignee 已非当前团队成员则不发送（返回 200、already_sent=false、reminder_id=null）；两者都不满足 → 返回 200 且 already_sent=false、reminder_id=null；⑤去重键 dedup_key = `{task_id}:{condition}`（condition ∈ due_soon/blocked），若 Reminder 已有同 dedup_key → 返回 200 且 already_sent=true，reminder_id/notify_id 取既有记录（幂等成功，不视为错误）；⑥无则写入一条 Reminder（含 dedup_key、notify_id、sent_to=当前 assignee_id、sent_at）并向负责人发送站内通知，返回 200 且 already_sent=false。同一任务同一 condition 只提醒一次；due_soon 与 blocked 为独立条件、各提醒一次；任务离开并再次进入阻塞不重复提醒（dedup_key 相同）；已发送提醒不因改派追发，后续新条件提醒发给当时最新的 assignee_id。接收方通过 OP-R5-NOTIFY-LIST 读取。本接口的 403 SVC_TOKEN_INVALID 与 404 TASK_NOT_FOUND 均通过 response_envelope 的 error.code 返回。",
        "errors": ["SVC_TOKEN_INVALID", "TASK_NOT_FOUND"],
    })
    add({
        "op_id": "OP-R5-NOTIFY-LIST", "name": "我的通知列表", "method": "GET", "path": "/api/notifications",
        "authenticated": True, "req_refs": ["R5"], "request_fields": list_q("OP-R5-NOTIFY-LIST"),
        "response_fields": [
            f("notify_id", "string", bounds=idb), f("task_id", "string", bounds=idb),
            f("content", "string"), f("read", "boolean"), f("created_at", "string", bounds={"format": "iso8601-datetime"}),
        ],
        "required": [], "status": 200, "data": "list",
        "semantics": "返回当前用户的站内通知（含 due_soon 与 blocked 提醒），按 created_at 倒序、相同再按 notify_id 倒序；notify_id 即提醒的可观察标识；无通知返回 []；limit 默认 50 上限 200，offset 默认 0；非法/越界 400 PAGINATION_INVALID。",
        "errors": ["AUTH_REQUIRED", "PAGINATION_INVALID"],
    })
    add({
        "op_id": "OP-R6-FEED", "name": "团队动态流", "method": "GET", "path": "/api/activities",
        "authenticated": True, "req_refs": ["R6"], "request_fields": list_q("OP-R6-FEED"),
        "response_fields": [
            f("activity_id", "string", bounds=idb), f("team_id", "string"),
            f("action", "string", bounds={"enum": ["task_created", "task_assigned", "status_changed"]}),
            f("actor_id", "string"), f("target_task_id", "string"), f("task_title", "string"),
            f("created_at", "string", bounds={"format": "iso8601-datetime"}),
        ],
        "required": [], "status": 200, "data": "list",
        "semantics": "team_id 由当前用户所属团队推导；返回当前团队动态，按 created_at 倒序、相同再按 activity_id 倒序；task_created 由 OP-R1-CREATE 写入、task_assigned 由 OP-R6-ASSIGN 写入、status_changed 由 OP-R2-TRANSITION 写入；task_title 为写入时快照；任务删除后其历史动态保留，target_task_id 指向已删除任务时保留原 id（悬空但可追溯）。无匹配 []; limit 默认 50 上限 200，offset 默认 0；非法/越界 400 PAGINATION_INVALID；响应不含敏感个人信息（手机号/学号等）。",
        "errors": ["AUTH_REQUIRED", "PAGINATION_INVALID"],
    })
    add({
        "op_id": "OP-R6-ASSIGN", "name": "指派任务", "method": "PATCH", "path": "/api/tasks/{task_id}/assignee",
        "authenticated": True, "req_refs": ["R1", "R6"],
        "request_fields": [
            f("task_id", "string", bounds=idb, ref="OP-R6-ASSIGN.request.task_id"),
            f("assignee_id", "string", bounds=idb, ref="OP-R6-ASSIGN.request.assignee_id"),
        ],
        "response_fields": [f("task_id", "string"), f("assignee_id", "string")],
        "required": ["task_id", "assignee_id"], "status": 200, "data": "object",
        "semantics": "task_id 不存在或跨团队统一 404 TASK_NOT_FOUND。仅管理员或 owner 可改派（assignee 不可改派）；新 assignee_id 必须是当前团队成员，不存在或不属于团队统一 404 TASK_ASSIGNEE_NOT_FOUND；越权 403 PERMISSION_DENIED。成功后写入 task_assigned 动态；改派后提醒接收方（sent_to）取当前 assignee_id，即后续提醒发给新负责人。",
        "errors": ["TASK_NOT_FOUND", "TASK_ASSIGNEE_NOT_FOUND", "PERMISSION_DENIED", "AUTH_REQUIRED"],
    })
    add({
        "op_id": "OP-R7-TASK-DELETE", "name": "删除任务", "method": "DELETE", "path": "/api/tasks/{task_id}",
        "authenticated": True, "req_refs": ["R7"],
        "request_fields": [f("task_id", "string", bounds=idb, ref="OP-R7-TASK-DELETE.request.task_id")],
        "response_fields": [f("task_id", "string")], "required": ["task_id"], "status": 200, "data": "object",
        "semantics": "管理员可删除团队任意任务；成员仅可删除 owner_id 等于自己的任务（assignee 不可删除）；否则 403 PERMISSION_DENIED；任务不存在或已删除统一 404 TASK_NOT_FOUND。",
        "errors": ["TASK_NOT_FOUND", "PERMISSION_DENIED", "AUTH_REQUIRED"],
    })
    add({
        "op_id": "OP-R7-MEMBER-UPDATE", "name": "更新成员角色", "method": "PATCH", "path": "/api/teams/{team_id}/members/{member_id}",
        "authenticated": True, "req_refs": ["R7"],
        "request_fields": [
            f("team_id", "string", bounds=idb, ref="OP-R7-MEMBER-UPDATE.request.team_id"),
            f("member_id", "string", bounds=idb, ref="OP-R7-MEMBER-UPDATE.request.member_id"),
            f("role", "string", bounds={"enum": ROLE}, ref="OP-R7-MEMBER-UPDATE.request.role"),
        ],
        "response_fields": [f("member_id", "string"), f("role", "string", bounds={"enum": ROLE})],
        "required": ["member_id", "role"], "status": 200, "data": "object",
        "semantics": "仅管理员可修改本团队成员角色；member_id 或 team_id 不属于当前用户团队统一返回 403 PERMISSION_DENIED；成员调用 403 PERMISSION_DENIED；member_id 不存在返回 404 MEMBER_NOT_FOUND；不得把最后一名 admin 降级（400 LAST_ADMIN_PROTECTED）。管理员被降级为 member 后按 member 权限执行（仅 owner/assignee 可操作），其既往 owner 任务归属不变。",
        "errors": ["MEMBER_NOT_FOUND", "PERMISSION_DENIED", "LAST_ADMIN_PROTECTED", "AUTH_REQUIRED"],
    })

    data_model = [
        {"entity": "Task", "req_refs": ["R1", "R2", "R3", "R4", "R5"], "fields": [
            f("task_id", "string", bounds=idb), f("team_id", "string", bounds=idb),
            f("owner_id", "string", bounds=idb), f("assignee_id", "string", bounds=idb),
            f("title", "string", bounds={"min_length": 1, "max_length": 200}),
            f("due_at", "string", bounds={"format": "iso8601-datetime"}),
            f("status", "string", bounds={"enum": S}),
            f("changed_by", "string", required=False, bounds=idb),
            f("changed_at", "string", required=False, bounds={"format": "iso8601-datetime"}),
        ]},
        {"entity": "Reminder", "req_refs": ["R5"], "fields": [
            f("reminder_id", "string", bounds=idb), f("task_id", "string", bounds=idb),
            f("trigger_condition", "string", bounds={"enum": ["due_soon", "blocked"]}),
            f("dedup_key", "string", bounds={"min_length": 1, "max_length": 256}), f("notify_id", "string", bounds=idb),
            f("sent_to", "string", bounds=idb), f("sent_at", "string", bounds={"format": "iso8601-datetime"}),
        ]},
        {"entity": "Activity", "req_refs": ["R6"], "fields": [
            f("activity_id", "string", bounds=idb), f("team_id", "string", bounds=idb),
            f("action", "string", bounds={"enum": ["task_created", "task_assigned", "status_changed"]}),
            f("actor_id", "string", bounds=idb), f("target_task_id", "string", bounds=idb),
            f("task_title", "string"), f("created_at", "string", bounds={"format": "iso8601-datetime"}),
        ]},
        {"entity": "Member", "req_refs": ["R7"], "fields": [
            f("member_id", "string", bounds=idb), f("team_id", "string", bounds=idb),
            f("user_id", "string", bounds=idb), f("role", "string", bounds={"enum": ROLE}),
        ]},
    ]
    nonfunctional = [
        {"id": "NF-PERM-01", "category": "authorization", "requirement": "权限模型",
         "target": "状态切换=owner/assignee/管理员；改派/删除=管理员或 owner；成员管理=管理员；提醒接口=服务凭据调用（X-Service-Token 无效返回 403 SVC_TOKEN_INVALID）；越权 403 PERMISSION_DENIED，未登录 401",
         "measurement_status": "planned_not_run", "planned_report": "待产出权限矩阵测试报告（角色×操作×正常/越权/未登录用例矩阵）。"},
        {"id": "NF-PERF-01", "category": "performance", "requirement": "任务列表与动态流接口性能",
         "target": "P95 响应 < 500ms（1000 任务 / 200 动态）", "measurement_status": "planned_not_run",
         "planned_report": "待产出独立性能测试报告（负载、测量时间、结果哈希）；本设计不含实测数值。"},
        {"id": "NF-SEC-01", "category": "security", "requirement": "团队数据隔离",
         "target": "任务不存在或跨团队统一 404（防泄露）；assignee 必须属于当前团队", "measurement_status": "planned_not_run",
         "planned_report": "待产出鉴权与跨团队隔离测试报告（含用例矩阵与报告哈希）。"},
    ]
    return {"operations": ops, "errors": errors, "field_bounds": fb,
            "response_envelope": {"data": {"type": "object"}, "error": {"code": "string", "message": "string", "details": "object"}, "meta": {"type": "object"}},
            "data_model": data_model, "nonfunctional": nonfunctional}


def main():
    src = json.loads((ROOT / "b02-workflow-agent" / "data" / "RUN-5AC5BBFBB1.json").read_text(encoding="utf-8"))
    r1 = dict(src["blackboard"]["r1"])
    r1["requirements"] = [
        {**r, "description": DISAMBIG[r["req_id"]][0], "acceptance": DISAMBIG[r["req_id"]][1]}
        if r["req_id"] in DISAMBIG else r
        for r in r1["requirements"]
    ]
    r1["generation_note"] = "需求文本按确定性消歧裁决改写；原始讨论见 RUN-5AC5BBFBB1"
    r1["confirmation_note"] = "confirmed_by 来自 RUN-5AC5BBFBB1 的原始 R1；改写后的文本未重新经四角色确认"
    r1["derived_from_run"] = "RUN-5AC5BBFBB1"
    r1.pop("sha256", None)
    r1.pop("r1_id", None)
    r1_sha256 = _r1_content_hash(r1)
    r1.update({"sha256": r1_sha256, "r1_id": f"R1-{r1_sha256[:12]}", "revision": 1, "parent_r1_id": None})
    contract = synth()
    rid = "RUN-FULLSYNTH-" + uuid.uuid4().hex[:8].upper()
    now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    run = {
        "run_id": rid, "idea": src["idea"], "constraints": src["constraints"],
        "scenario": "normal", "mode": "minimal", "max_rounds": 1, "round": 1,
        "stage": "COMPLETED", "status": "COMPLETED", "created_at": now, "updated_at": now, "events": [],
        "blackboard": {
            "idea": src["idea"], "constraints": src["constraints"], "problem": "",
            "assumptions": [], "claims": [], "clusters": [], "objections": [],
            "stances": [], "decisions": [], "requirements_draft": {},
            "r1": r1,
            "design_refinement": {"contract": contract, "summary": "确定性合成完整 7 条（未完成含阻塞）", "generation_source": "deterministic-synth", "r1_sha256": _r1_content_hash(r1)},
        },
    }
    spec = r1_to_design_spec(run, None)
    dr = spec["design_review"]
    print("预检 structural:", dr["structural_status"], "| failed:", dr.get("failed_checks"), flush=True)
    print("ops:", len(contract["operations"]), "errors:", len(contract["errors"]), "entities:", len(contract["data_model"]), flush=True)
    if dr["structural_status"] != "PASSED":
        print(json.dumps(dr, ensure_ascii=False, indent=2)[:1500], flush=True)
        sys.exit(2)
    BlackboardStore(ROOT / "b02-workflow-agent" / "data").save(run)
    print("SEEDED", rid, flush=True)


if __name__ == "__main__":
    main()
