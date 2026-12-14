"""任务执行幂等辅助：外部副作用 token 提取与重试退避。

本模块只放纯函数，不依赖 Service/Scheduler，避免循环引用。

约定 token 形如 ``prompt_id:abc`` / ``operation_id:op-1`` / ``sha256:<hex>``：
前缀让不同系统的 ID 不会互相碰撞；token 持久化在 ``task_steps.external_token``。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

# 按优先级排列：越靠前越像“真正的外部副作用标识”。
TOKEN_KEYS: tuple[tuple[str, str], ...] = (
    ("prompt_id", "prompt_id"),
    ("operation_id", "operation_id"),
    ("sha256", "sha256"),
    ("asset_id", "asset_id"),
    ("stored_path", "stored_path"),
)

MAX_DEPTH = 6


def token_for(kind: str, value: Any) -> str | None:
    """构造规范 token；空值返回 None。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return f"{kind}:{text}"


def split_token(token: str | None) -> tuple[str, str] | None:
    """拆开 token；格式非法返回 None。"""
    if not isinstance(token, str) or ":" not in token:
        return None
    kind, value = token.split(":", 1)
    if not kind or not value:
        return None
    return kind, value


def extract_external_token(output: Any, *, depth: int = 0) -> str | None:
    """从步骤输出中提取外部副作用 token。

    支持嵌套 dict/list（ComfyUI outputs、UE result 等），限制深度避免异常结构导致递归过深。
    dict 按 :data:`TOKEN_KEYS` 的顺序优先取值。
    """
    if depth > MAX_DEPTH:
        return None
    if isinstance(output, dict):
        for key, prefix in TOKEN_KEYS:
            token = token_for(prefix, output.get(key))
            if token is not None:
                return token
        for value in output.values():
            token = extract_external_token(value, depth=depth + 1)
            if token is not None:
                return token
        return None
    if isinstance(output, (list, tuple)):
        for value in output:
            token = extract_external_token(value, depth=depth + 1)
            if token is not None:
                return token
    return None


def retry_delay(attempts: int, *, base: float = 1.0, cap: float = 30.0) -> float:
    """与原有 threading.Timer 一致的指数退避：1,2,4,8,16,30...秒。"""
    return float(min(cap, base * (2 ** max(0, int(attempts) - 1))))


def due_at(attempts: int, *, now: datetime | None = None, cap: float = 30.0) -> str:
    """计算 RETRY_WAIT 的持久化到期时间（ISO8601 UTC）。"""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    target = current + timedelta(seconds=retry_delay(attempts, cap=cap))
    return target.isoformat()


__all__ = [
    "extract_external_token",
    "due_at",
    "retry_delay",
    "split_token",
    "token_for",
]
