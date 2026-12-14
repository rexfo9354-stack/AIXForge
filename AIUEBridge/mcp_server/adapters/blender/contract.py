"""Blender 桥接纯契约层。

本模块**禁止 import bpy / subprocess**，只放可在平台 Python 3.12 中直接单测的纯函数：
参数归一、LOD 预算、UE FBX 预设、命名、路径防护、渲染引擎决策、版本解析。

Blender 侧脚本（scripts/bridge_task.py）与平台侧客户端（client.py）都只调用本模块，
保证「Blender 内外行为一致」且逻辑可测。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable, Sequence

# 允许的原子 op（与 executor.STEP_TYPES 一一对应）
OPS: frozenset[str] = frozenset({"import", "uv", "lod", "optimize", "preview", "export"})

# 支持的 Blender 版本区间（含端点）
SUPPORTED_VERSION_RANGE: tuple[tuple[int, int], tuple[int, int]] = ((4, 2), (4, 4))

DEFAULT_LOD_TRI_BUDGET: tuple[int, ...] = (8000, 3000, 1200)
MAX_TRI_BUDGET = 200_000
MIN_TRI_BUDGET = 64

# 导出格式 → 扩展名
EXPORT_FORMATS: dict[str, str] = {"fbx": "fbx", "glb": "glb", "obj": "obj"}

_VERSION_RE = re.compile(r"Blender\s+(\d+)\.(\d+)(?:\.(\d+))?")
_ILLEGAL_NAME_RE = re.compile(r"[^0-9A-Za-z_\-\u4e00-\u9fff]")


class ContractError(Exception):
    """契约校验失败（Blender 内外统一异常类型）。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------------------------------------------------------------- 参数归一
def validate_op(op: Any) -> str:
    """校验并归一 op 名。"""
    value = str(op or "").strip().lower()
    if value not in OPS:
        raise ContractError("INVALID_OP", f"不支持的 Blender op: {op!r}")
    return value


def resolve_tri_budget(
    budget: Any = None,
    *,
    max_total: int = MAX_TRI_BUDGET,
) -> list[int]:
    """归一 LOD 三角面预算。

    规则：非空整数数组、每档 ≥ MIN_TRI_BUDGET、严格递减、首档 ≤ max_total。
    """
    if budget is None:
        return list(DEFAULT_LOD_TRI_BUDGET)
    if isinstance(budget, bool):
        raise ContractError("VALIDATION_ERROR", "tri_budget 不能是布尔值")
    if isinstance(budget, int):
        budget = [budget]
    if not isinstance(budget, (list, tuple)) or not budget:
        raise ContractError("VALIDATION_ERROR", "tri_budget 必须是非空整数数组")

    values: list[int] = []
    for item in budget:
        if isinstance(item, bool) or not isinstance(item, int):
            raise ContractError("VALIDATION_ERROR", f"tri_budget 含非整数项: {item!r}")
        values.append(item)

    if any(value < MIN_TRI_BUDGET for value in values):
        raise ContractError(
            "VALIDATION_ERROR", f"tri_budget 每档必须 ≥ {MIN_TRI_BUDGET}"
        )
    if any(left <= right for left, right in zip(values, values[1:])):
        raise ContractError("VALIDATION_ERROR", "tri_budget 必须严格递减")
    if values[0] > max_total:
        raise ContractError(
            "VALIDATION_ERROR", f"tri_budget 首档不得超过 {max_total}"
        )
    return values


# ---------------------------------------------------------------------- 版本
def parse_blender_version(text: str | None) -> tuple[int, int, int] | None:
    """从 `blender --version` 输出解析版本号。"""
    if not isinstance(text, str):
        return None
    match = _VERSION_RE.search(text)
    if match is None:
        return None
    major, minor, patch = match.group(1), match.group(2), match.group(3)
    return int(major), int(minor), int(patch or 0)


def check_version(text: str | None) -> tuple[int, int, int]:
    """校验版本是否落在支持区间，返回解析结果。"""
    parsed = parse_blender_version(text)
    if parsed is None:
        raise ContractError(
            "BLENDER_VERSION_UNSUPPORTED", "无法解析 Blender 版本输出"
        )
    low, high = SUPPORTED_VERSION_RANGE
    if not (low <= parsed[:2] <= high):
        raise ContractError(
            "BLENDER_VERSION_UNSUPPORTED",
            f"仅支持 Blender {low[0]}.{low[1]}-{high[0]}.{high[1]}，当前 {parsed[0]}.{parsed[1]}",
        )
    return parsed


def is_supported_version(text: str | None) -> bool:
    try:
        check_version(text)
    except ContractError:
        return False
    return True


# ---------------------------------------------------------------------- UE 导出预设
def ue_fbx_kwargs(version: str | None = None) -> dict[str, Any]:
    """返回导入 UE 的固定 FBX 导出参数。

    轴向/单位一旦放开给调用方，就会产生“模型在 UE 里躺倒/缩小 100 倍”的返工，
    因此这里写死为 UE 约定：-Y 前向、Z 向上、厘米、缩放 1.0。
    """
    # version 仅用于未来分版本微调，当前 4.2-4.4 使用同一组参数
    _ = parse_blender_version(version) if version else None
    return {
        "axis_forward": "-Y",
        "axis_up": "Z",
        "apply_scale_options": "FBX_SCALE_ALL",
        "global_scale": 100.0,
        "mesh_smooth_type": "FACE",
        "use_mesh_modifiers": True,
        "bake_space_transform": True,
    }


# ---------------------------------------------------------------------- 命名 / 路径
def lod_filename(name: str, level: int, fmt: str = "fbx") -> str:
    """生成 `{name}_LOD{n}.{ext}`，并清洗非法字符。"""
    if isinstance(level, bool) or not isinstance(level, int) or level < 0:
        raise ContractError("VALIDATION_ERROR", f"LOD 层级非法: {level!r}")
    ext = EXPORT_FORMATS.get(str(fmt or "fbx").strip().lower())
    if ext is None:
        raise ContractError("VALIDATION_ERROR", f"不支持的导出格式: {fmt!r}")
    clean = _ILLEGAL_NAME_RE.sub("_", str(name or "")).strip("_")
    return f"{clean or 'model'}_LOD{level}.{ext}"


def scene_filename(name: str) -> str:
    """生成清洗后的 `.blend` 场景文件名。"""
    clean = _ILLEGAL_NAME_RE.sub("_", str(name or "")).strip("_")
    return f"{clean or 'scene'}.blend"


def ensure_inside(root: str | Path, candidate: str | Path) -> Path:
    """确保 candidate 落在 root 内，防目录穿越。"""
    root_path = Path(root).expanduser().resolve()
    raw = Path(candidate).expanduser()
    target = (raw if raw.is_absolute() else root_path / raw).resolve()
    if target != root_path and root_path not in target.parents:
        raise ContractError(
            "ASSET_INVALID", f"路径越出工作目录: {target}"
        )
    return target


# ---------------------------------------------------------------------- 渲染引擎决策
def pick_render_engine(
    *,
    free_vram_mb: int | float | None = None,
    enabled: bool = False,
    min_free_mb: int = 2048,
) -> tuple[str, bool]:
    """决定预览渲染引擎，返回 (engine, degraded)。

    真实生产机上 UE/ComfyUI 常驻，显存不足时必须降级而不是失败。
    """
    if not enabled:
        return "EEVEE_CPU", False
    if free_vram_mb is None:
        return "EEVEE_CPU", True
    if float(free_vram_mb) < float(min_free_mb):
        return "EEVEE_CPU", True
    return "CYCLES_GPU", False


# ---------------------------------------------------------------------- 产物 / 清单
def truncate_stderr(text: str | None, limit: int = 4096) -> str:
    """截断 stderr，避免把整个 Blender 日志塞进任务记录。"""
    value = text or ""
    return value[: max(0, int(limit))]


def build_manifest(
    *,
    op: str,
    task_id: str | None,
    outputs: Sequence[dict[str, Any]],
    engine: dict[str, Any] | None = None,
    source: str | None = None,
) -> dict[str, Any]:
    """构建产物清单（与资产入库/UE 导入契约对齐）。"""
    return {
        "op": op,
        "task_id": task_id,
        "source": source,
        "engine": dict(engine or {}),
        "outputs": [dict(item) for item in outputs if isinstance(item, dict)],
    }


__all__: Iterable[str] = (
    "ContractError",
    "OPS",
    "SUPPORTED_VERSION_RANGE",
    "DEFAULT_LOD_TRI_BUDGET",
    "MAX_TRI_BUDGET",
    "MIN_TRI_BUDGET",
    "EXPORT_FORMATS",
    "validate_op",
    "resolve_tri_budget",
    "parse_blender_version",
    "check_version",
    "is_supported_version",
    "ue_fbx_kwargs",
    "lod_filename",
    "scene_filename",
    "ensure_inside",
    "pick_render_engine",
    "truncate_stderr",
    "build_manifest",
)
