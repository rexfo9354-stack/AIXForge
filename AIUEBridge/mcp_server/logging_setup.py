"""统一日志初始化：控制台 + 轮转文件双输出。

- 幂等：重复调用不会重复挂 handler。
- 文件落在 ``{log_dir}/aiuebridge.log``，按大小轮转。
- 不影响第三方库自身日志行为，只配置 root 与 ``aiuebridge`` 命名空间。
- 每条日志自动带上 request_id / task_id / step_id（无上下文时输出 ``-``）。
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Iterator

_INITIALIZED = False
_LOG_FILE: Path | None = None

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
task_id_var: ContextVar[str] = ContextVar("task_id", default="-")
step_id_var: ContextVar[str] = ContextVar("step_id", default="-")

_FMT = (
    "%(asctime)s [%(levelname)s] [req=%(request_id)s task=%(task_id)s "
    "step=%(step_id)s] %(name)s: %(message)s"
)


class _ContextFilter(logging.Filter):
    """把 contextvars 注入日志记录，供 formatter 使用。"""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        record.task_id = task_id_var.get()
        record.step_id = step_id_var.get()
        return True


_CONTEXT_FILTER = _ContextFilter()


@contextmanager
def bind_log_context(
    *,
    request_id: str | None = None,
    task_id: str | None = None,
    step_id: str | None = None,
) -> Iterator[None]:
    """在当前上下文中绑定日志字段，退出时自动恢复。"""
    tokens: list[tuple[ContextVar[str], object]] = []
    for var, value in (
        (request_id_var, request_id),
        (task_id_var, task_id),
        (step_id_var, step_id),
    ):
        if value:
            tokens.append((var, var.set(str(value))))
    try:
        yield
    finally:
        for var, token in reversed(tokens):
            var.reset(token)  # type: ignore[arg-type]


def setup_logging(
    log_dir: str,
    *,
    level: str = "INFO",
    max_bytes: int = 10 * 1024 * 1024,
    backup_count: int = 5,
) -> Path:
    """初始化 root logger：控制台 + 轮转文件。返回日志文件路径。"""
    global _INITIALIZED, _LOG_FILE

    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)
    log_file = log_path / "aiuebridge.log"

    if _INITIALIZED:
        return _LOG_FILE or log_file

    resolved_level = getattr(logging, level.upper(), logging.INFO)
    formatter = logging.Formatter(_FMT)

    root = logging.getLogger()
    root.setLevel(resolved_level)

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    console.setLevel(resolved_level)
    console.addFilter(_CONTEXT_FILTER)

    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=max(1024, max_bytes),
        backupCount=max(1, backup_count),
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(resolved_level)
    file_handler.addFilter(_CONTEXT_FILTER)

    root.addHandler(console)
    root.addHandler(file_handler)

    logging.getLogger("aiuebridge").info(
        "日志初始化完成: file=%s level=%s max_bytes=%d backups=%d",
        log_file,
        level.upper(),
        max_bytes,
        backup_count,
    )

    _INITIALIZED = True
    _LOG_FILE = log_file
    return log_file


def current_log_file() -> Path | None:
    """返回当前日志文件路径（未初始化时为 None）。"""
    return _LOG_FILE
