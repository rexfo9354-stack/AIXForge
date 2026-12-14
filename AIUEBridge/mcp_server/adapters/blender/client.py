"""Blender 子进程客户端。

设计要点（与真实生产机约束绑定）：
- 一次任务一个 `blender --background` 进程，不常驻，避免显存/插件状态污染。
- 平台 Python 3.12 无法 import bpy（Blender 4.4 内置 3.11），只能子进程通信。
- 单槽信号量串行，防止并发覆盖同一 workdir 或抢磁盘 IO。
- 成功产物保留在 workdir 供下游 asset_register 读取；失败才清理临时目录。
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from adapters.blender import contract

logger = logging.getLogger("aiuebridge.adapters.blender.client")

_TASK_ID_RE = re.compile(r"[^0-9A-Za-z_.-]")

# 常见安装位置（Windows 为主，兼顾 Linux/macOS 开发机）
_BLENDER_GLOBS = (
    "C:/Program Files/Blender Foundation/Blender */blender.exe",
    "D:/Program Files/Blender Foundation/Blender */blender.exe",
    "/usr/bin/blender",
    "/usr/local/bin/blender",
    "/Applications/Blender.app/Contents/MacOS/Blender",
)


def discover_blender_path() -> str | None:
    """自动探测 Blender 可执行文件，多版本时取版本号最高者。"""
    import glob

    candidates: list[str] = []
    for pattern in _BLENDER_GLOBS:
        candidates.extend(glob.glob(pattern))
    if not candidates:
        return None

    def _version_key(path: str) -> tuple[int, int]:
        match = re.search(r"Blender[ _]?(\d+)\.(\d+)", path)
        return (int(match.group(1)), int(match.group(2))) if match else (0, 0)

    return sorted(candidates, key=_version_key)[-1]


# runner 协议： (argv, payload, workdir, timeout) -> (exit_code, stderr, result|None)
Runner = Callable[[list[str], dict[str, Any], Path, float], "tuple[int, str, dict[str, Any] | None]"]


class BlenderError(Exception):
    """Blender 侧可分类错误。"""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        partial_outputs_possible: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.partial_outputs_possible = partial_outputs_possible
        self.details = details or {}


class BlenderClient:
    def __init__(
        self,
        blender_path: str | Path,
        work_root: str | Path,
        *,
        script_path: str | Path | None = None,
        timeout: float = 900.0,
        max_concurrency: int = 1,
        runner: Runner | None = None,
        version_provider: Callable[[], str] | None = None,
        keep_workdir: bool = False,
    ) -> None:
        self.blender_path = str(blender_path or "")
        self.work_root = Path(work_root)
        self.script_path = Path(script_path) if script_path else (
            Path(__file__).resolve().parent / "scripts" / "bridge_task.py"
        )
        self.timeout = float(timeout)
        self.max_concurrency = max(1, int(max_concurrency))
        self._semaphore = threading.BoundedSemaphore(self.max_concurrency)
        self._runner = runner
        self._version_provider = version_provider
        self.keep_workdir = bool(keep_workdir)
        # 最近作业快照：业务 task_id -> 工作目录/阶段/状态，供进度查询
        self._jobs: dict[str, dict[str, Any]] = {}
        self._jobs_lock = threading.Lock()

    # ------------------------------------------------------------------ 目录
    def allocate_workdir(self, task_id: str | None) -> Path:
        safe = _TASK_ID_RE.sub("_", str(task_id or "manual")).strip("_") or "manual"
        return contract.ensure_inside(
            self.work_root, self.work_root / safe / uuid.uuid4().hex[:8]
        )

    # ------------------------------------------------------------------ 执行
    def run(
        self,
        *,
        op: str,
        task_id: str | None = None,
        workdir: str | Path | None = None,
        timeout: float | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        key = str(task_id) if task_id else None
        if key is not None:
            self._start_job(
                key,
                {
                    "op": op,
                    "task_id": key,
                    "workdir": None,
                    "started_at": time.time(),
                    "timeout_seconds": self.timeout if timeout is None else float(timeout),
                },
            )
        try:
            result = self._run_impl(
                op=op,
                task_id=task_id,
                workdir=workdir,
                timeout=timeout,
                params=params,
            )
        except BlenderError as exc:
            self._finish_job(key, "failed", error_code=exc.code)
            raise
        except Exception as exc:  # noqa: BLE001 - 先落进度状态再抛
            self._finish_job(key, "failed", error_code=type(exc).__name__)
            raise
        self._finish_job(
            key,
            "completed",
            outputs=result.get("outputs") if isinstance(result, dict) else None,
        )
        return result

    def _run_impl(
        self,
        *,
        op: str,
        task_id: str | None = None,
        workdir: str | Path | None = None,
        timeout: float | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        op = contract.validate_op(op)
        if self._runner is None and not Path(self.blender_path).is_file():
            raise BlenderError(
                "BLENDER_NOT_FOUND", f"未找到 Blender 可执行文件: {self.blender_path}"
            )

        work = Path(workdir) if workdir else self.allocate_workdir(task_id)
        try:
            work = contract.ensure_inside(self.work_root, work)
        except contract.ContractError as exc:
            raise BlenderError(exc.code, exc.message) from exc
        work.mkdir(parents=True, exist_ok=True)
        if task_id is not None:
            self._bind_job_workdir(str(task_id), work)

        effective_timeout = self.timeout if timeout is None else float(timeout)
        payload = {
            "op": op,
            "task_id": task_id,
            "params": dict(params or {}),
            "workdir": str(work),
        }

        try:
            with self._semaphore:
                exit_code, stderr, result = self._invoke(
                    payload, work, effective_timeout
                )
        except TimeoutError as exc:
            self._cleanup(work, force=True)
            raise BlenderError(
                "BLENDER_TIMEOUT",
                f"Blender 执行超时（{effective_timeout:.1f}s），结果可能已部分落盘",
                retryable=True,
                partial_outputs_possible=True,
                details={"workdir": str(work)},
            ) from exc
        except FileNotFoundError as exc:
            self._cleanup(work, force=True)
            raise BlenderError(
                "BLENDER_NOT_FOUND", f"无法启动 Blender: {exc}"
            ) from exc
        except OSError as exc:
            self._cleanup(work, force=True)
            raise BlenderError("BLENDER_SCRIPT_ERROR", f"Blender 启动失败: {exc}") from exc

        if exit_code != 0:
            detail = contract.truncate_stderr(stderr)
            self._cleanup(work, force=True)
            raise BlenderError(
                "BLENDER_SCRIPT_ERROR",
                detail or f"Blender 退出码 {exit_code}",
                details={"exit_code": exit_code, "workdir": str(work)},
            )

        if not isinstance(result, dict):
            self._cleanup(work, force=True)
            raise BlenderError(
                "OUTPUT_VALIDATION_FAILED",
                "Blender 未生成 result.json",
                details={"workdir": str(work)},
            )

        outputs = result.get("outputs")
        if not isinstance(outputs, list) or not outputs:
            self._cleanup(work, force=True)
            raise BlenderError(
                "OUTPUT_VALIDATION_FAILED",
                "Blender 未返回任何产物",
                details={"workdir": str(work)},
            )
        self._validate_outputs(outputs)

        result.setdefault("op", op)
        if task_id is not None:
            result.setdefault("task_id", task_id)
        result.setdefault("workdir", str(work))
        # 成功时保留 workdir：下游 asset_register 需要读取 staging 文件
        if self.keep_workdir:
            logger.debug("保留 Blender 工作目录: %s", work)
        return result

    # ------------------------------------------------------------------ 内部
    def _invoke(
        self, payload: dict[str, Any], work: Path, timeout: float
    ) -> tuple[int, str, dict[str, Any] | None]:
        task_file = work / "task.json"
        task_file.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        result_file = work / "result.json"
        if result_file.is_file():
            result_file.unlink()

        argv = self._build_argv(task_file)
        if self._runner is not None:
            return self._runner(argv, payload, work, timeout)

        try:
            proc = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                cwd=str(work),
            )
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(str(exc)) from exc

        result: dict[str, Any] | None = None
        if result_file.is_file():
            try:
                result = json.loads(result_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                result = None
        return proc.returncode, proc.stderr or "", result

    def _build_argv(self, task_file: Path) -> list[str]:
        return [
            self.blender_path,
            "--background",
            "--factory-startup",
            "--python",
            str(self.script_path),
            "--",
            str(task_file),
        ]

    def _validate_outputs(self, outputs: list[Any]) -> None:
        for item in outputs:
            if not isinstance(item, dict):
                raise BlenderError(
                    "OUTPUT_VALIDATION_FAILED", "产物条目格式非法"
                )
            stored = item.get("stored_path")
            if not isinstance(stored, str) or not stored:
                raise BlenderError(
                    "OUTPUT_VALIDATION_FAILED", "产物缺少 stored_path"
                )
            try:
                path = contract.ensure_inside(self.work_root, stored)
            except contract.ContractError as exc:
                raise BlenderError(
                    "OUTPUT_VALIDATION_FAILED", f"产物越出工作根目录: {stored}"
                ) from exc
            if not path.is_file():
                raise BlenderError(
                    "OUTPUT_VALIDATION_FAILED", f"产物文件不存在: {stored}"
                )

    def _cleanup(self, work: Path, *, force: bool = False) -> None:
        if self.keep_workdir and not force:
            return
        shutil.rmtree(work, ignore_errors=True)

    # ------------------------------------------------------------------ 进度
    def _start_job(self, key: str, record: dict[str, Any]) -> None:
        record.setdefault("state", "running")
        with self._jobs_lock:
            self._jobs[key] = record
            if len(self._jobs) > 200:
                ordered = sorted(
                    self._jobs.items(),
                    key=lambda item: float(
                        item[1].get("finished_at") or item[1].get("started_at") or 0.0
                    ),
                )
                for stale_key, _ in ordered[: len(self._jobs) - 200]:
                    self._jobs.pop(stale_key, None)

    def _bind_job_workdir(self, key: str, workdir: Path) -> None:
        with self._jobs_lock:
            job = self._jobs.get(key)
            if job is not None:
                job["workdir"] = str(workdir)

    def _finish_job(
        self,
        key: str | None,
        state: str,
        *,
        error_code: str | None = None,
        outputs: Any = None,
    ) -> None:
        if key is None:
            return
        with self._jobs_lock:
            job = self._jobs.get(key)
            if job is None:
                return
            job["state"] = state
            job["finished_at"] = time.time()
            if error_code:
                job["error_code"] = error_code
            if isinstance(outputs, list):
                job["outputs"] = [
                    {
                        "kind": item.get("kind"),
                        "filename": item.get("filename"),
                        "stored_path": item.get("stored_path"),
                    }
                    for item in outputs
                    if isinstance(item, dict)
                ]

    def job_progress(self, task_id: str) -> dict[str, Any] | None:
        """返回一次 Blender 作业的进度快照；没有作业记录则返回 None。"""
        if not task_id:
            return None
        with self._jobs_lock:
            job = dict(self._jobs.get(str(task_id)) or {})
        if not job:
            return None

        workdir = Path(job["workdir"]) if job.get("workdir") else None
        progress: dict[str, Any] = {}
        if workdir is not None:
            progress_path = workdir / "progress.json"
            if progress_path.is_file():
                try:
                    loaded = json.loads(progress_path.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        progress = loaded
                except (OSError, json.JSONDecodeError):
                    progress = {}

        outputs: list[dict[str, Any]] = []
        if workdir is not None:
            result_path = workdir / "result.json"
            if result_path.is_file():
                try:
                    result = json.loads(result_path.read_text(encoding="utf-8"))
                    raw_outputs = result.get("outputs") if isinstance(result, dict) else None
                    if isinstance(raw_outputs, list):
                        outputs = [
                            {
                                "kind": item.get("kind"),
                                "filename": item.get("filename"),
                                "stored_path": item.get("stored_path"),
                            }
                            for item in raw_outputs
                            if isinstance(item, dict)
                        ]
                except (OSError, json.JSONDecodeError):
                    outputs = []

        if not outputs and isinstance(job.get("outputs"), list):
            outputs = [
                {
                    "kind": item.get("kind"),
                    "filename": item.get("filename"),
                    "stored_path": item.get("stored_path"),
                }
                for item in job["outputs"]
                if isinstance(item, dict)
            ]

        state = str(job.get("state") or "running")
        percent = progress.get("percent")
        if state == "completed":
            percent = 100.0
        elif not isinstance(percent, (int, float)):
            percent = 0.0
        started_at = float(job.get("started_at") or time.time())
        ended_at = float(job.get("finished_at") or time.time())
        return {
            "backend": "blender",
            "task_id": job.get("task_id"),
            "op": job.get("op"),
            "state": state,
            "stage": progress.get("stage"),
            "message": progress.get("message"),
            "percent": round(max(0.0, min(100.0, float(percent))), 1),
            "elapsed_seconds": round(max(0.0, ended_at - started_at), 1),
            "timeout_seconds": job.get("timeout_seconds"),
            "workdir": job.get("workdir"),
            "outputs": outputs,
            "error_code": job.get("error_code"),
        }

    # ------------------------------------------------------------------ 探测
    def version(self) -> dict[str, Any]:
        text = self._read_version()
        parsed = contract.check_version(text)
        return {
            "ok": True,
            "version": "{}.{}.{}".format(*parsed),
            "supported": True,
            "raw": (text or "").strip()[:200],
        }

    def probe(self) -> dict[str, Any]:
        try:
            return self.version()
        except (BlenderError, contract.ContractError) as exc:
            return {"ok": False, "error_code": getattr(exc, "code", "BLENDER_NOT_FOUND"), "message": str(exc)}

    def _read_version(self) -> str:
        if self._version_provider is not None:
            return self._version_provider()
        if not Path(self.blender_path).is_file():
            raise BlenderError(
                "BLENDER_NOT_FOUND", f"未找到 Blender 可执行文件: {self.blender_path}"
            )
        try:
            proc = subprocess.run(
                [self.blender_path, "--version"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise BlenderError("BLENDER_NOT_FOUND", f"Blender 版本探测失败: {exc}") from exc
        return proc.stdout or proc.stderr or ""


__all__ = ["BlenderClient", "BlenderError", "discover_blender_path"]
