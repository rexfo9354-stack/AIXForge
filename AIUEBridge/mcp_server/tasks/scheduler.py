"""单进程有界任务调度器。

- 有界队列，避免无限堆积。
- 默认单 worker，等价 GPU_HEAVY=1。
- 通过 `register_executor(step_type, executor)` 注入适配器。
- 未注册执行器时显式返回 `NOT_CONFIGURED`，不静默跳过。
- 重试到期时间持久化在 task_steps.retry_due_at，由维护线程扫描，重启不丢。
- 执行前查同幂等键/外部 token 的已完成步骤，命中则复用输出，不重复提交副作用。
- 任务失败时按逆序执行已声明 compensable 的步骤补偿。
- 维护线程周期性对账 NEEDS_RECONCILIATION 任务。
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from typing import Any, Callable, Protocol

from logging_setup import bind_log_context
from tasks.compensation import CompensationRegistry
from tasks.reconciliation import ReconciliationRegistry

logger = logging.getLogger("aiuebridge.tasks.scheduler")


class StepExecutorError(Exception):
    """执行器抛出的可分类错误。"""

    def __init__(
        self,
        error_code: str,
        message: str,
        *,
        retryable: bool = False,
        external_token: str | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.retryable = retryable
        self.external_token = external_token


class StepUnknownOutcome(Exception):
    """执行器主动上报：副作用是否发生无法确认，禁止盲目重试。

    调度器捕获后把步骤置为 UNKNOWN_OUTCOME，任务转 NEEDS_RECONCILIATION。
    可携带 external_token 供后续自动对账使用。
    """

    def __init__(self, message: str = "执行结果未知", *, external_token: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.external_token = external_token


class StepExecutor(Protocol):
    def execute(self, step: dict[str, Any], task: dict[str, Any]) -> dict[str, Any] | None:
        ...


class Scheduler:
    def __init__(
        self,
        service: Any,
        *,
        max_queue: int = 100,
        poll_timeout: float = 0.5,
        maintenance_interval: float = 1.0,
        reconcile_interval: float = 10.0,
        compensation: CompensationRegistry | None = None,
        reconciliation: ReconciliationRegistry | None = None,
    ) -> None:
        self.service = service
        self.max_queue = max_queue
        self.poll_timeout = poll_timeout
        self.maintenance_interval = max(0.1, float(maintenance_interval))
        self.reconcile_interval = max(0.5, float(reconcile_interval))
        self.compensation = compensation or CompensationRegistry()
        self.reconciliation = reconciliation or ReconciliationRegistry()
        self._queue: queue.Queue[str] = queue.Queue(maxsize=max_queue)
        self._executors: dict[str, Any] = {}
        self._pending: set[str] = set()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._maintenance_thread: threading.Thread | None = None
        self._last_reconcile: dict[str, float] = {}

    # ------------------------------------------------------------ 注册/生命周期
    def register_executor(self, step_type: str, executor: StepExecutor | Callable[..., Any]) -> None:
        self._executors[step_type] = executor

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="aiuebridge-scheduler",
            daemon=True,
        )
        self._thread.start()
        self._maintenance_thread = threading.Thread(
            target=self._maintenance_loop,
            name="aiuebridge-scheduler-maintenance",
            daemon=True,
        )
        self._maintenance_thread.start()

    def stop(self) -> None:
        self._stop.set()
        for thread in (self._maintenance_thread, self._thread):
            if thread is not None:
                thread.join(timeout=3.0)
        self._maintenance_thread = None
        self._thread = None

    def enqueue(self, task_id: str) -> bool:
        with self._lock:
            if task_id in self._pending:
                return False
        try:
            self._queue.put_nowait(task_id)
        except queue.Full:
            with self._lock:
                self._pending.discard(task_id)
            logger.warning("scheduler queue full, task stays QUEUED: %s", task_id)
            try:
                task = self.service.get_raw(task_id)
                if task is not None:
                    self.service._append_event_safe(
                        task_id,
                        "SCHEDULER_BUSY",
                        "调度队列已满，任务保持排队",
                        level="WARNING",
                    )
            except Exception:
                logger.debug("failed to record SCHEDULER_BUSY", exc_info=True)
            return False
        with self._lock:
            self._pending.add(task_id)
        return True

    # ------------------------------------------------------------ worker
    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                task_id = self._queue.get(timeout=self.poll_timeout)
            except queue.Empty:
                continue
            with self._lock:
                self._pending.discard(task_id)
            try:
                with bind_log_context(task_id=task_id):
                    self._process(task_id)
            except Exception:
                logger.exception("scheduler failed on task %s", task_id)
            finally:
                self._queue.task_done()

    def _process(self, task_id: str) -> None:
        task = self.service.get_raw(task_id)
        if task is None:
            return
        if task["status"] not in {"QUEUED", "RUNNING"}:
            return
        if self.service.cancel_if_requested(task_id):
            self._fail_task(task_id, "CANCELLED", "任务已取消")
            return

        done, failed = self.service.task_progress(task_id)
        if done:
            self.service.mark_task_succeeded(task_id)
            return
        if failed:
            self._fail_task(task_id, "STEP_FAILED", "存在失败步骤，任务终止")
            return

        self.service.mark_task_running(task_id)

        while not self._stop.is_set():
            if self.service.cancel_if_requested(task_id):
                self._fail_task(task_id, "CANCELLED", "任务已取消")
                return
            step = self.service.next_runnable_step(task_id)
            if step is None:
                done, failed = self.service.task_progress(task_id)
                if failed:
                    self._fail_task(task_id, "STEP_FAILED", "依赖步骤失败，任务终止")
                elif done:
                    self.service.mark_task_succeeded(task_id)
                return

            cached = self._reuse_cached_output(step, task_id)
            if cached is not None:
                self.service.mark_step_idempotent_hit(
                    task_id,
                    step["step_id"],
                    cached["output"],
                    source_task_id=cached["task_id"],
                    source_step_id=cached["step_id"],
                    token=cached.get("external_token"),
                )
                done, failed = self.service.task_progress(task_id)
                if failed:
                    self._fail_task(task_id, "STEP_FAILED", "依赖步骤失败，任务终止")
                    return
                if done:
                    self.service.mark_task_succeeded(task_id)
                    return
                continue

            executor = self._executors.get(step["step_type"])
            if executor is None:
                message = f"未注册执行器: {step['step_type']}"
                self.service.mark_step_failed(
                    task_id,
                    step["step_id"],
                    "NOT_CONFIGURED",
                    message,
                    retryable=False,
                )
                self._fail_task(task_id, "NOT_CONFIGURED", message)
                return

            running = self.service.mark_step_running(task_id, step["step_id"])
            timeout = float(running.get("timeout_seconds") or 600)
            fresh = self.service.get_raw(task_id)
            if fresh is not None:
                task = fresh
            try:
                with bind_log_context(task_id=task_id, step_id=step["step_id"]):
                    output = self._invoke_with_timeout(executor, running, task, timeout)
            except FutureTimeout:
                self.service.mark_step_unknown(
                    task_id,
                    step["step_id"],
                    f"步骤执行超时（{timeout:.0f}s），结果未知",
                )
                self.service.mark_needs_reconciliation(task_id, "步骤执行超时，结果需人工核对")
                return
            except StepUnknownOutcome as exc:
                self.service.mark_step_unknown(
                    task_id, step["step_id"], exc.message, external_token=exc.external_token
                )
                self.service.mark_needs_reconciliation(task_id, "执行结果未知，需人工核对")
                return
            except StepExecutorError as exc:
                self._handle_failure(
                    task_id,
                    step["step_id"],
                    exc.error_code,
                    exc.message,
                    exc.retryable,
                    external_token=exc.external_token,
                )
                return
            except Exception as exc:  # noqa: BLE001 - 执行器边界必须兜底
                logger.exception("executor crashed on step %s", step["step_id"])
                self._handle_failure(
                    task_id,
                    step["step_id"],
                    "EXECUTION_FAILED",
                    str(exc) or exc.__class__.__name__,
                    False,
                )
                return

            self.service.mark_step_succeeded(task_id, step["step_id"], output)
            done, failed = self.service.task_progress(task_id)
            if failed:
                self._fail_task(task_id, "STEP_FAILED", "存在失败步骤，任务终止")
                return
            if done:
                self.service.mark_task_succeeded(task_id)
                return

    def _invoke_with_timeout(
        self,
        executor: Any,
        step: dict[str, Any],
        task: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any] | None:
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="aiuebridge-step")
        try:
            future = pool.submit(self._invoke, executor, step, task)
            return future.result(timeout=timeout)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    @staticmethod
    def _invoke(executor: Any, step: dict[str, Any], task: dict[str, Any]) -> dict[str, Any] | None:
        if callable(executor):
            return executor(step, task)
        return executor.execute(step, task)

    # ------------------------------------------------------------ 幂等复用
    def _reuse_cached_output(self, step: dict[str, Any], task_id: str) -> dict[str, Any] | None:
        step_type = str(step.get("step_type") or "")
        found = self.service.find_succeeded_by_idempotency(
            step.get("idempotency_key"), step_type, exclude_task_id=task_id
        )
        if found is not None and isinstance(found.get("output"), dict):
            return found
        return self.service.find_succeeded_by_token(
            step.get("external_token"), step_type=step_type, exclude_task_id=task_id
        )

    # ------------------------------------------------------------ 失败/补偿
    def _handle_failure(
        self,
        task_id: str,
        step_id: str,
        error_code: str,
        message: str,
        retryable: bool,
        *,
        external_token: str | None = None,
    ) -> None:
        # 外部系统明确报告“结果未知”时禁止盲目重试，直接进入对账。
        if error_code == "UNKNOWN_EXECUTION_OUTCOME":
            self.service.mark_step_unknown(
                task_id, step_id, message, external_token=external_token
            )
            self.service.mark_needs_reconciliation(task_id, "执行结果未知，需对账确认")
            return
        target = self.service.mark_step_failed(
            task_id, step_id, error_code, message, retryable=retryable
        )
        if target == "RETRY_WAIT":
            if external_token:
                try:
                    with self.service._tx() as conn:
                        conn.execute(
                            "UPDATE task_steps SET external_token = ? WHERE id = ?",
                            (external_token, step_id),
                        )
                except Exception:
                    logger.debug("persist failure token failed", exc_info=True)
            # 到期时间已在 mark_step_failed 落库，维护线程会扫描并重新排队。
            return
        self._fail_task(task_id, error_code, message)

    def _fail_task(self, task_id: str, error_code: str, message: str) -> None:
        """任务失败收敛 + Saga 逆序补偿。重复失败不会重复补偿。"""
        task = self.service.get_raw(task_id)
        already_terminal = task is None or task["status"] in {"SUCCEEDED", "FAILED", "CANCELLED"}
        if not already_terminal:
            self.service.fail_task(task_id, error_code, message)
        try:
            stats = self.compensation.compensate_task(task_id, self.service, reason=message)
            if stats["attempted"]:
                self.service._append_event_safe(
                    task_id, "COMPENSATION_COMPLETED", "补偿流程结束", details=stats
                )
        except Exception:  # noqa: BLE001 - 补偿失败不能影响任务失败状态
            logger.exception("compensation failed for task %s", task_id)

    # ------------------------------------------------------------ 维护（重试/对账）
    def _maintenance_loop(self) -> None:
        while not self._stop.is_set():
            if self._stop.wait(self.maintenance_interval):
                return
            try:
                self.scan_due_retries()
            except Exception:
                logger.exception("retry maintenance failed")
            try:
                self._reconcile_due()
            except Exception:
                logger.exception("reconciliation maintenance failed")

    def scan_due_retries(self) -> int:
        due = self.service.due_retry_steps()
        for item in due:
            self.service.promote_retry_wait(item["task_id"], item["step_id"])
        return len(due)

    def _reconcile_due(self) -> None:
        now = time.monotonic()
        for task_id in self.service.list_reconciliation_tasks():
            last = self._last_reconcile.get(task_id, 0.0)
            if now - last < self.reconcile_interval:
                continue
            self._last_reconcile[task_id] = now
            try:
                stats = self.reconcile_once(task_id)
            except Exception:
                logger.exception("reconcile task %s failed", task_id)
                continue
            if stats["succeeded"] or stats["failed"]:
                logger.info("reconciled task %s: %s", task_id, stats)

    def reconcile_once(self, task_id: str | None = None) -> dict[str, int]:
        """立即对账一个或全部待核对任务（供启动与测试调用）。"""
        task_ids = [task_id] if task_id else self.service.list_reconciliation_tasks()
        total = {"attempted": 0, "succeeded": 0, "failed": 0, "unknown": 0}
        for current in task_ids:
            stats = self.reconciliation.reconcile_task(current, self.service)
            for key in total:
                total[key] += stats.get(key, 0)
        return total
