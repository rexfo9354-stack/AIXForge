"""把 ComfyUI output 目录里的新文件登记进资产库。

同一路径在大小和修改时间不变时不会重复读取。内容相同的文件由资产服务按 SHA-256 去重。
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from observability.errors import AppError

logger = logging.getLogger("aiuebridge.assets.comfy_ingest")

# 生成的模型经常超过普通上传上限，入库单独放宽。
INGEST_MAX_BYTES = 256 * 1024 * 1024

_ASSET_TYPES = {
    ".png": "TEXTURE",
    ".jpg": "TEXTURE",
    ".jpeg": "TEXTURE",
    ".exr": "TEXTURE",
    ".glb": "MODEL",
    ".mp4": "VIDEO",
    ".webm": "VIDEO",
    ".mov": "VIDEO",
    ".mkv": "VIDEO",
    ".mp3": "AUDIO",
    ".wav": "AUDIO",
    ".flac": "AUDIO",
    ".ogg": "AUDIO",
    ".m4a": "AUDIO",
    ".aac": "AUDIO",
}


def default_output_dir() -> Path | None:
    """优先使用 COMFYUI_OUTPUT_DIR，否则用仓库旁的 ComfyUI-master/output。"""
    raw = os.environ.get("COMFYUI_OUTPUT_DIR", "").strip()
    candidates: list[Path] = []
    if raw:
        candidates.append(Path(raw).expanduser())
    repo = Path(__file__).resolve().parents[2]
    candidates.append(repo.parent / "ComfyUI-master" / "output")
    for path in candidates:
        if path.is_dir():
            return path
    return None


class ComfyOutputIngestor:
    def __init__(self, assets: Any, output_dir: Path, state_path: Path) -> None:
        self.assets = assets
        self.output_dir = Path(output_dir)
        self.state_path = Path(state_path)
        self._lock = threading.Lock()

    def scan_once(self) -> dict[str, Any]:
        with self._lock:
            state = self._load_state()
            files = state.setdefault("files", {})
            imported: list[dict[str, str]] = []
            skipped = 0
            failed: list[dict[str, str]] = []
            if not self.output_dir.is_dir():
                return {"imported": imported, "skipped": skipped, "failed": failed}
            for path in sorted(self.output_dir.rglob("*")):
                if not path.is_file():
                    continue
                asset_type = _ASSET_TYPES.get(path.suffix.lower())
                if asset_type is None:
                    continue
                try:
                    stat = path.stat()
                except OSError as exc:
                    failed.append({"path": str(path), "error": str(exc)})
                    continue
                if stat.st_size <= 0:
                    continue
                signature = f"{stat.st_size}:{stat.st_mtime_ns}"
                key = str(path.resolve())
                if files.get(key) == signature:
                    skipped += 1
                    continue
                try:
                    data = path.read_bytes()
                    logical_name = path.stem.strip() or path.name
                    # 工作台 v1 任务产出已由 asset_register 步骤登记，且可能使用不同的
                    # asset_type（例如换背景登记为 IMAGE，而这里按后缀默认 TEXTURE）。
                    # import_bytes 只按 (logical_name, asset_type) 去重，会把同一张图
                    # 登记成两份，因此在自动入库前先按文件名核对资产库。
                    if self._already_registered(logical_name):
                        files[key] = signature
                        skipped += 1
                        continue
                    detail = self.assets.import_bytes(
                        filename=path.name,
                        data=data,
                        asset_type=asset_type,
                        logical_name=logical_name,
                        source="COMFYUI",
                        max_bytes=INGEST_MAX_BYTES,
                        metadata={
                            "filename": path.name,
                            "source_path": key,
                            "generated_at": datetime.fromtimestamp(
                                stat.st_mtime, timezone.utc
                            ).isoformat(),
                        },
                    )
                except AppError as exc:
                    failed.append({"path": key, "error": exc.message})
                    logger.warning("ComfyUI 产出未入库 %s: %s", path.name, exc.message)
                    continue
                except OSError as exc:
                    failed.append({"path": key, "error": str(exc)})
                    logger.warning("读取 ComfyUI 产出失败 %s: %s", path.name, exc)
                    continue
                files[key] = signature
                imported.append(
                    {
                        "path": key,
                        "asset_id": str(detail.get("asset_id") or ""),
                        "asset_type": asset_type,
                    }
                )
            self._save_state(state)
            if imported or failed:
                logger.info(
                    "ComfyUI 产出入库 %s 个，跳过 %s 个，失败 %s 个",
                    len(imported),
                    skipped,
                    len(failed),
                )
            return {"imported": imported, "skipped": skipped, "failed": failed}

    def _already_registered(self, logical_name: str) -> bool:
        """资产库里是否已有同名资产（不限 asset_type，避免跨类型重复登记）。"""
        try:
            result = self.assets.list_assets(query=logical_name, limit=10)
        except Exception:  # noqa: BLE001 - 查重失败不应阻断自动入库
            logger.warning("ComfyUI 产出查重失败，按未登记处理", exc_info=True)
            return False
        for item in result.get("items") or []:
            if str(item.get("logical_name") or "").strip() == logical_name:
                return True
        return False

    def _load_state(self) -> dict[str, Any]:
        if not self.state_path.is_file():
            return {"files": {}}
        try:
            loaded = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"files": {}}
        if not isinstance(loaded, dict) or not isinstance(loaded.get("files"), dict):
            return {"files": {}}
        return loaded

    def _save_state(self, state: dict[str, Any]) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.state_path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, self.state_path)
