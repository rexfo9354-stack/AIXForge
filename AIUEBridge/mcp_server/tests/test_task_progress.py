"""ComfyUI / Blender 异步任务进度查询接口。"""

from __future__ import annotations

import json
import threading

from adapters.blender.client import BlenderClient


def _create_task(client, *, step_type: str, **payload):
    body = {
        "request_text": "进度查询测试",
        "steps": [{"step_type": step_type, "input": {}}],
        **payload,
    }
    response = client.post("/api/v1/tasks", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _start_task(client, services, task):
    task_id = task["task_id"]
    assert client.post(f"/api/v1/tasks/{task_id}/approve-plan").status_code == 200
    services.tasks.mark_task_running(task_id)
    services.tasks.mark_step_running(task_id, task["steps"][0]["step_id"])
    return task_id


def test_task_progress_for_draft_and_queued(client):
    task = _create_task(client, step_type="comfyui")
    task_id = task["task_id"]

    draft = client.get(f"/api/v1/tasks/{task_id}/progress")
    assert draft.status_code == 200, draft.text
    body = draft.json()
    assert body["status"] == "DRAFT"
    assert body["percent"] == 0.0
    assert body["indeterminate"] is False
    assert body["steps_total"] == 1

    assert client.post(f"/api/v1/tasks/{task_id}/approve-plan").status_code == 200
    queued = client.get(f"/api/v1/tasks/{task_id}/progress").json()
    assert queued["status"] == "QUEUED"
    assert queued["percent"] == 0.0


def test_task_progress_reports_comfyui_backend(client, services, monkeypatch):
    task = _create_task(client, step_type="comfyui")
    task_id = _start_task(client, services, task)

    monkeypatch.setattr(
        services.comfyui,
        "progress_for_task",
        lambda tid: {
            "backend": "comfyui",
            "task_id": tid,
            "prompt_id": "p-1",
            "state": "running",
            "queue_position": 0,
        },
    )
    body = client.get(f"/api/v1/tasks/{task_id}/progress").json()
    assert body["status"] == "RUNNING"
    assert body["backend"] == "comfyui"
    assert body["indeterminate"] is True
    assert body["percent"] == 0.0
    assert body["backend_progress"]["prompt_id"] == "p-1"
    assert body["current_step"]["step_type"] == "comfyui"


def test_task_progress_uses_blender_percent(client, services, monkeypatch):
    task = _create_task(client, step_type="blender_optimize")
    task_id = _start_task(client, services, task)

    class _FakeBlender:
        def job_progress(self, tid):
            return {
                "backend": "blender",
                "task_id": tid,
                "state": "running",
                "percent": 50.0,
                "stage": "imported",
            }

    monkeypatch.setattr(services, "blender", _FakeBlender())
    body = client.get(f"/api/v1/tasks/{task_id}/progress").json()
    assert body["backend"] == "blender"
    assert body["indeterminate"] is False
    assert body["percent"] == 50.0
    assert body["backend_progress"]["stage"] == "imported"


def test_comfyui_progress_routes(client, services, monkeypatch):
    monkeypatch.setattr(
        services.comfyui,
        "progress_for_task",
        lambda tid: {"task_id": tid, "prompt_id": "p-2", "state": "queued"},
    )
    task_level = client.get("/api/v1/comfyui/tasks/T-1/progress")
    assert task_level.status_code == 200, task_level.text
    assert task_level.json()["prompt_id"] == "p-2"

    monkeypatch.setattr(
        services.comfyui.client,
        "progress",
        lambda prompt_id: {
            "prompt_id": prompt_id,
            "state": "running",
            "queue_position": 0,
            "completed": False,
            "images": [],
        },
    )
    prompt_level = client.get("/api/v1/comfyui/prompts/p-3/progress")
    assert prompt_level.status_code == 200, prompt_level.text
    assert prompt_level.json()["state"] == "running"

    monkeypatch.setattr(services.comfyui, "progress_for_task", lambda tid: None)
    assert client.get("/api/v1/comfyui/tasks/UNKNOWN/progress").status_code == 404


def test_blender_task_progress_route(client, services, monkeypatch):
    class _FakeBlender:
        def job_progress(self, tid):
            if tid != "B-1":
                return None
            return {"backend": "blender", "task_id": tid, "state": "running", "percent": 20.0}

    monkeypatch.setattr(services, "blender", _FakeBlender())
    response = client.get("/api/v1/blender/tasks/B-1/progress")
    assert response.status_code == 200, response.text
    assert response.json()["percent"] == 20.0
    assert client.get("/api/v1/blender/tasks/B-2/progress").status_code == 404


def test_blender_client_job_progress(tmp_path):
    work_root = tmp_path / "blender"
    started = threading.Event()
    release = threading.Event()

    def runner(argv, payload, work, timeout):
        work.mkdir(parents=True, exist_ok=True)
        (work / "progress.json").write_text(
            json.dumps({"percent": 42, "stage": "imported", "message": "已导入"}),
            encoding="utf-8",
        )
        started.set()
        assert release.wait(5)
        output = work / "out.glb"
        output.write_bytes(b"glb")
        return 0, "", {
            "op": "import",
            "outputs": [
                {"kind": "MODEL", "filename": "out.glb", "stored_path": str(output)}
            ],
        }

    client = BlenderClient("blender", work_root, runner=runner)
    thread = threading.Thread(
        target=client.run,
        kwargs={"op": "import", "task_id": "T-1", "params": {"source_path": "chair.fbx"}},
        daemon=True,
    )
    thread.start()
    assert started.wait(5)

    running = client.job_progress("T-1")
    assert running is not None
    assert running["state"] == "running"
    assert running["percent"] == 42.0
    assert running["stage"] == "imported"
    assert running["workdir"]

    release.set()
    thread.join(5)
    assert not thread.is_alive()

    finished = client.job_progress("T-1")
    assert finished is not None
    assert finished["state"] == "completed"
    assert finished["percent"] == 100.0
    assert finished["outputs"][0]["filename"] == "out.glb"
    assert client.job_progress("missing") is None
