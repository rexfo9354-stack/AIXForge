"""路径与文件写入安全辅助。"""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

from observability.errors import AppError

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_WINDOWS = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def safe_filename(name: str, *, fallback: str = "file", max_length: int = 120) -> str:
    """提取安全文件名，拒绝路径穿越与 Windows 保留名。"""
    base = Path(str(name).replace("\\", "/")).name
    base = _INVALID_CHARS.sub("_", base).strip(" .")
    if not base:
        base = fallback
    stem, suffix = os.path.splitext(base)
    if stem.upper() in _RESERVED_WINDOWS:
        stem = f"_{stem}"
    if len(stem) > max_length:
        stem = stem[:max_length]
    if len(suffix) > 16:
        suffix = suffix[:16]
    return f"{stem}{suffix}"


def ensure_within(root: Path, target: Path) -> Path:
    """确保 target 位于 root 之内，否则抛出 PATH_NOT_ALLOWED。"""
    root_resolved = root.resolve()
    target_resolved = target.resolve()
    try:
        target_resolved.relative_to(root_resolved)
    except ValueError as exc:
        raise AppError(403, "PATH_NOT_ALLOWED", f"路径越界: {target}") from exc
    return target_resolved


def write_bytes_atomic(path: Path, data: bytes) -> None:
    """先写临时文件再原子替换，避免半截文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
