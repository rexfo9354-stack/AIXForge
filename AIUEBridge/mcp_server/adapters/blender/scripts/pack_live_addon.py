"""打包 Blender 实时桥插件。

产物（`adapters/blender/dist/`）：
- `blender_live_addon.py`：单文件传统插件，4.2–5.x 均可 Install from Disk
- `live_addon.zip`：4.2+ 扩展包（zip 根目录含 blender_manifest.toml）

用法：
  python adapters/blender/scripts/pack_live_addon.py
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

ADDON_DIR = Path(__file__).resolve().parents[1] / "live_addon"
DIST_DIR = Path(__file__).resolve().parents[1] / "dist"


def main() -> int:
    source = ADDON_DIR / "__init__.py"
    manifest = ADDON_DIR / "blender_manifest.toml"
    if not source.is_file() or not manifest.is_file():
        raise SystemExit(f"插件源文件缺失: {ADDON_DIR}")

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    single = DIST_DIR / "blender_live_addon.py"
    shutil.copy2(source, single)

    archive = DIST_DIR / "live_addon.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.write(source, "__init__.py")
        bundle.write(manifest, "blender_manifest.toml")

    print(f"传统插件: {single}")
    print(f"扩展包  : {archive}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
