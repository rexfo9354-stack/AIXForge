"""模型资产静态截图：Blender 离屏渲染 + 磁盘缓存。

只写缩略图文件，不写数据库、不提交 ComfyUI 生成任务。渲染失败时保留原占位符。
"""

from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Any

from PIL import Image

from observability.errors import AppError

_MODEL_FORMATS = frozenset({"GLB", "GLTF"})
_THUMB_SIZE = (512, 384)
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]+$")
_LOCK = threading.Lock()


def thumbnail_path(data_root: str | Path, asset_id: str) -> Path:
    """缩略图落盘位置：{data_root}/assets/thumbnails/{asset_id}.png。"""
    if not _SAFE_ID.fullmatch(str(asset_id)):
        raise AppError(400, "INVALID_ASSET_ID", "资产 ID 非法")
    return Path(data_root) / "assets" / "thumbnails" / f"{asset_id}.png"


def _finalize(rendered: Path, target: Path) -> None:
    """裁掉大面积黑底，居中缩放成统一尺寸的静态截图。"""
    with Image.open(rendered) as source:
        image = source.convert("RGB")
    mask = image.convert("L").point(lambda value: 255 if value > 24 else 0)
    bbox = mask.getbbox()
    if bbox:
        x0, y0, x1, y1 = bbox
        pad_x = max(12, int((x1 - x0) * 0.18))
        pad_y = max(12, int((y1 - y0) * 0.18))
        image = image.crop(
            (
                max(0, x0 - pad_x),
                max(0, y0 - pad_y),
                min(image.width, x1 + pad_x),
                min(image.height, y1 + pad_y),
            )
        )
    image.thumbnail(_THUMB_SIZE, Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", _THUMB_SIZE, (10, 12, 16))
    canvas.paste(
        image,
        ((_THUMB_SIZE[0] - image.width) // 2, (_THUMB_SIZE[1] - image.height) // 2),
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    canvas.save(temporary, format="PNG", optimize=True)
    os.replace(temporary, target)


def ensure_model_thumbnail(
    *,
    asset_service: Any,
    blender_client: Any,
    data_root: str | Path,
    asset_id: str,
    resolution: int = 1024,
) -> Path:
    """返回模型截图路径；缓存缺失时用 Blender 当前版本渲染一次。"""
    target = thumbnail_path(data_root, asset_id)
    if target.is_file():
        return target
    with _LOCK:
        if target.is_file():
            return target
        source, current = asset_service.current_import_file(asset_id)
        if str(current.get("format") or "").upper() not in _MODEL_FORMATS:
            raise AppError(415, "THUMBNAIL_NOT_SUPPORTED", "仅模型资产支持静态截图")
        if blender_client is None:
            raise AppError(503, "BLENDER_NOT_CONFIGURED", "Blender 未配置，无法生成模型截图")
        result = blender_client.run(
            op="preview",
            params={"source_path": str(source), "resolution": int(resolution)},
        )
        rendered = None
        for item in result.get("outputs") or []:
            candidate = Path(str(item.get("stored_path") or ""))
            if item.get("kind") == "PREVIEW" and candidate.is_file():
                rendered = candidate
                break
        if rendered is None:
            raise AppError(500, "THUMBNAIL_RENDER_FAILED", "Blender 未生成截图文件")
        try:
            _finalize(rendered, target)
        except Exception as exc:  # noqa: BLE001 - 渲染产物损坏不能影响页面
            raise AppError(500, "THUMBNAIL_SAVE_FAILED", f"截图处理失败: {exc}") from exc
    return target
