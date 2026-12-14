"""从 ComfyUI history 条目中提取输出文件描述。"""

from __future__ import annotations

from typing import Any

# ComfyUI 输出节点里的文件列表键：图片、3D 模型、视频、GIF、音频。
_FILE_KEYS = ("images", "3d", "gifs", "videos", "audio")


def extract_output_files(
    entry: dict[str, Any],
    *,
    node_ids: tuple[str, ...] | list[str] | None = None,
) -> list[dict[str, str]]:
    """提取 `outputs.*` 中的文件，可按输出节点过滤。

    图生 3D 的输出在 `3d` 键下（GLB），旧代码只读 `images`，
    会把成功的 3D 任务误判为“未返回任何输出文件”。
    """
    outputs = entry.get("outputs") if isinstance(entry, dict) else None
    if not isinstance(outputs, dict):
        return []
    allowed = {str(item) for item in node_ids} if node_ids else None
    items: list[dict[str, str]] = []
    for node_id, node_output in outputs.items():
        if allowed is not None and str(node_id) not in allowed:
            continue
        if not isinstance(node_output, dict):
            continue
        for key in _FILE_KEYS:
            values = node_output.get(key)
            if not isinstance(values, list):
                continue
            for item in values:
                if not isinstance(item, dict):
                    continue
                filename = str(item.get("filename") or "").strip()
                if not filename:
                    continue
                items.append(
                    {
                        "node_id": str(node_id),
                        "filename": filename,
                        "subfolder": str(item.get("subfolder") or ""),
                        "type": str(item.get("type") or "output"),
                        "kind": key,
                    }
                )
    return items


def extract_output_images(
    entry: dict[str, Any],
    *,
    node_ids: tuple[str, ...] | list[str] | None = None,
) -> list[dict[str, str]]:
    """兼容旧调用：只返回图片类输出。"""
    return [item for item in extract_output_files(entry, node_ids=node_ids) if item["kind"] == "images"]


__all__ = ["extract_output_files", "extract_output_images"]
