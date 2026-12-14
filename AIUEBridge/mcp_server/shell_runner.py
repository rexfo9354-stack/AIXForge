"""本地 Shell 命令执行（Windows cmd / Unix sh）。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any, Iterable

_MAX_OUTPUT_CHARS = 16_000

# 禁止管道/重定向/命令拼接等元字符（R-02 参数校验）
_BLOCKED_CHARS = ("&", "|", ";", "<", ">", "`", "\r", "\n")

_EXECUTABLE_SUFFIXES = (".exe", ".bat", ".cmd", ".com", ".ps1")


def _normalize_executable(token: str) -> str:
    """归一化命令首 token：去引号、去路径、小写、去常见扩展名。"""
    name = token.strip().strip('"').strip("'").replace("/", "\\").rsplit("\\", 1)[-1].lower()
    for suffix in _EXECUTABLE_SUFFIXES:
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def parse_allow_commands(raw: str | Iterable[str] | None) -> set[str]:
    """解析 SHELL_ALLOW_COMMANDS（逗号分隔或可迭代）为归一化可执行名集合。"""
    if raw is None:
        return set()
    parts = raw.split(",") if isinstance(raw, str) else list(raw)
    return {_normalize_executable(p) for p in parts if p.strip()}


def validate_shell_command(command: str, allowed: set[str]) -> str | None:
    """返回 None 表示允许执行，否则返回拒绝原因。"""
    for ch in _BLOCKED_CHARS:
        if ch in command:
            return f"命令包含被禁止的字符 {ch!r}（禁止管道/重定向/拼接）"
    exe = _normalize_executable(command.split(None, 1)[0])
    if not exe:
        return "无法识别的命令"
    if not allowed:
        return "未配置 SHELL_ALLOW_COMMANDS 白名单，已拒绝执行"
    if exe not in allowed:
        return f"命令 '{exe}' 不在 SHELL_ALLOW_COMMANDS 白名单内"
    return None


def run_shell_command(
    command: str,
    cwd: str | Path,
    timeout: float,
    allowed_commands: set[str] | None = None,
) -> dict[str, Any]:
    command = command.strip()
    if not command:
        return {"ok": False, "error": "命令不能为空"}

    reject_reason = validate_shell_command(command, allowed_commands or set())
    if reject_reason:
        return {"ok": False, "command": command, "error": reject_reason}

    workdir = Path(cwd).resolve()
    if not workdir.is_dir():
        return {"ok": False, "error": f"工作目录不存在: {workdir}"}

    try:
        if sys.platform == "win32":
            completed = subprocess.run(
                ["cmd.exe", "/c", command],
                cwd=str(workdir),
                capture_output=True,
                text=True,
                timeout=timeout,
                encoding="utf-8",
                errors="replace",
            )
        else:
            completed = subprocess.run(
                command,
                shell=True,
                cwd=str(workdir),
                capture_output=True,
                text=True,
                timeout=timeout,
                encoding="utf-8",
                errors="replace",
            )
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "command": command,
            "error": f"命令超时（>{timeout}s）",
            "exit_code": -1,
        }
    except OSError as exc:
        return {"ok": False, "command": command, "error": str(exc), "exit_code": -1}

    stdout = (completed.stdout or "")[-_MAX_OUTPUT_CHARS:]
    stderr = (completed.stderr or "")[-_MAX_OUTPUT_CHARS:]

    return {
        "ok": completed.returncode == 0,
        "command": command,
        "exit_code": completed.returncode,
        "stdout": stdout,
        "stderr": stderr,
        "cwd": str(workdir),
    }
