"""批量生成模型资产的静态截图（Blender 离屏渲染，不写 DB）。

用法：
    python mcp_server/scripts/generate_model_thumbnails.py
    python mcp_server/scripts/generate_model_thumbnails.py --force --resolution 1024
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "mcp_server"))

from adapters.blender.client import BlenderClient, discover_blender_path  # noqa: E402
from assets.model_thumbnails import ensure_model_thumbnail, thumbnail_path  # noqa: E402
from assets.service import AssetService  # noqa: E402
from config import AppConfig  # noqa: E402
from observability.errors import AppError  # noqa: E402
from storage.db import init_database  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="生成模型资产静态截图")
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--resolution", type=int, default=1024)
    parser.add_argument("--force", action="store_true", help="已有截图也重新渲染")
    args = parser.parse_args()

    config = AppConfig.load()
    database = init_database(config)
    assets = AssetService(database, config.data_root, max_bytes=config.asset_max_bytes)
    blender_path = config.blender_path or discover_blender_path() or ""
    if not blender_path and not args.force:
        # 缓存命中时不需要 Blender；这里仍给出明确提示，便于排查。
        print("警告：未找到 Blender，仅已有缓存可用。")
    blender = BlenderClient(
        blender_path,
        Path(config.data_root) / "blender",
        timeout=config.blender_timeout,
        max_concurrency=config.blender_max_concurrency,
        keep_workdir=config.blender_keep_workdir,
    ) if blender_path else None

    items = assets.list_assets(asset_type="MODEL", limit=args.limit)["items"]
    ok = failed = skipped = 0
    for item in items:
        asset_id = str(item["asset_id"])
        target = thumbnail_path(config.data_root, asset_id)
        if target.is_file() and not args.force:
            skipped += 1
            continue
        if args.force and target.is_file():
            target.unlink()
        started = time.time()
        try:
            path = ensure_model_thumbnail(
                asset_service=assets,
                blender_client=blender,
                data_root=config.data_root,
                asset_id=asset_id,
                resolution=args.resolution,
            )
            ok += 1
            print(f"OK   {asset_id} {path.name} {time.time() - started:.1f}s")
        except AppError as exc:
            failed += 1
            print(f"FAIL {asset_id} {exc.code}: {exc.message}")
        except Exception as exc:  # noqa: BLE001 - 单资产失败不中断批次
            failed += 1
            print(f"FAIL {asset_id} {type(exc).__name__}: {exc}")
    print(f"完成：{ok} 生成，{skipped} 已缓存，{failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
