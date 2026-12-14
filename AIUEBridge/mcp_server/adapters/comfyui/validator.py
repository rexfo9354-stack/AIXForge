"""ComfyUI 输出校验：非空、可解码、格式/尺寸/大小合规。"""

from __future__ import annotations

from typing import Any

from assets.validator import AssetValidationError, validate_asset_bytes
from observability.errors import AppError


def validate_output(
    filename: str,
    data: bytes,
    *,
    max_bytes: int,
    limits: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """校验单个输出文件；失败统一抛 `OUTPUT_VALIDATION_FAILED`。"""
    limits = limits or {}
    try:
        meta = validate_asset_bytes(filename, data, max_bytes=max_bytes)
    except AssetValidationError as exc:
        raise AppError(
            422,
            "OUTPUT_VALIDATION_FAILED",
            f"输出文件校验失败: {exc.message}",
            details={
                "filename": filename,
                "reason": exc.error_code,
                **(exc.details or {}),
            },
        ) from exc

    allowed_formats = limits.get("formats")
    if isinstance(allowed_formats, (list, tuple)) and allowed_formats:
        allowed = {str(item).upper() for item in allowed_formats}
        if meta["format"] not in allowed:
            raise AppError(
                422,
                "OUTPUT_VALIDATION_FAILED",
                f"输出格式 {meta['format']} 不在允许范围 {sorted(allowed)}",
                details={"filename": filename, "format": meta["format"]},
            )

    max_width = limits.get("max_width")
    max_height = limits.get("max_height")
    if isinstance(max_width, (int, float)) and meta["width"] > int(max_width):
        raise AppError(
            422,
            "OUTPUT_VALIDATION_FAILED",
            f"输出宽度 {meta['width']} 超过上限 {max_width}",
            details={"filename": filename, "width": meta["width"], "max_width": max_width},
        )
    if isinstance(max_height, (int, float)) and meta["height"] > int(max_height):
        raise AppError(
            422,
            "OUTPUT_VALIDATION_FAILED",
            f"输出高度 {meta['height']} 超过上限 {max_height}",
            details={"filename": filename, "height": meta["height"], "max_height": max_height},
        )
    return meta


__all__ = ["validate_output"]
