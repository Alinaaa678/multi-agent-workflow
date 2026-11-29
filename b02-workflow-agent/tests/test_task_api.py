"""B02 任务编排 HTTP 接口测试（D15/D16）。

使用真实 HTTP 服务器（临时目录 + 随机端口 + 临时任务库），验证：
路由、状态码、事件绑定字段、DAG 结构与回放一致性。
"""

from __future__ import annotations

import copy
import json
import socket
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "b01-spec-planner" / "src"))

from backend.app import ApplicationService, RequestHandler  # noqa: E402
from backend.task_api import TaskApi  # noqa: E402
from b01.dynamic_planner import augment_graph_semantics  # noqa: E402
from b01.plan_validator import validate_plan  # noqa: E402
from workflow_runtime.canonical import canonical_hash, plan_input_hash  # noqa: E402

PLAN_FIXTURE = REPO / "b01-spec-planner" / "docs" / "fixtures" / "campus-lost-found.plan.json"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class TaskApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(dir=ROOT)
        base = Path(cls.temporary.name)
        cls.plan = json.loads(PLAN_FIXTURE.read_text(encoding="utf-8"))
        RequestHandler.service = ApplicationService(base / "root", base / "task.db")
        cls.port = free_port()
        cls.server = ThreadingHTTPServer(("127.0.0.1", cls.port), RequestHandler)
        cls.server.daemon_threads = True
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.temporary.cleanup()

    def call(self, method: str, path: str, payload: dict | None = None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read().decode("utf-8") or "{}")

    # ---------- 计划 ----------

    def test_load_plan_and_list(self):
        status, body = self.call("POST", "/api/task-plans/load", {"plan": self.plan})
        self.assertEqual(status, 201)
        plan = body["plan"]
        self.assertEqual(plan["plan_version"], self.plan["plan_version"])
        self.assertEqual(plan["task_count"], len(self.plan["tasks"]))
        self.assertIn("input_snapshot", plan)
        listed = self.call("GET", "/api/task-plans")[1]["plans"]
        self.assertTrue(any(item["plan_id"] == plan["plan_id"] for item in listed))
        self.assertEqual(self.call("GET", f"/api/task-plans/{plan['plan_id']}")[0], 200)

    def test_load_plan_by_path(self):
        relative = PLAN_FIXTURE.relative_to(REPO).as_posix()
        status, body = self.call("POST", "/api/task-plans/load", {"plan_path": relative})
        self.assertEqual(status, 201)
        self.assertEqual(body["plan"]["plan_version"], self.plan["plan_version"])

    def test_load_plan_rejects_empty_payload(self):
        self.assertEqual(self.call("POST", "/api/task-plans/load", {})[0], 400)

    def test_load_plan_rejects_unknown_path(self):
        status, _ = self.call("POST", "/api/task-plans/load", {"plan_path": "docs/nope.json"})
        self.assertEqual(status, 400)

    def test_load_plan_rejects_cyclic_plan(self):
        broken = json.loads(json.dumps(self.plan))
        broken["plan_version"] = "PLAN-campus-lost-found-v9.9"
        ids = [task["task_id"] for task in broken["tasks"]]
        broken["tasks"][0]["depends_on"] = [ids[-1]]
        status, body = self.call("POST", "/api/task-plans/load", {"plan": broken})
        self.assertEqual(status, 400)
        self.assertIn("环", body["error"])

    def test_design_spec_creates_plan_and_run(self):
        relative = (REPO / "b01-spec-planner" / "docs" / "fixtures" / "lab-equipment-loan.spec.md").relative_to(REPO).as_posix()
        status, body = self.call(
            "POST",
            "/api/task-runs/from-spec",
            {"spec_path": relative, "run_id": "TASK-RUN-SPEC-INPUT"},
        )
        self.assertEqual(status, 201)
        self.assertGreater(body["plan"]["task_count"], 0)
        self.assertEqual("TASK-RUN-SPEC-INPUT", body["run"]["run_id"])
        self.assertEqual(body["plan"]["plan_id"], body["run"]["plan_id"])
        status, second = self.call(
            "POST",
            "/api/task-runs/from-spec",
            {"spec_path": relative, "run_id": "TASK-RUN-SPEC-INPUT-2"},
        )
        self.assertEqual(status, 201)
        self.assertEqual(body["plan"]["plan_id"], second["plan"]["plan_id"])

    def test_from_spec_enhanced_reports_decomposition_meta(self):
        relative = (REPO / "b01-spec-planner" / "docs" / "fixtures" / "campus-lost-found.spec.json").relative_to(REPO).as_posix()
        status, body = self.call("POST", "/api/task-runs/from-spec", {
            "spec_path": relative,
            "decomposition_mode": "enhanced",
            "run_id": "TASK-RUN-ENHANCED",
        })
        self.assertEqual(status, 201, body)
        self.assertEqual(body["decomposition_meta"]["mode"], "enhanced")
        self.assertIn("split_api_impl", body["decomposition_meta"]["applied_rules"])
        self.assertEqual(body["run"]["plan_id"], body["plan"]["plan_id"])

    def test_phase_one_r1_can_create_phase_two_run(self):
        discussion = RequestHandler.service.controller.create_run("制作一个通用协作系统")
        discussion = RequestHandler.service.controller.run_until_control_point(discussion["run_id"])
        RequestHandler.service.controller.confirm_requirements(discussion["run_id"], [
            "成员 A", "成员 B", "成员 C", "成员 D", "成员 E", "成员 F",
        ])
        status, body = self.call("GET", f"/api/runs/{discussion['run_id']}/design-spec")
        self.assertEqual(status, 200)
        self.assertEqual(discussion["run_id"], body["design_spec"]["phase1_source"]["run_id"])

        status, phase_two = self.call(
            "POST",
            "/api/task-runs/from-discussion",
            {"discussion_run_id": discussion["run_id"], "run_id": "TASK-RUN-FROM-R1"},
        )
        self.assertEqual(status, 201)
        self.assertEqual("TASK-RUN-FROM-R1", phase_two["run"]["run_id"])
        self.assertEqual(discussion["run_id"], phase_two["source"]["phase1_source"]["run_id"])
        self.assertRegex(phase_two["plan"]["plan_version"], r"^PLAN-[A-Za-z0-9._-]+-v[0-9]+\.[0-9]+$")

    def test_get_unknown_plan_is_404(self):
        self.assertEqual(self.call("GET", "/api/task-plans/PLAN-missing-v1.0")[0], 404)

    # ---------- C-1b / C-2 计划编辑 ----------

    def _load_editable_plan(self, suffix: str):
        plan = copy.deepcopy(self.plan)
        plan["plan_id"] = f"PLAN-CAS-{suffix}"
        status, body = self.call("POST", "/api/task-plans/load", {"plan": plan})
        self.assertEqual(status, 201)
        return plan, body["plan"]["plan_id"]

    def test_patch_creates_new_plan_version(self):
        plan, plan_id = self._load_editable_plan("version")
        tasks = copy.deepcopy(plan["tasks"])
        status, body = self.call("PATCH", f"/api/task-plans/{plan_id}", {
            "expected_revision": 1, "tasks": tasks, "reason": "用户调整依赖",
        })
        self.assertEqual(status, 200, body)
        self.assertEqual(body["revision"], 2)
        self.assertNotEqual(body["previous_plan_id"], body["plan"]["plan_id"])
        self.assertNotEqual(body["plan"]["plan_version"], plan["plan_version"])
        listed = self.call("GET", "/api/task-plans")[1]["plans"]
        versions = [item["plan_version"] for item in listed if item["plan_id"] in (plan_id, body["plan"]["plan_id"])]
        self.assertEqual(len(versions), 2)
        old = self.call("GET", f"/api/task-plans/{plan_id}")[1]["plan"]["document"]
        self.assertEqual(old["revision"], 1)

    def test_patch_invalid_dependency_rejected(self):
        plan, plan_id = self._load_editable_plan("bad-dep")
        tasks = copy.deepcopy(plan["tasks"])
        tasks[0]["depends_on"] = ["T99"]
        status, body = self.call("PATCH", f"/api/task-plans/{plan_id}", {
            "expected_revision": 1, "tasks": tasks,
        })
        self.assertEqual(status, 422, body)
        self.assertEqual(body["error"]["code"], "VALIDATION_FAILED")

    def test_patch_cycle_rejected(self):
        plan, plan_id = self._load_editable_plan("cycle")
        tasks = copy.deepcopy(plan["tasks"])
        tasks[0]["depends_on"] = [tasks[-1]["task_id"]]
        status, body = self.call("PATCH", f"/api/task-plans/{plan_id}", {
            "expected_revision": 1, "tasks": tasks,
        })
        self.assertEqual(status, 422, body)
        self.assertIn("环", json.dumps(body, ensure_ascii=False))

    def test_running_run_unaffected_by_patch(self):
        plan, plan_id = self._load_editable_plan("old-run")
        run = self.call("POST", "/api/task-runs", {"plan_id": plan_id, "run_id": "TASK-RUN-PATCH-OLD"})[1]["run"]
        tasks = copy.deepcopy(plan["tasks"])
        tasks[0]["goal"] = tasks[0]["goal"] + "（已编辑）"
        status, _ = self.call("PATCH", f"/api/task-plans/{plan_id}", {
            "expected_revision": 1, "tasks": tasks,
        })
        self.assertEqual(status, 200)
        after = self.call("GET", f"/api/task-runs/{run['run_id']}")[1]["run"]
        self.assertEqual(after["plan_version"], run["plan_version"])
        self.assertEqual(after["tasks"][0]["goal"], tasks[0]["goal"].replace("（已编辑）", ""))

    def test_concurrent_edit_second_writer_gets_409(self):
        plan, plan_id = self._load_editable_plan("cas")
        body = {"expected_revision": 1, "tasks": copy.deepcopy(plan["tasks"])}
        self.assertEqual(self.call("PATCH", f"/api/task-plans/{plan_id}", body)[0], 200)
        status, conflict = self.call("PATCH", f"/api/task-plans/{plan_id}", body)
        self.assertEqual(status, 409, conflict)
        self.assertEqual(conflict["error"]["code"], "REVISION_CONFLICT")
        self.assertEqual(conflict["error"]["current_revision"], 2)

    def test_input_hash_rejects_tampered_plan(self):
        plan, plan_id = self._load_editable_plan("tamper")
        document = copy.deepcopy(self.call("GET", f"/api/task-plans/{plan_id}")[1]["plan"]["document"])
        document["tasks"][0]["goal"] += "（绕过 API 篡改）"
        store = RequestHandler.service.task_api.store
        with sqlite3.connect(store.db_path) as conn:
            conn.execute(
                "UPDATE task_plans SET document_json=? WHERE plan_id=?",
                (json.dumps(document, ensure_ascii=False, sort_keys=True), plan_id),
            )
        status, body = self.call("POST", "/api/task-runs", {"plan_id": plan_id, "run_id": "TASK-RUN-TAMPER"})
        self.assertEqual(status, 409, body)
        self.assertIn("篡改", str(body["error"]))

    def test_same_content_same_hash(self):
        plan = copy.deepcopy(self.plan)
        self.assertEqual(plan_input_hash(plan), plan_input_hash(copy.deepcopy(plan)))
        self.assertEqual(canonical_hash({"a": 1, "b": 2}), canonical_hash({"b": 2, "a": 1}))

    # ---------- C-4 图语义 ----------

    def _direct_api(self, suffix: str, scenario: dict | None = None) -> TaskApi:
        temporary = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(temporary.cleanup)
        return TaskApi(Path(temporary.name) / f"{suffix}.db", scenario=scenario)

    def test_decision_routes_fail_to_fix_task(self):
        plan = augment_graph_semantics(copy.deepcopy(self.plan))
        decision = next(task for task in plan["tasks"] if task["node_type"] == "decision")
        upstream = decision["depends_on"][0]
        fix_id = decision["route"]["fail"][0]
        api = self._direct_api("graph-fail", {"fail_tasks": {upstream: "注入验收失败"}})
        loaded = api.load_plan({"plan": plan})["plan"]
        run = api.create_run({"plan_id": loaded["plan_id"]})["run"]
        api.run(run["run_id"], {"max_steps": len(plan["tasks"]) * 4 + 50})
        snapshot = api.get_run(run["run_id"])["run"]
        states = {task["task_id"]: task["state"] for task in snapshot["tasks"]}
        self.assertEqual(states[decision["task_id"]], "SUCCEEDED", states)
        self.assertEqual(states[fix_id], "SUCCEEDED", states)
        events = api.events(run["run_id"], {"limit": "100000"})["events"]
        self.assertFalse(any(event["type"] == "TASK_DISPATCHED" and event["task_id"] == decision["task_id"]
                             for event in events))

    def test_checkpoint_writes_checkpoint_without_dispatch(self):
        plan = augment_graph_semantics(copy.deepcopy(self.plan))
        checkpoint = next(task for task in plan["tasks"] if task["node_type"] == "checkpoint")
        api = self._direct_api("graph-checkpoint")
        loaded = api.load_plan({"plan": plan})["plan"]
        run = api.create_run({"plan_id": loaded["plan_id"]})["run"]
        api.run(run["run_id"], {"max_steps": len(plan["tasks"]) * 4 + 50})
        stored = api.store.load_run_checkpoint(run["run_id"])
        self.assertIsNotNone(stored)
        checkpoint_ids = {task["task_id"] for task in plan["tasks"] if task["node_type"] == "checkpoint"}
        self.assertIn(stored["checkpoint"], checkpoint_ids)
        states = {task["task_id"]: task["state"] for task in api.get_run(run["run_id"])["run"]["tasks"]}
        self.assertEqual(states[checkpoint["task_id"]], "SUCCEEDED")
        events = api.events(run["run_id"], {"limit": "100000"})["events"]
        self.assertFalse(any(event["type"] in ("TASK_DISPATCHED", "TASK_STARTED")
                             and event["task_id"] == checkpoint["task_id"] for event in events))

    def test_join_waits_for_all_branches(self):
        plan = augment_graph_semantics(copy.deepcopy(self.plan))
        join = next(task for task in plan["tasks"] if task["node_type"] == "join")
        api = self._direct_api("graph-join")
        loaded = api.load_plan({"plan": plan})["plan"]
        run = api.create_run({"plan_id": loaded["plan_id"]})["run"]
        api.run(run["run_id"], {"max_steps": len(plan["tasks"]) * 4 + 50})
        states = {task["task_id"]: task["state"] for task in api.get_run(run["run_id"])["run"]["tasks"]}
        self.assertEqual(states[join["task_id"]], "SUCCEEDED")
        events = api.events(run["run_id"], {"limit": "100000"})["events"]
        self.assertFalse(any(event["type"] == "TASK_DISPATCHED" and event["task_id"] == join["task_id"]
                             for event in events))

    def test_legacy_plan_without_node_type_still_valid(self):
        self.assertTrue(validate_plan(copy.deepcopy(self.plan)).ok)

    # ---------- C-5 增量重算 ----------

    def _from_spec_plan(self, suffix: str):
        api = self._direct_api(f"rd-{suffix}")
        spec_path = REPO / "b01-spec-planner" / "docs" / "fixtures" / "campus-lost-found.spec.json"
        created = api.create_run_from_spec({
            "spec_path": str(spec_path.relative_to(REPO)).replace("\\", "/"),
            "run_id": f"TASK-RUN-RD-{suffix}",
        })
        return api, created["plan"]["plan_id"], json.loads(spec_path.read_text(encoding="utf-8"))

    def test_rederive_with_unchanged_spec_keeps_all_task_ids(self):
        api, plan_id, spec = self._from_spec_plan("same")
        body = api.rederive(plan_id, {"spec": spec})
        self.assertEqual(body["rederive"]["added"], [])
        self.assertEqual(body["rederive"]["changed"], [])
        self.assertEqual(body["rederive"]["removed"], [])
        self.assertTrue(body["rederive"]["kept_task_ids"])
        self.assertEqual(body["rederive"]["new_task_ids"], [])
        old = api.get_plan(plan_id)["plan"]["document"]
        self.assertEqual({task["task_id"] for task in old["tasks"]},
                         set(body["rederive"]["kept_task_ids"]))

    def test_rederive_marks_deleted_requirement_tasks_removed(self):
        api, plan_id, spec = self._from_spec_plan("delete")
        dropped = spec["requirements"].pop()["req_id"]
        for entry in spec.get("design_entries", []):
            entry["req_refs"] = [req for req in entry.get("req_refs", []) if req != dropped]
        spec["design_entries"] = [entry for entry in spec["design_entries"] if entry["req_refs"]]
        body = api.rederive(plan_id, {"spec": spec})
        self.assertIn(dropped, body["rederive"]["removed"])
        new_doc = api.get_plan(body["plan"]["plan_id"])["plan"]["document"]
        removed_tasks = [task for task in new_doc["tasks"] if task.get("removed")]
        self.assertTrue(removed_tasks)
        self.assertTrue(any(dropped in task.get("req_refs", []) for task in removed_tasks))
        self.assertNotIn(dropped, new_doc["required_requirements"])

    def test_rederive_reroutes_changed_requirement_edges(self):
        api, plan_id, spec = self._from_spec_plan("changed")
        target = spec["requirements"][0]
        target["acceptance"] = list(target["acceptance"]) + ["新增验收条件"]
        body = api.rederive(plan_id, {"spec": spec})
        self.assertIn(target["req_id"], body["rederive"]["changed"])
        self.assertTrue(body["rederive"]["new_task_ids"])
        new_doc = api.get_plan(body["plan"]["plan_id"])["plan"]["document"]
        removed_ids = {task["task_id"] for task in new_doc["tasks"] if task.get("removed")}
        live_ids = {task["task_id"] for task in new_doc["tasks"] if not task.get("removed")}
        for task in new_doc["tasks"]:
            if not task.get("removed"):
                self.assertFalse(removed_ids.intersection(task.get("depends_on") or []), task["task_id"])
        self.assertEqual(set(new_doc["topological_order"]),
                         {task["task_id"] for task in new_doc["tasks"]})
        self.assertNotEqual(new_doc["input_hash"], api.get_plan(plan_id)["plan"]["document"]["input_hash"])
    def test_repeated_phase_bridge_advances_to_a_free_plan_version(self):
        """同一项目多次桥接时，plan_version 必须推进到未被占用的版本。

        回归：早期实现只调用一次 next_plan_version，第二次桥接会撞上已被占用的
        v1.1，register_plan 抛 VersionConflict → HTTP 409，课堂演示的第二次运行必然失败。
        """
        versions: list[str] = []
        for index in range(3):
            idea = f"第 {index + 1} 次桥接演示"
            discussion = RequestHandler.service.controller.create_run(idea)
            RequestHandler.service.controller.run_until_control_point(discussion["run_id"])
            RequestHandler.service.controller.confirm_requirements(discussion["run_id"], [
                "成员 A", "成员 B", "成员 C", "成员 D", "成员 E", "成员 F",
            ])
            status, body = self.call(
                "POST",
                "/api/task-runs/from-discussion",
                {
                    "discussion_run_id": discussion["run_id"],
                    "run_id": f"TASK-RUN-REPEAT-{index + 1}",
                },
            )
            self.assertEqual(status, 201, body)
            versions.append(body["plan"]["plan_version"])

        self.assertEqual(len(set(versions)), 3, f"plan_version 重复: {versions}")
    # ---------- 运行 ----------

    def _start_run(self, run_id: str):
        plan_id = self.call("POST", "/api/task-plans/load", {"plan": self.plan})[1]["plan"]["plan_id"]
        status, body = self.call("POST", "/api/task-runs", {"plan_id": plan_id, "run_id": run_id})
        self.assertEqual(status, 201)
        return plan_id, body["run"]

    def test_run_lifecycle_and_replay(self):
        _, run = self._start_run("TASK-RUN-T01")
        roots = sum(1 for task in self.plan["tasks"] if not task["depends_on"])
        self.assertEqual(run["status"], "RUNNING")
        self.assertEqual(run["total"], len(self.plan["tasks"]))
        # 无依赖的任务直接 READY，其余等待依赖。
        self.assertEqual(run["counts"]["READY"], roots)
        self.assertEqual(run["counts"]["WAITING_DEPENDENCY"], len(self.plan["tasks"]) - roots)

        status, stepped = self.call("POST", f"/api/task-runs/{run['run_id']}/step")
        self.assertEqual(status, 200)
        self.assertEqual(len(stepped["dispatched"]), 1)
        self.assertTrue(stepped["transitions"])

        status, body = self.call("POST", f"/api/task-runs/{run['run_id']}/run", {"max_steps": 200})
        self.assertEqual(status, 200)
        self.assertEqual(body["run"]["status"], "SUCCEEDED")
        self.assertEqual(body["run"]["completed"], body["run"]["total"])

        replayed = self.call("POST", f"/api/task-runs/{run['run_id']}/replay")[1]["replay"]
        self.assertTrue(replayed["consistent"])
        self.assertEqual(replayed["mismatches"], [])

        restored = self.call("GET", f"/api/task-runs/{run['run_id']}/restore")[1]["restore"]
        self.assertEqual(len(restored["completed_tasks"]), body["run"]["total"])
        self.assertEqual(restored["resumable_tasks"], [])

    def test_events_are_bound_to_attempt_and_versions(self):
        _, run = self._start_run("TASK-RUN-T02")
        self.call("POST", f"/api/task-runs/{run['run_id']}/run", {"max_steps": 200})
        events = self.call("GET", f"/api/task-runs/{run['run_id']}/events?limit=5000")[1]["events"]
        self.assertTrue(events)
        sequences = [event["sequence"] for event in events]
        self.assertEqual(sequences, sorted(sequences))
        self.assertEqual(len(sequences), len(set(sequences)))
        bound = {
            "TASK_DISPATCHED", "TASK_STARTED", "TASK_OUTPUT_SUBMITTED", "TASK_REVIEW_REQUESTED",
            "TASK_ACCEPTED", "TASK_REJECTED", "TASK_RETRY_SCHEDULED", "TASK_BLOCKED",
            "TASK_COMPLETED", "TASK_FAILED",
        }
        for event in events:
            self.assertEqual(event["run_id"], run["run_id"])
            self.assertEqual(event["plan_version"], run["plan_version"])
            self.assertEqual(event["input_snapshot"], run["input_snapshot"])
            if event["type"] in bound:
                self.assertIsNotNone(event["task_id"], event)
                self.assertIsNotNone(event["attempt_id"], event)
            if event["type"] in ("TASK_OUTPUT_SUBMITTED", "TASK_ACCEPTED"):
                self.assertTrue(event["candidate_commit"], event)

    def test_event_cursor_pagination(self):
        _, run = self._start_run("TASK-RUN-T03")
        self.call("POST", f"/api/task-runs/{run['run_id']}/run", {"max_steps": 200})
        first = self.call("GET", f"/api/task-runs/{run['run_id']}/events?limit=3")[1]["events"]
        self.assertEqual(len(first), 3)
        cursor = first[-1]["sequence"]
        rest = self.call("GET", f"/api/task-runs/{run['run_id']}/events?after={cursor}")[1]["events"]
        self.assertTrue(all(event["sequence"] > cursor for event in rest))

    def test_dag_shape(self):
        _, run = self._start_run("TASK-RUN-T04")
        status, body = self.call("GET", f"/api/task-runs/{run['run_id']}/dag")
        self.assertEqual(status, 200)
        dag = body["dag"]
        self.assertEqual(len(dag["nodes"]), run["total"])
        self.assertEqual(
            len(dag["edges"]),
            sum(len(task["depends_on"]) for task in self.plan["tasks"]),
        )
        node = dag["nodes"][0]
        for field in ("id", "label", "block_id", "state", "attempt_id", "retry_count", "acceptance", "required_test_ids"):
            self.assertIn(field, node)
        for edge in dag["edges"]:
            self.assertIn(edge["from"], {item["id"] for item in dag["nodes"]})
            self.assertIn("revalidation", edge)

    def test_duplicate_run_is_conflict(self):
        plan_id, run = self._start_run("TASK-RUN-T05")
        status, _ = self.call("POST", "/api/task-runs", {"plan_id": plan_id, "run_id": run["run_id"]})
        self.assertEqual(status, 409)

    def test_run_without_plan_id_is_bad_request(self):
        self.assertEqual(self.call("POST", "/api/task-runs", {})[0], 400)

    def test_unknown_run_is_404(self):
        self.assertEqual(self.call("GET", "/api/task-runs/TASK-RUN-NOPE")[0], 404)

    def test_invalid_max_steps_is_bad_request(self):
        _, run = self._start_run("TASK-RUN-T06")
        self.assertEqual(self.call("POST", f"/api/task-runs/{run['run_id']}/run", {"max_steps": 0})[0], 400)

    def test_invalid_event_limit_is_bad_request(self):
        _, run = self._start_run("TASK-RUN-T07")
        status, _ = self.call("GET", f"/api/task-runs/{run['run_id']}/events?limit=999999")
        self.assertEqual(status, 400)

    def test_health_reports_both_controllers(self):
        status, body = self.call("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertIn("discussion_controller", body["controllers"])
        self.assertIn("task_orchestrator", body["controllers"])
        self.assertEqual(body["task_api"]["execution_mode"], "mock")

    # ---------- 跨源（B05 在不同端口） ----------

    def _raw(self, method: str, path: str, origin: str | None):
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            method=method,
            headers={"Origin": origin} if origin else {},
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.headers

    def test_cors_allows_local_origins(self):
        _, run = self._start_run("TASK-RUN-CORS")
        for origin in ("http://127.0.0.1:4321", "http://localhost:5173"):
            status, headers = self._raw("GET", f"/api/task-runs/{run['run_id']}", origin)
            self.assertEqual(status, 200)
            self.assertEqual(headers.get("Access-Control-Allow-Origin"), origin)
            self.assertIn("GET", headers.get("Access-Control-Allow-Methods", ""))

    def test_cors_rejects_foreign_origin(self):
        _, headers = self._raw("GET", "/api/health", "https://evil.example.com")
        self.assertIsNone(headers.get("Access-Control-Allow-Origin"))

    def test_options_preflight_is_handled(self):
        status, headers = self._raw("OPTIONS", "/api/task-runs", "http://127.0.0.1:4321")
        self.assertEqual(status, 204)
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "http://127.0.0.1:4321")
        self.assertIn("POST", headers.get("Access-Control-Allow-Methods", ""))
        self.assertIn("Content-Type", headers.get("Access-Control-Allow-Headers", ""))


if __name__ == "__main__":
    unittest.main()
