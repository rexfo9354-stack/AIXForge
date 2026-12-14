"""任务 API：创建、审批、取消、重试、事件、报告、调度与恢复。"""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from web_app import create_app


def _create(client, **payload):
    response = client.post("/api/v1/tasks", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_task_lifecycle(client):
    task = _create(client, request_text="生成一张岩石贴图")
    assert task["status"] == "DRAFT"
    assert len(task["steps"]) == 1
    task_id = task["task_id"]

    approved = client.post(f"/api/v1/tasks/{task_id}/approve-plan")
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "QUEUED"
    assert approved.json()["steps"][0]["status"] == "READY"

    events = client.get(f"/api/v1/tasks/{task_id}/events")
    assert events.status_code == 200
    types = [item["event_type"] for item in events.json()["items"]]
    assert "TASK_CREATED" in types
    assert "PLAN_APPROVED" in types

    cancelled = client.post(f"/api/v1/tasks/{task_id}/cancel", json={"reason": "用户取消"})
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "CANCELLED"
    assert cancelled.json()["steps"][0]["status"] == "CANCELLED"

    retried = client.post(f"/api/v1/tasks/{task_id}/retry")
    assert retried.status_code == 201, retried.text
    new_task = retried.json()
    assert new_task["parent_task_id"] == task_id
    assert new_task["status"] == "QUEUED"
    assert new_task["task_id"] != task_id

    report = client.get(f"/api/v1/tasks/{new_task['task_id']}/report")
    assert report.status_code == 200
    body = report.json()
    assert body["status"] == "QUEUED"
    assert body["steps_total"] == 1
    assert body["assets"] == []
    assert "duration_seconds" in body
    assert "generated_at" in body


def test_idempotent_create(client):
    payload = {"request_text": "重复请求", "idempotency_key": "IDEM-1"}
    first = client.post("/api/v1/tasks", json=payload)
    second = client.post("/api/v1/tasks", json=payload)
    assert first.status_code == 201
    assert second.status_code == 200
    assert first.json()["task_id"] == second.json()["task_id"]
    assert second.json()["deduplicated"] is True


def test_revise_plan_only_in_draft(client):
    task = _create(
        client,
        request_text="两步任务",
        steps=[
            {"step_type": "workflow"},
            {"step_type": "workflow", "depends_on": [0]},
        ],
    )
    assert len(task["steps"]) == 2
    task_id = task["task_id"]

    revised = client.post(
        f"/api/v1/tasks/{task_id}/revise-plan",
        json={"steps": [{"step_type": "workflow"}]},
    )
    assert revised.status_code == 200, revised.text
    assert len(revised.json()["steps"]) == 1

    approved = client.post(f"/api/v1/tasks/{task_id}/approve-plan")
    assert approved.status_code == 200
    again = client.post(f"/api/v1/tasks/{task_id}/revise-plan", json={"steps": []})
    assert again.status_code == 409
    assert again.json()["error_code"] == "INVALID_STATE"


def test_step_retry_after_failure(client, services):
    task = _create(client, request_text="失败后重跑单步")
    task_id = task["task_id"]
    client.post(f"/api/v1/tasks/{task_id}/approve-plan")
    step_id = task["steps"][0]["step_id"]

    services.tasks.mark_task_running(task_id)
    services.tasks.mark_step_running(task_id, step_id)
    services.tasks.mark_step_failed(task_id, step_id, "SIMULATED", "模拟失败")
    services.tasks.fail_task(task_id, "SIMULATED", "模拟失败")

    retried = client.post(f"/api/v1/tasks/{task_id}/steps/{step_id}/retry")
    assert retried.status_code == 202, retried.text
    body = retried.json()
    assert body["status"] == "QUEUED"
    step = next(item for item in body["steps"] if item["step_id"] == step_id)
    assert step["status"] == "READY"


def test_scheduler_not_configured(make_config):
    cfg = make_config(scheduler_enabled=True)
    with TestClient(create_app(cfg)) as client:
        task = _create(client, request_text="无执行器")
        task_id = task["task_id"]
        client.post(f"/api/v1/tasks/{task_id}/approve-plan")

        deadline = time.time() + 3
        body = None
        while time.time() < deadline:
            body = client.get(f"/api/v1/tasks/{task_id}").json()
            if body["status"] == "FAILED":
                break
            time.sleep(0.05)
        assert body is not None
        assert body["status"] == "FAILED"
        assert body["error_code"] == "NOT_CONFIGURED"
        events = client.get(f"/api/v1/tasks/{task_id}/events").json()["items"]
        assert any(item["event_type"] == "STEP_FAILED" for item in events)


def test_scheduler_with_registered_executor(make_config):
    cfg = make_config(scheduler_enabled=True)
    with TestClient(create_app(cfg)) as client:
        client.app.state.v1.scheduler.register_executor(
            "workflow", lambda step, task: {"artifact": "ok"}
        )
        task = _create(
            client,
            request_text="可执行任务",
            steps=[{"step_type": "workflow"}],
        )
        task_id = task["task_id"]
        client.post(f"/api/v1/tasks/{task_id}/approve-plan")

        deadline = time.time() + 3
        body = None
        while time.time() < deadline:
            body = client.get(f"/api/v1/tasks/{task_id}").json()
            if body["status"] in {"SUCCEEDED", "FAILED"}:
                break
            time.sleep(0.05)
        assert body is not None
        assert body["status"] == "SUCCEEDED"
        step = body["steps"][0]
        assert step["output"] == {"artifact": "ok"}


def test_recovery_marks_running_as_needs_reconciliation(client, services):
    now = "2026-11-03T00:00:00+00:00"
    task_id = "T-MANUAL"
    step_id = f"{task_id}-s1"
    conn = services.db.connect()
    try:
        conn.execute(
            """
            INSERT INTO tasks (id, request_text, status, created_at, updated_at, started_at)
            VALUES (?, ?, 'RUNNING', ?, ?, ?)
            """,
            (task_id, "重启恢复测试", now, now, now),
        )
        conn.execute(
            """
            INSERT INTO task_steps
                (id, task_id, step_index, step_type, depends_on_json, input_json,
                 status, attempt_count, max_attempts, resource_class, timeout_seconds,
                 created_at, updated_at, started_at)
            VALUES (?, ?, 0, 'workflow', '[]', '{}', 'RUNNING', 1, 3, 'GPU_HEAVY', 600, ?, ?, ?)
            """,
            (step_id, task_id, now, now, now),
        )
        conn.commit()
    finally:
        conn.close()

    stats = services.tasks.recover()
    assert stats["reconciled"] >= 1
    task = client.get(f"/api/v1/tasks/{task_id}").json()
    assert task["status"] == "NEEDS_RECONCILIATION"
    assert task["steps"][0]["status"] == "UNKNOWN_OUTCOME"
