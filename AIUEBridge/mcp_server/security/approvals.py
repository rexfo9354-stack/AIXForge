"""高风险工具的显式确认。"""

from __future__ import annotations

from typing import Any


def restore_overwrite_message(tool: str, params: dict[str, Any] | None) -> str | None:
    """未确认的蓝图恢复会覆盖包文件。返回拒绝原因；允许执行时返回 None。"""
    if tool != "restore_blueprint_graph":
        return None
    if (params or {}).get("confirm") is True:
        return None
    return "restore_blueprint_graph 会覆盖目标 .uasset/.umap，必须显式传入 confirm=true"


def restore_blocked(tool: str, params: dict[str, Any] | None) -> dict[str, Any] | None:
    message = restore_overwrite_message(tool, params)
    if message is None:
        return None
    return {
        "success": False,
        "error_code": "OVERWRITE_NOT_CONFIRMED",
        "message": message,
    }
