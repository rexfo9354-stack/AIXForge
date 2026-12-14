"""第一阶段补齐的回归测试：持久化重试、副作用幂等、Saga 补偿、自动对账。"""

from __future__ import annotations

import threading
import time

from api.v1.services import build_services
from tasks.compensation import CompensationRegistry, CompensationResult
from tasks.idempotency import extract_external_token, retry_delay
from tasks.models import StepSpec, TaskCreateRequest
from tasks.reconciliation import ReconciliationRegistry, UnrealOperationReconciler


def _create_task(services, text: str, steps: list[StepSpec]) -> dict:
    task, duplicated = services.tasks.create(
        TaskCreateRequest(request_text=text, steps=steps)
    )
    assert duplicated is False
    services.tasks.approve_plan(task["task_id"])
    return services.tasks.get(task["task_id"])


def _run_step(services, task_id: str, step_id: str, output: dict) -> None:
    services.tasks.mark_task_running(task_id)
    services.tasks.mark_step_running(task_id, step_id)
    services.tasks.mark_step_succeeded(task_id, step_id, output)


def test_retry_due_is_persisted_and_survives_restart(make_config):
    cfg = make_config()
    first = build_services(cfg)
    task = _create_task(
        first,
        "重试到期持久化",
        [StepSpec(step_type="workflow", max_attempts=3)],
    )
    task_id = task["task_id"]
    step_id = task["steps"][0]["step_id"]
    first.tasks.mark_task_running(task_id)
    first.tasks.mark_step_running(task_id, step_id)
    target = first.tasks.mark_step_failed(
        task_id, step_id, "TRANSIENT", "临时失败", retryable=True
    )
    assert target == "RETRY_WAIT"
    due = first.tasks.get(task_id)["steps"][0]["retry_due_at"]
    assert due
    assert retry_delay(1) == 1.0

    # 模拟进程重启：同一个数据目录重建整套服务。
    restarted = build_services(cfg)
    restored = restarted.tasks.get(task_id)["steps"][0]
    assert restored["status"] == "RETRY_WAIT"
    assert restored["retry_due_at"] == due
    # 模拟服务停机期间到期：把到期时间改成过去，维护扫描应立即接管。
    conn = restarted.db.connect()
    try:
        conn.execute(
            "UPDATE task_steps SET retry_due_at = ? WHERE id = ?",
            ("2020-01-01T00:00:00+00:00", step_id),
        )
        conn.commit()
    finally:
        conn.close()
    assert [item["step_id"] for item in restarted.tasks.due_retry_steps()] == [step_id]

    restarted.tasks.promote_retry_wait(task_id, step_id)
    promoted = restarted.tasks.get(task_id)["steps"][0]
    assert promoted["status"] == "READY"
    assert promoted["retry_due_at"] is None


def test_scheduler_maintenance_promotes_due_retry(services):
    task = _create_task(services, "维护线程重试", [StepSpec(step_type="workflow", max_attempts=3)])
    task_id = task["task_id"]
    step_id = task["steps"][0]["step_id"]
    services.tasks.mark_task_running(task_id)
    services.tasks.mark_step_running(task_id, step_id)
    services.tasks.mark_step_failed(task_id, step_id, "TRANSIENT", "临时失败", retryable=True)
    assert services.tasks.get(task_id)["steps"][0]["status"] == "RETRY_WAIT"

    scheduler = services.scheduler
    gate = threading.Event()

    def blocking_executor(step, task):
        gate.wait(5)
        return {"ok": True}

    scheduler.register_executor("workflow", blocking_executor)
    scheduler.maintenance_interval = 0.1
    scheduler.reconcile_interval = 100.0
    scheduler.start()
    try:
        deadline = time.monotonic() + 5
        status = ""
        while time.monotonic() < deadline:
            step = services.tasks.get(task_id)["steps"][0]
            status = step["status"]
            if status in {"READY", "RUNNING"} and step["retry_due_at"] is None:
                break
            time.sleep(0.05)
        assert status in {"READY", "RUNNING"}
    finally:
        gate.set()
        scheduler.stop()


def test_side_effect_idempotency_reuses_cached_output(client, services):
    spec = StepSpec(step_type="workflow", idempotency_key="SIDE-EFFECT-IDEM")
    first = _create_task(services, "首次提交 ComfyUI", [spec])
    _run_step(services, first["task_id"], first["steps"][0]["step_id"], {"prompt_id": "P-1", "artifact": "ok"})

    second = _create_task(services, "重复提交 ComfyUI", [spec])
    calls: list[dict] = []
    services.scheduler.register_executor(
        "workflow", lambda step, task: calls.append(step) or {"prompt_id": "P-2"}
    )
    services.scheduler._process(second["task_id"])

    step = services.tasks.get(second["task_id"])["steps"][0]
    assert step["status"] == "SUCCEEDED"
    assert step["output"]["prompt_id"] == "P-1"
    assert step["external_token"] == "prompt_id:P-1"
    assert calls == []
    assert extract_external_token(step["output"]) == "prompt_id:P-1"
    events = services.tasks.events(second["task_id"])
    assert any(item["event_type"] == "STEP_IDEMPOTENT_HIT" for item in events)


def test_compensation_runs_in_reverse_order(client, services):
    order: list[str] = []

    class RecordingCompensator:
        def __init__(self, name: str) -> None:
            self.name = name

        def compensate(self, step: dict, task: dict) -> CompensationResult:
            order.append(step["step_id"])
            return CompensationResult(True, f"{self.name} compensated")

    registry = CompensationRegistry()
    registry.register("workflow", RecordingCompensator("workflow"))
    registry.register("ue_tool", RecordingCompensator("ue_tool"))
    services.scheduler.compensation = registry

    task = _create_task(
        services,
        "补偿测试",
        [
            StepSpec(
                step_type="workflow",
                input={"compensable": True},
                idempotency_key="COMP-WORKFLOW",
            ),
            StepSpec(
                step_type="ue_tool",
                input={"compensable": True},
                idempotency_key="COMP-UE",
            ),
        ],
    )
    task_id = task["task_id"]
    step_ids = [step["step_id"] for step in task["steps"]]
    _run_step(services, task_id, step_ids[0], {"prompt_id": "P-COMP"})
    _run_step(services, task_id, step_ids[1], {"operation_id": "OP-COMP"})

    services.scheduler._fail_task(task_id, "TEST_FAILED", "触发补偿")

    assert order == list(reversed(step_ids))
    stored = services.tasks.get(task_id)["steps"]
    assert all(step["compensated"] for step in stored)
    events = [item["event_type"] for item in services.tasks.events(task_id)]
    assert events.count("COMPENSATION_STARTED") == 2
    assert events.count("COMPENSATION_SUCCEEDED") == 2
    assert "COMPENSATION_COMPLETED" in events
    # 已补偿步骤不得再作为幂等复用来源，否则重试会复用已撤销的资产。
    assert services.tasks.find_succeeded_by_idempotency("COMP-WORKFLOW", "workflow") is None
    assert services.tasks.find_succeeded_by_idempotency("COMP-UE", "ue_tool") is None


def test_retry_task_inherits_external_token(client, services):
    task = _create_task(services, "重试继承 token", [StepSpec(step_type="ue_tool")])
    task_id = task["task_id"]
    step_id = task["steps"][0]["step_id"]
    _run_step(services, task_id, step_id, {"operation_id": "OP-RETRY"})
    services.tasks.fail_task(task_id, "LATER_FAILED", "后续步骤失败")

    retried = services.tasks.retry_task(task_id)
    step = retried["steps"][0]
    assert step["external_token"] == "operation_id:OP-RETRY"
    assert step["compensated"] is False


def test_reconciliation_confirms_success_and_failure(client, services):
    class FakeUEClient:
        def __init__(self, status: str) -> None:
            self.status = status

        def get_operation(self, operation_id: str) -> dict:
            return {
                "operation_id": operation_id,
                "status": self.status,
                "success": self.status == "SUCCEEDED",
                "result": {"object_path": "/Game/Generated/Reconciled"},
            }

    registry = ReconciliationRegistry()
    registry.register("ue_tool", UnrealOperationReconciler(FakeUEClient("SUCCEEDED")))
    registry.register("ue_import_texture", UnrealOperationReconciler(FakeUEClient("FAILED")))
    services.scheduler.reconciliation = registry

    def _unknown_task(text: str, step_type: str, token: str) -> tuple[str, str]:
        task = _create_task(services, text, [StepSpec(step_type=step_type)])
        task_id = task["task_id"]
        step_id = task["steps"][0]["step_id"]
        services.tasks.mark_task_running(task_id)
        services.tasks.mark_step_running(task_id, step_id)
        services.tasks.mark_step_unknown(
            task_id, step_id, "执行结果未知", external_token=token
        )
        services.tasks.mark_needs_reconciliation(task_id, "等待对账")
        return task_id, step_id

    success_id, success_step = _unknown_task("对账成功", "ue_tool", "operation_id:OP-OK")
    stats = services.scheduler.reconcile_once(success_id)
    assert stats["succeeded"] == 1
    success = services.tasks.get(success_id)
    assert success["status"] == "QUEUED"
    step = next(item for item in success["steps"] if item["step_id"] == success_step)
    assert step["status"] == "SUCCEEDED"
    assert step["output"]["ue_object_path"] == "/Game/Generated/Reconciled"

    failure_id, failure_step = _unknown_task(
        "对账失败", "ue_import_texture", "operation_id:OP-FAIL"
    )
    stats = services.scheduler.reconcile_once(failure_id)
    assert stats["failed"] == 1
    failure = services.tasks.get(failure_id)
    assert failure["status"] == "FAILED"
    step = next(item for item in failure["steps"] if item["step_id"] == failure_step)
    assert step["status"] == "FAILED"
    assert step["error_code"] == "EXTERNAL_EXECUTION_FAILED"
