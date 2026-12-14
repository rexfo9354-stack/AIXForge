"""任务报告生成（纯展示层，不修改数据库）。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def build_report(task: dict[str, Any], events_count: int = 0) -> dict[str, Any]:
    steps = task.get("steps") or []
    succeeded = [step for step in steps if step.get("status") == "SUCCEEDED"]
    failed = [step for step in steps if step.get("status") in {"FAILED", "UNKNOWN_OUTCOME"}]
    outputs = [
        {
            "step_id": step.get("step_id"),
            "step_type": step.get("step_type"),
            "output": step.get("output"),
        }
        for step in succeeded
        if step.get("output")
    ]
    duration = None
    if task.get("started_at") and task.get("finished_at"):
        try:
            start = datetime.fromisoformat(task["started_at"])
            end = datetime.fromisoformat(task["finished_at"])
            duration = round((end - start).total_seconds(), 3)
        except ValueError:
            duration = None
    return {
        "task_id": task.get("task_id"),
        "status": task.get("status"),
        "request_text": task.get("request_text"),
        "workflow_id": task.get("workflow_id"),
        "error_code": task.get("error_code"),
        "error_message": task.get("error_message"),
        "created_at": task.get("created_at"),
        "started_at": task.get("started_at"),
        "finished_at": task.get("finished_at"),
        "duration_seconds": duration,
        "steps_total": len(steps),
        "steps_succeeded": len(succeeded),
        "steps_failed": len(failed),
        "events_count": events_count,
        "outputs": outputs,
        "steps": steps,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
