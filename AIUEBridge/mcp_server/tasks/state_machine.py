"""集中式任务/步骤状态机。

所有状态变更必须经过本模块，禁止在路由或服务里硬编码迁移。
"""

from __future__ import annotations

from typing import Final

TASK_STATUSES: Final[tuple[str, ...]] = (
    "DRAFT",
    "VALIDATING",
    "QUEUED",
    "RUNNING",
    "SUCCEEDED",
    "FAILED",
    "CANCELLED",
    "NEEDS_REVIEW",
    "NEEDS_RECONCILIATION",
)

STEP_STATUSES: Final[tuple[str, ...]] = (
    "PENDING",
    "READY",
    "RUNNING",
    "SUCCEEDED",
    "FAILED",
    "RETRY_WAIT",
    "CANCEL_REQUESTED",
    "CANCELLED",
    "SKIPPED",
    "UNKNOWN_OUTCOME",
)

TASK_TERMINAL: Final[frozenset[str]] = frozenset({"SUCCEEDED", "FAILED", "CANCELLED"})
STEP_TERMINAL: Final[frozenset[str]] = frozenset({"SUCCEEDED", "FAILED", "CANCELLED", "SKIPPED"})

TASK_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "DRAFT": frozenset({"VALIDATING", "CANCELLED"}),
    "VALIDATING": frozenset({"QUEUED", "DRAFT", "FAILED", "CANCELLED"}),
    "QUEUED": frozenset({"RUNNING", "FAILED", "CANCELLED"}),
    "RUNNING": frozenset(
        {
            "SUCCEEDED",
            "FAILED",
            "CANCELLED",
            "NEEDS_REVIEW",
            "NEEDS_RECONCILIATION",
            "QUEUED",
        }
    ),
    "SUCCEEDED": frozenset(),
    "FAILED": frozenset({"QUEUED", "NEEDS_REVIEW", "CANCELLED"}),
    "CANCELLED": frozenset(),
    "NEEDS_REVIEW": frozenset({"QUEUED", "FAILED", "CANCELLED"}),
    "NEEDS_RECONCILIATION": frozenset({"NEEDS_REVIEW", "FAILED", "QUEUED"}),
}

STEP_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "PENDING": frozenset({"READY", "SKIPPED", "CANCELLED"}),
    # READY -> SUCCEEDED：外部副作用幂等命中，无需真正执行即可复用结果。
    "READY": frozenset({"RUNNING", "SUCCEEDED", "FAILED", "SKIPPED", "CANCELLED"}),
    "RUNNING": frozenset(
        {
            "SUCCEEDED",
            "FAILED",
            "RETRY_WAIT",
            "CANCEL_REQUESTED",
            "UNKNOWN_OUTCOME",
        }
    ),
    "RETRY_WAIT": frozenset({"READY", "FAILED", "CANCELLED"}),
    "CANCEL_REQUESTED": frozenset({"CANCELLED", "FAILED"}),
    "SUCCEEDED": frozenset(),
    "FAILED": frozenset({"READY", "SKIPPED", "CANCELLED"}),
    "CANCELLED": frozenset(),
    "SKIPPED": frozenset(),
    # UNKNOWN_OUTCOME -> SUCCEEDED/FAILED：自动对账确认外部副作用后的收敛。
    "UNKNOWN_OUTCOME": frozenset({"SUCCEEDED", "READY", "FAILED"}),
}


class InvalidTransition(Exception):
    """非法状态迁移。"""

    def __init__(self, kind: str, current: str, target: str) -> None:
        super().__init__(f"非法{kind}状态迁移: {current} -> {target}")
        self.kind = kind
        self.current = current
        self.target = target


def can_transition_task(current: str, target: str) -> bool:
    return target in TASK_TRANSITIONS.get(current, frozenset())


def can_transition_step(current: str, target: str) -> bool:
    return target in STEP_TRANSITIONS.get(current, frozenset())


def assert_task_transition(current: str, target: str) -> None:
    if not can_transition_task(current, target):
        raise InvalidTransition("任务", current, target)


def assert_step_transition(current: str, target: str) -> None:
    if not can_transition_step(current, target):
        raise InvalidTransition("步骤", current, target)


def task_is_terminal(status: str) -> bool:
    return status in TASK_TERMINAL


def step_is_terminal(status: str) -> bool:
    return status in STEP_TERMINAL
