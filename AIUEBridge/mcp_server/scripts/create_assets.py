#!/usr/bin/env python3
"""
通过 AIUEBridge 在 UE 编辑器中创建并配置资产。

用法:
  cd mcp_server
  python scripts/create_assets.py --sample          # 创建截图同类示例资产
  python scripts/create_assets.py --game-framework  # 一键创建并配置 BP_GameMode2/BP_Pawn/BP_PlayerController
  python scripts/create_assets.py --camera-config   # Phase A：项目默认 GM + BP_Pawn Input 引用 + 移除 Look←Mouse2D
  python scripts/create_assets.py --recipe sample_project_assets.json
  python scripts/create_assets.py --blueprint BP_Enemy --parent Actor --path /Game/Characters
  python scripts/create_assets.py --input-action LookAction --value-type Axis2D
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# 允许从 mcp_server 根目录导入
_MCP_ROOT = Path(__file__).resolve().parent.parent
if str(_MCP_ROOT) not in sys.path:
    sys.path.insert(0, str(_MCP_ROOT))

from asset_factory import (  # noqa: E402
    AssetFactory,
    AssetFactoryError,
    setup_camera_interaction_config,
    setup_game_mode_framework,
    setup_sample_project_assets,
)


def _print_results(results: list) -> None:
    for item in results:
        status = "OK" if item.success else "FAIL"
        print(f"[{status}] {item.tool}")
        if item.message:
            print(f"       {item.message}")
        if item.data:
            summary = {k: item.data[k] for k in ("name", "path", "mapping_count", "parent_class") if k in item.data}
            if summary:
                print(f"       {json.dumps(summary, ensure_ascii=False)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="AIUEBridge 资产创建脚本")
    parser.add_argument("--url", default=None, help="UE 插件地址，默认读 UE_BRIDGE_URL 或 http://127.0.0.1:8765")
    parser.add_argument("--sample", action="store_true", help="创建示例项目资产（蓝图 + Input + IMC）")
    parser.add_argument(
        "--game-framework",
        action="store_true",
        help="一键创建并配置 BP_GameMode2 / BP_Pawn / BP_PlayerController",
    )
    parser.add_argument(
        "--camera-config",
        action="store_true",
        help="Phase A：设置项目默认 GameMode、BP_Pawn Input 引用，并移除 LookAction←Mouse2D",
    )
    parser.add_argument("--recipe", metavar="FILE", help="执行 recipes/ 下的 JSON 配方")
    parser.add_argument("--blueprint", metavar="NAME", help="创建单个蓝图")
    parser.add_argument("--parent", default="Actor", help="蓝图父类，配合 --blueprint")
    parser.add_argument("--path", default="/Game", help="资产目录")
    parser.add_argument("--input-action", metavar="NAME", help="创建 Input Action")
    parser.add_argument("--value-type", default="Boolean", help="Input Action 类型: Boolean/Axis1D/Axis2D/Axis3D")
    parser.add_argument("--input-mapping", metavar="NAME", help="创建 Input Mapping Context")
    args = parser.parse_args()

    from ue_bridge_client import UEBridgeClient

    client = UEBridgeClient(base_url=args.url) if args.url else UEBridgeClient()
    factory = AssetFactory(client)

    try:
        factory.ensure_connected()
    except AssetFactoryError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1

    try:
        if args.sample:
            results = setup_sample_project_assets(factory, blueprint_path=args.path, input_path=f"{args.path.rstrip('/')}/Input" if args.path != "/Game" else "/Game/Input")
        elif args.game_framework:
            results = setup_game_mode_framework(factory, path=args.path)
        elif args.camera_config:
            results = setup_camera_interaction_config(factory, path=args.path)
        elif args.recipe:
            results = factory.run_recipe_file(args.recipe)
        elif args.blueprint:
            results = [factory.create_blueprint(args.blueprint, args.path, args.parent)]
        elif args.input_action:
            input_path = f"{args.path.rstrip('/')}/Input" if not args.path.endswith("Input") else args.path
            results = [factory.create_input_action(args.input_action, input_path, args.value_type)]
        elif args.input_mapping:
            input_path = f"{args.path.rstrip('/')}/Input" if not args.path.endswith("Input") else args.path
            results = [factory.create_input_mapping(args.input_mapping, input_path)]
        else:
            parser.print_help()
            return 0
    except AssetFactoryError as exc:
        print(f"失败: {exc}", file=sys.stderr)
        if exc.raw:
            print(json.dumps(exc.raw, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1

    _print_results(results)
    print(f"\n完成，共 {len(results)} 步。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
