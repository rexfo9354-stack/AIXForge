"""AIUEBridge 资产创建工厂 — 封装 UE Tool 调用，用于脚本化创建与配置资产。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ue_bridge_client import UEBridgeClient

RECIPES_DIR = Path(__file__).parent / "recipes"


class AssetFactoryError(RuntimeError):
    """Tool 执行失败时抛出。"""

    def __init__(self, tool: str, message: str, raw: dict[str, Any] | None = None):
        self.tool = tool
        self.raw = raw or {}
        super().__init__(f"[{tool}] {message}")


@dataclass
class StepResult:
    tool: str
    params: dict[str, Any]
    success: bool
    data: dict[str, Any] = field(default_factory=dict)
    message: str = ""


class AssetFactory:
    """通过 HTTP 调用 UE 编辑器内的 AIUEBridge Tool 创建并配置资产。"""

    def __init__(self, client: UEBridgeClient | None = None):
        self.client = client or UEBridgeClient()

    def ensure_connected(self) -> None:
        if not self.client.is_available():
            raise AssetFactoryError(
                "health",
                f"无法连接 UE 插件 ({self.client.base_url})，请确认编辑器已启动且 HTTP 服务在运行",
            )

    def execute(self, tool: str, params: dict[str, Any] | None = None) -> StepResult:
        raw = self.client.execute(tool, params or {})
        success = bool(raw.get("success"))
        result = StepResult(
            tool=tool,
            params=params or {},
            success=success,
            data=raw.get("data") if isinstance(raw.get("data"), dict) else {},
            message=str(raw.get("message", "")),
        )
        if not success:
            raise AssetFactoryError(tool, result.message or "未知错误", raw)
        return result

    # ------------------------------------------------------------------ Blueprint
    def create_blueprint(
        self,
        name: str,
        path: str = "/Game",
        parent_class: str = "Actor",
    ) -> StepResult:
        return self.execute(
            "create_blueprint",
            {"name": name, "path": path, "parent_class": parent_class},
        )

    def read_blueprint(self, asset_path: str) -> StepResult:
        return self.execute("read_blueprint", {"asset_path": asset_path})

    def add_component(
        self,
        asset_path: str,
        component_class: str,
        component_name: str,
    ) -> StepResult:
        return self.execute(
            "add_component",
            {
                "asset_path": asset_path,
                "component_class": component_class,
                "component_name": component_name,
            },
        )

    def add_variable(
        self,
        asset_path: str,
        var_name: str,
        var_type: str = "bool",
    ) -> StepResult:
        return self.execute(
            "add_variable",
            {"asset_path": asset_path, "var_name": var_name, "var_type": var_type},
        )

    def add_function(self, asset_path: str, function_name: str) -> StepResult:
        return self.execute(
            "add_function",
            {"asset_path": asset_path, "function_name": function_name},
        )

    def compile_blueprint(self, asset_path: str) -> StepResult:
        return self.execute("compile_blueprint", {"asset_path": asset_path})

    def refresh_blueprint_nodes(self, asset_path: str) -> StepResult:
        return self.execute("refresh_blueprint_nodes", {"asset_path": asset_path})

    def backup_blueprint_graph(self, asset_path: str) -> StepResult:
        return self.execute("backup_blueprint_graph", {"asset_path": asset_path})

    def restore_blueprint_graph(
        self, backup_dir: str, asset_path: str | None = None, *, confirm: bool = False
    ) -> StepResult:
        params: dict[str, Any] = {"backup_dir": backup_dir, "confirm": confirm}
        if asset_path:
            params["asset_path"] = asset_path
        return self.execute("restore_blueprint_graph", params)

    def add_graph_node(self, asset_path: str, node_type: str, **kwargs: Any) -> StepResult:
        params: dict[str, Any] = {"asset_path": asset_path, "node_type": node_type}
        params.update({k: v for k, v in kwargs.items() if v is not None})
        return self.execute("add_graph_node", params)

    def connect_pins(
        self,
        asset_path: str,
        from_node: str,
        from_pin: str,
        to_node: str,
        to_pin: str,
        **kwargs: Any,
    ) -> StepResult:
        params: dict[str, Any] = {
            "asset_path": asset_path,
            "from_node": from_node,
            "from_pin": from_pin,
            "to_node": to_node,
            "to_pin": to_pin,
        }
        params.update({k: v for k, v in kwargs.items() if v is not None})
        return self.execute("connect_pins", params)

    def fix_broken_graph_nodes(self, asset_path: str) -> StepResult:
        return self.execute("fix_broken_graph_nodes", {"asset_path": asset_path})

    def configure_game_mode(
        self,
        asset_path: str,
        *,
        default_pawn_class: str | None = None,
        player_controller_class: str | None = None,
        replay_spectator_player_controller_class: str | None = None,
        game_state_class: str | None = None,
        player_state_class: str | None = None,
        hud_class: str | None = None,
        spectator_class: str | None = None,
        game_session_class: str | None = None,
        server_stat_replicator_class: str | None = None,
    ) -> StepResult:
        params: dict[str, Any] = {"asset_path": asset_path}
        optional = {
            "default_pawn_class": default_pawn_class,
            "player_controller_class": player_controller_class,
            "replay_spectator_player_controller_class": replay_spectator_player_controller_class,
            "game_state_class": game_state_class,
            "player_state_class": player_state_class,
            "hud_class": hud_class,
            "spectator_class": spectator_class,
            "game_session_class": game_session_class,
            "server_stat_replicator_class": server_stat_replicator_class,
        }
        for key, value in optional.items():
            if value:
                params[key] = value
        return self.execute("configure_game_mode", params)

    def set_project_default_game_mode(
        self,
        game_mode_path: str,
        game_default_map: str | None = None,
    ) -> StepResult:
        params: dict[str, Any] = {"game_mode_path": game_mode_path}
        if game_default_map:
            params["game_default_map"] = game_default_map
        return self.execute("set_project_default_game_mode", params)

    def set_level_game_mode(
        self,
        game_mode_path: str,
        overwrite: bool = False,
        save: bool = True,
    ) -> StepResult:
        return self.execute(
            "set_level_game_mode",
            {
                "game_mode_path": game_mode_path,
                "overwrite": overwrite,
                "save": save,
            },
        )

    def set_blueprint_defaults(
        self,
        asset_path: str,
        properties: list[dict[str, Any]],
    ) -> StepResult:
        return self.execute(
            "set_blueprint_defaults",
            {"asset_path": asset_path, "properties": properties},
        )

    # ------------------------------------------------------------------ Interface
    def create_blueprint_interface(
        self,
        name: str,
        path: str = "/Game/Interfaces",
    ) -> StepResult:
        return self.execute("create_blueprint_interface", {"name": name, "path": path})

    def add_interface_function(self, asset_path: str, function_name: str) -> StepResult:
        return self.execute(
            "add_interface_function",
            {"asset_path": asset_path, "function_name": function_name},
        )

    # ------------------------------------------------------------------ Widget
    def create_widget(self, name: str, path: str = "/Game/UI") -> StepResult:
        return self.execute("create_widget", {"name": name, "path": path})

    def add_widget_node(
        self,
        asset_path: str,
        widget_name: str,
        widget_class: str = "TextBlock",
        parent_name: str | None = None,
    ) -> StepResult:
        params: dict[str, Any] = {
            "asset_path": asset_path,
            "widget_name": widget_name,
            "widget_class": widget_class,
        }
        if parent_name:
            params["parent_name"] = parent_name
        return self.execute("add_widget_node", params)

    # ------------------------------------------------------------------ Enhanced Input
    def create_input_action(
        self,
        name: str,
        path: str = "/Game/Input",
        value_type: str = "Boolean",
        consume_input: bool | None = None,
        triggers: list[str] | None = None,
        modifiers: list[str] | None = None,
    ) -> StepResult:
        params: dict[str, Any] = {
            "name": name,
            "path": path,
            "value_type": value_type,
        }
        if consume_input is not None:
            params["consume_input"] = consume_input
        if triggers:
            params["triggers"] = triggers
        if modifiers:
            params["modifiers"] = modifiers
        return self.execute("create_input_action", params)

    def read_input_action(self, asset_path: str) -> StepResult:
        return self.execute("read_input_action", {"asset_path": asset_path})

    def create_input_mapping(
        self,
        name: str,
        path: str = "/Game/Input",
        mappings: list[dict[str, Any]] | None = None,
    ) -> StepResult:
        params: dict[str, Any] = {"name": name, "path": path}
        if mappings:
            params["mappings"] = mappings
        return self.execute("create_input_mapping", params)

    def add_input_mapping(
        self,
        mapping_context_path: str,
        action_path: str,
        key: str,
        triggers: list[str] | None = None,
        modifiers: list[str] | None = None,
    ) -> StepResult:
        params: dict[str, Any] = {
            "mapping_context_path": mapping_context_path,
            "action_path": action_path,
            "key": key,
        }
        if triggers:
            params["triggers"] = triggers
        if modifiers:
            params["modifiers"] = modifiers
        return self.execute("add_input_mapping", params)

    def remove_input_mapping(
        self,
        mapping_context_path: str,
        action_path: str,
        key: str | None = None,
    ) -> StepResult:
        params: dict[str, Any] = {
            "mapping_context_path": mapping_context_path,
            "action_path": action_path,
        }
        if key:
            params["key"] = key
        return self.execute("remove_input_mapping", params)

    def read_input_mapping(self, asset_path: str) -> StepResult:
        return self.execute("read_input_mapping", {"asset_path": asset_path})

    # ------------------------------------------------------------------ Gameplay / Data
    def create_gameplay_tag(self, tag: str) -> StepResult:
        return self.execute("create_gameplay_tag", {"tag": tag})

    def create_datatable(
        self,
        name: str,
        path: str = "/Game/Data",
        row_struct: str = "TableRowBase",
    ) -> StepResult:
        return self.execute(
            "create_datatable",
            {"name": name, "path": path, "row_struct": row_struct},
        )

    def create_dataasset(
        self,
        name: str,
        path: str = "/Game/Data",
        asset_class: str = "DataAsset",
    ) -> StepResult:
        return self.execute(
            "create_dataasset",
            {"name": name, "path": path, "asset_class": asset_class},
        )

    # ------------------------------------------------------------------ Recipes
    def run_steps(self, steps: list[dict[str, Any]]) -> list[StepResult]:
        results: list[StepResult] = []
        for step in steps:
            tool = step.get("tool")
            if not tool:
                raise AssetFactoryError("recipe", "步骤缺少 tool 字段")
            params = step.get("params") or {}
            results.append(self.execute(str(tool), params))
        return results

    def run_recipe_file(self, recipe_path: str | Path) -> list[StepResult]:
        path = Path(recipe_path)
        if not path.is_file():
            path = RECIPES_DIR / recipe_path
        if not path.is_file():
            raise FileNotFoundError(f"找不到配方文件: {recipe_path}")

        with path.open(encoding="utf-8") as f:
            recipe = json.load(f)

        steps = recipe.get("steps")
        if not isinstance(steps, list):
            raise AssetFactoryError("recipe", "配方文件缺少 steps 数组")
        return self.run_steps(steps)


def asset_path(path: str, name: str) -> str:
    """生成 UE 资产路径（不含 .AssetName 后缀，供 action_path 等参数使用）。"""
    base = path.rstrip("/")
    return f"{base}/{name}"


def setup_sample_project_assets(
    factory: AssetFactory | None = None,
    blueprint_path: str = "/Game",
    input_path: str = "/Game/Input",
) -> list[StepResult]:
    """
    创建示例项目资产（与 Content Browser 截图同类）：
    - 4 个蓝图类
    - 配置 BP_GameMode2 的 DefaultPawn / PlayerController
    - 4 个 Input Action
    - 1 个 IMC_Default（含按键绑定）
    """
    f = factory or AssetFactory()
    f.ensure_connected()

    results: list[StepResult] = []

    blueprints = [
        ("BP_FocusTargetActor", "Actor"),
        ("BP_GameMode2", "GameModeBase"),
        ("BP_Pawn", "Pawn"),
        ("BP_PlayerController", "PlayerController"),
    ]
    for name, parent in blueprints:
        results.append(f.create_blueprint(name, blueprint_path, parent))

    results.append(
        f.configure_game_mode(
            asset_path(blueprint_path, "BP_GameMode2"),
            default_pawn_class=asset_path(blueprint_path, "BP_Pawn"),
            player_controller_class=asset_path(blueprint_path, "BP_PlayerController"),
            replay_spectator_player_controller_class=asset_path(
                blueprint_path, "BP_PlayerController"
            ),
        )
    )

    input_actions = [
        ("DragAction", "Axis2D"),
        ("LookAction", "Axis2D"),
        ("MiddleClickAction", "Boolean"),
        ("ZoomAction", "Axis1D"),
    ]
    for name, value_type in input_actions:
        results.append(f.create_input_action(name, input_path, value_type))

    mappings = [
        {
            "action_path": asset_path(input_path, "DragAction"),
            "key": "LeftMouseButton",
            "triggers": ["InputTriggerDown"],
        },
        {"action_path": asset_path(input_path, "LookAction"), "key": "Mouse2D"},
        {"action_path": asset_path(input_path, "ZoomAction"), "key": "MouseWheelAxis"},
        {
            "action_path": asset_path(input_path, "MiddleClickAction"),
            "key": "MiddleMouseButton",
        },
    ]
    results.append(f.create_input_mapping("IMC_Default", input_path, mappings))

    results.append(f.read_input_mapping(asset_path(input_path, "IMC_Default")))
    return results


def setup_game_mode_framework(
    factory: AssetFactory | None = None,
    path: str = "/Game",
    game_mode_name: str = "BP_GameMode2",
    pawn_name: str = "BP_Pawn",
    player_controller_name: str = "BP_PlayerController",
    *,
    create_missing: bool = True,
) -> list[StepResult]:
    """
    一键：创建 BP_Pawn / BP_PlayerController / BP_GameMode2，
    并配置 GameMode Classes 面板（DefaultPawn、PlayerController、ReplaySpectatorPC）。
    """
    f = factory or AssetFactory()
    f.ensure_connected()
    results: list[StepResult] = []

    def _try_create(name: str, parent: str) -> None:
        if not create_missing:
            return
        try:
            results.append(f.create_blueprint(name, path, parent))
        except AssetFactoryError as exc:
            # 已存在则跳过创建，继续配置
            results.append(
                StepResult(
                    tool="create_blueprint",
                    params={"name": name, "path": path, "parent_class": parent},
                    success=False,
                    data={},
                    message=f"skip create ({exc})",
                )
            )

    _try_create(pawn_name, "Pawn")
    _try_create(player_controller_name, "PlayerController")
    _try_create(game_mode_name, "GameModeBase")

    pawn_path = asset_path(path, pawn_name)
    pc_path = asset_path(path, player_controller_name)
    gm_path = asset_path(path, game_mode_name)

    results.append(
        f.configure_game_mode(
            gm_path,
            default_pawn_class=pawn_path,
            player_controller_class=pc_path,
            replay_spectator_player_controller_class=pc_path,
        )
    )
    return results


def setup_camera_interaction_config(
    factory: AssetFactory | None = None,
    *,
    path: str = "/Game",
    game_mode_name: str = "BP_GameMode2",
    pawn_name: str = "BP_Pawn",
    imc_path: str = "/Game/IMC_Default",
    drag_action: str = "/Game/DragAction",
    look_action: str = "/Game/LookAction",
    middle_click_action: str = "/Game/MiddleClickAction",
    zoom_action: str = "/Game/ZoomAction",
    remove_look_mouse2d: bool = True,
    set_project_game_mode: bool = True,
    game_default_map: str | None = None,
) -> list[StepResult]:
    """
    Phase A 运行时配置（资产已存在时）：
    1) 可选：写入项目默认 GameMode
    2) 给 BP_Pawn 赋值 IMC / Input Actions
    3) 可选：从 IMC 删除 LookAction←Mouse2D
    """
    f = factory or AssetFactory()
    f.ensure_connected()
    results: list[StepResult] = []

    gm_path = asset_path(path, game_mode_name)
    pawn_path = asset_path(path, pawn_name)

    if set_project_game_mode:
        results.append(
            f.set_project_default_game_mode(
                gm_path,
                game_default_map=game_default_map,
            )
        )

    props = [
        {"name": "DefaultMappingContext", "value": imc_path},
        {"name": "DragAction", "value": drag_action},
        {"name": "LookAction", "value": look_action},
    ]
    # MiddleClick / Zoom 仅在 C++ 父类已声明对应 UPROPERTY 时才会成功；失败会进 errors 字段
    props.extend(
        [
            {"name": "MiddleClickAction", "value": middle_click_action},
            {"name": "ZoomAction", "value": zoom_action},
        ]
    )
    results.append(f.set_blueprint_defaults(pawn_path, props))

    if remove_look_mouse2d:
        results.append(
            f.remove_input_mapping(
                imc_path,
                look_action,
                key="Mouse2D",
            )
        )

    return results
