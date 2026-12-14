"""系统资源采集：CPU/内存/磁盘（psutil）+ GPU（nvidia-smi，缺失时降级为 null）。

单工作站资源约束是产品核心卖点；本模块只做只读采集，任何采集失败
都不抛出异常，对应字段降级为 null 并在 available 标记中体现。
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import psutil

_MB = 1024 * 1024
_GB = 1024 * 1024 * 1024


def _float(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def collect_gpu() -> dict[str, Any] | None:
    """通过 nvidia-smi 读取首块 GPU；不可用/异常时返回 None。"""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        proc = subprocess.run(
            [
                exe,
                "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except Exception:
        return None
    if proc.returncode != 0:
        return None
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    if not lines:
        return None
    parts = [part.strip() for part in lines[0].split(",")]
    if len(parts) < 5:
        return None
    used = _float(parts[2])
    total = _float(parts[3])
    return {
        "name": parts[0],
        "utilization_percent": _float(parts[1]),
        "memory_used_mb": used,
        "memory_total_mb": total,
        "memory_used_percent": (
            round(used / total * 100, 1) if used is not None and total else None
        ),
        "temperature_c": _float(parts[4]),
    }


def collect_resources(data_root: str | Path) -> dict[str, Any]:
    """汇总 CPU/内存/磁盘（data_root 所在盘）与 GPU 快照。"""
    root = Path(data_root)
    anchor = root if root.exists() else root.anchor or "C:\\"
    cpu_percent = psutil.cpu_percent(interval=0.1)
    mem = psutil.virtual_memory()
    try:
        disk = psutil.disk_usage(str(anchor))
        disk_info: dict[str, Any] = {
            "path": str(anchor),
            "total_gb": round(disk.total / _GB, 1),
            "free_gb": round(disk.free / _GB, 1),
            "used_percent": disk.percent,
        }
    except Exception:
        disk_info = {"path": str(anchor), "total_gb": None, "free_gb": None, "used_percent": None}
    gpu = collect_gpu()
    return {
        "cpu_percent": cpu_percent,
        "cpu_count": psutil.cpu_count(logical=True),
        "memory": {
            "total_mb": round(mem.total / _MB, 1),
            "used_mb": round(mem.used / _MB, 1),
            "used_percent": mem.percent,
        },
        "disk": disk_info,
        "gpu": gpu,
        "gpu_available": gpu is not None,
    }


__all__ = ["collect_gpu", "collect_resources"]
