"""AIUEBridge Tool 定义 — MCP Server 与 Ollama Agent 共用。"""

from __future__ import annotations

from typing import Any

# Ollama / OpenAI function-calling 格式
TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_assets",
            "description": "扫描 UE Content 目录下的原始资产列表（平铺）。若需分类列出 Blueprint/Input/Widget/Interface 等，请优先用 scan_blueprint_assets。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "内容路径，默认 /Game"},
                    "recursive": {"type": "boolean", "description": "是否递归扫描"},
                    "class_filter": {"type": "string", "description": "按类名过滤（可选）"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_asset_info",
            "description": "获取单个 UE 资产的详细信息",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {"type": "string", "description": "资产完整路径"},
                },
                "required": ["asset_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_assets",
            "description": "按名称或路径模糊搜索 UE 资产",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "搜索关键词"},
                    "path": {"type": "string", "description": "搜索范围，默认 /Game"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_blueprint",
            "description": "创建新的 Blueprint 资产",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "蓝图名称"},
                    "path": {"type": "string", "description": "保存路径，默认 /Game"},
                    "parent_class": {"type": "string", "description": "父类，默认 Actor"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_blueprint",
            "description": "解析 Blueprint 结构（组件、变量、函数、Graph 节点）",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {"type": "string", "description": "蓝图资产路径"},
                },
                "required": ["asset_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_component",
            "description": "向 Blueprint 添加组件",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {"type": "string"},
                    "component_class": {"type": "string", "description": "如 StaticMeshComponent"},
                    "component_name": {"type": "string"},
                },
                "required": ["asset_path", "component_class", "component_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_variable",
            "description": "向 Blueprint 添加成员变量",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {"type": "string"},
                    "var_name": {"type": "string"},
                    "var_type": {"type": "string", "description": "bool/int/float/string/vector 等"},
                },
                "required": ["asset_path", "var_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_function",
            "description": "向 Blueprint 添加函数 Graph",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {"type": "string"},
                    "function_name": {"type": "string"},
                },
                "required": ["asset_path", "function_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compile_blueprint",
            "description": "编译 Blueprint",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {"type": "string"},
                },
                "required": ["asset_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "configure_game_mode",
            "description": "配置 GameMode 蓝图 Classes 面板默认类（DefaultPawnClass、PlayerControllerClass 等）。类可用蓝图路径如 /Game/BP_Pawn，或原生类名如 Pawn。",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {
                        "type": "string",
                        "description": "GameMode 蓝图路径，如 /Game/BP_GameMode2",
                    },
                    "default_pawn_class": {"type": "string", "description": "如 /Game/BP_Pawn"},
                    "player_controller_class": {"type": "string", "description": "如 /Game/BP_PlayerController"},
                    "replay_spectator_player_controller_class": {"type": "string"},
                    "game_state_class": {"type": "string"},
                    "player_state_class": {"type": "string"},
                    "hud_class": {"type": "string"},
                    "spectator_class": {"type": "string"},
                    "game_session_class": {"type": "string"},
                    "server_stat_replicator_class": {"type": "string"},
                },
                "required": ["asset_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_project_default_game_mode",
            "description": "写入项目设置 Maps & Modes 的 GlobalDefaultGameMode（DefaultEngine.ini）。可选同时设置 GameDefaultMap。",
            "parameters": {
                "type": "object",
                "properties": {
                    "game_mode_path": {
                        "type": "string",
                        "description": "GameMode 蓝图或类路径，如 /Game/BP_GameMode2",
                    },
                    "game_default_map": {
                        "type": "string",
                        "description": "可选，默认地图路径，如 /Game/NewMap3",
                    },
                },
                "required": ["game_mode_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_level_game_mode",
            "description": "写入当前已打开关卡的 World Settings GameMode Override，并可保存该关卡 .umap。不修改项目 Maps & Modes，也不切换关卡。已有不同覆盖时默认拒绝，需 overwrite=true 才替换。只接受 /Game 下的当前关卡。",
            "parameters": {
                "type": "object",
                "properties": {
                    "game_mode_path": {
                        "type": "string",
                        "description": "GameMode 蓝图或类路径，如 /Game/BP_GameMode2 或 GameModeBase",
                    },
                    "overwrite": {
                        "type": "boolean",
                        "description": "当前关卡已有不同 GameMode Override 时是否替换。默认 false。",
                    },
                    "save": {
                        "type": "boolean",
                        "description": "发生变更后是否保存当前关卡 .umap。默认 true。",
                    },
                },
                "required": ["game_mode_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "spawn_level_actor",
            "description": "在当前已打开的 /Game 关卡放置 Actor、StaticMeshActor、PlayerStart 或 TargetPoint，并可保存该关卡 .umap。同名标签已存在时默认拒绝。",
            "parameters": {
                "type": "object",
                "properties": {
                    "actor_class": {"type": "string", "description": "Actor、StaticMeshActor、PlayerStart 或 TargetPoint。默认 Actor。"},
                    "actor_label": {"type": "string", "description": "关卡里的 Actor 标签，用于避免重复放置"},
                    "x": {"type": "number"},
                    "y": {"type": "number"},
                    "z": {"type": "number"},
                    "overwrite": {"type": "boolean", "description": "同名标签已存在时是否移动或替换。默认 false。"},
                    "save": {"type": "boolean", "description": "放置后是否保存当前关卡 .umap。默认 true。"},
                },
                "required": ["actor_label"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_blueprint_defaults",
            "description": "设置蓝图 Class Defaults（CDO）属性。用于给 BP_Pawn 赋值 DefaultMappingContext、DragAction 等 Object 引用，也支持 float/bool/int/string。",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {
                        "type": "string",
                        "description": "蓝图路径，如 /Game/BP_Pawn",
                    },
                    "properties": {
                        "type": "array",
                        "description": "要写入的属性列表",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {
                                    "type": "string",
                                    "description": "UPROPERTY 名，如 DefaultMappingContext",
                                },
                                "value": {
                                    "description": "属性值：资产路径字符串，或 number/bool/string",
                                },
                            },
                            "required": ["name", "value"],
                        },
                    },
                },
                "required": ["asset_path", "properties"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scan_blueprint_assets",
            "description": "【推荐】扫描并分类梳理 /Game 下与蓝图工作流相关的全部资产：Blueprint 类、Blueprint Interface、Widget Blueprint、Enum、Struct、Input Action、Input Mapping Context、DataTable。用户说「列出蓝图资产」时应用此工具，并在回复中按类别完整列出所有结果。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "扫描路径，默认 /Game"},
                    "recursive": {"type": "boolean", "description": "是否递归"},
                    "include_details": {"type": "boolean", "description": "是否包含 parent_class 等详情"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_blueprint_interface",
            "description": "读取 Blueprint Interface 函数列表及 C++ UINTERFACE 骨架",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {"type": "string", "description": "BPI 资产路径"},
                },
                "required": ["asset_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_blueprint_interface",
            "description": "创建 Blueprint Interface (BPI) 资产",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "path": {"type": "string", "description": "默认 /Game/Interfaces"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_interface_function",
            "description": "向 Blueprint Interface 添加函数",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {"type": "string"},
                    "function_name": {"type": "string"},
                },
                "required": ["asset_path", "function_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "export_for_cursor",
            "description": "导出蓝图/接口/映射等为 Cursor 可读的 Markdown+JSON，用于 C++ 代码生成",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "扫描路径，默认 /Game"},
                    "asset_path": {"type": "string", "description": "可选，仅导出单个资产"},
                    "format": {"type": "string", "description": "markdown / json / both，默认 both"},
                    "write_to_file": {"type": "boolean", "description": "是否写入 Saved/AIUEBridge/，默认 true"},
                    "max_assets": {"type": "integer", "description": "最多导出蓝图数，默认 50"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_widget",
            "description": "创建 Widget Blueprint（含 Canvas 根节点）",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "path": {"type": "string", "description": "默认 /Game/UI"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_widget_node",
            "description": "向 Widget Blueprint 添加 UI 节点",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {"type": "string"},
                    "widget_name": {"type": "string"},
                    "widget_class": {"type": "string", "description": "默认 TextBlock"},
                    "parent_name": {"type": "string", "description": "父节点名（可选）"},
                    "compile": {
                        "type": "boolean",
                        "description": "是否立刻编译。批量添加时只让最后一个节点编译，默认 true",
                    },
                },
                "required": ["asset_path", "widget_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_input_action",
            "description": "创建 Enhanced Input Action 资产",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "path": {"type": "string"},
                    "value_type": {
                        "type": "string",
                        "description": "Boolean / Axis1D / Axis2D / Axis3D",
                    },
                    "consume_input": {"type": "boolean"},
                    "triggers": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "如 InputTriggerPressed",
                    },
                    "modifiers": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "如 InputModifierNegate",
                    },
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_input_action",
            "description": "读取 Input Action 的 ValueType、Triggers、Modifiers 等配置",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {"type": "string", "description": "如 /Game/Input/DragAction"},
                },
                "required": ["asset_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_input_mapping",
            "description": "创建 Input Mapping Context 资产",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "path": {"type": "string"},
                    "mappings": {
                        "type": "array",
                        "description": "创建时一次性绑定按键",
                        "items": {
                            "type": "object",
                            "properties": {
                                "action_path": {"type": "string"},
                                "key": {"type": "string", "description": "如 LeftMouseButton、Mouse2D"},
                                "triggers": {"type": "array", "items": {"type": "string"}},
                                "modifiers": {"type": "array", "items": {"type": "string"}},
                            },
                            "required": ["action_path", "key"],
                        },
                    },
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_input_mapping",
            "description": "读取 Input Mapping Context 的按键绑定（Action + Key + Triggers/Modifiers）",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {"type": "string", "description": "如 /Game/Input/IMC_Default"},
                },
                "required": ["asset_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_input_mapping",
            "description": "向 Input Mapping Context 添加 Action 与 Key 的绑定",
            "parameters": {
                "type": "object",
                "properties": {
                    "mapping_context_path": {"type": "string", "description": "如 /Game/Input/IMC_Default"},
                    "action_path": {"type": "string", "description": "如 /Game/Input/DragAction"},
                    "key": {"type": "string", "description": "如 LeftMouseButton、MouseWheelAxis"},
                    "triggers": {"type": "array", "items": {"type": "string"}},
                    "modifiers": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["mapping_context_path", "action_path", "key"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remove_input_mapping",
            "description": "从 Input Mapping Context 删除绑定。提供 key 则只删该键；不提供 key 则删除该 Action 的全部按键。",
            "parameters": {
                "type": "object",
                "properties": {
                    "mapping_context_path": {
                        "type": "string",
                        "description": "如 /Game/IMC_Default",
                    },
                    "action_path": {
                        "type": "string",
                        "description": "如 /Game/LookAction",
                    },
                    "key": {
                        "type": "string",
                        "description": "可选，如 Mouse2D；省略则删除该 Action 全部映射",
                    },
                },
                "required": ["mapping_context_path", "action_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_gameplay_tag",
            "description": "注册 Gameplay Tag",
            "parameters": {
                "type": "object",
                "properties": {
                    "tag": {"type": "string", "description": "如 Ability.Attack"},
                },
                "required": ["tag"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_datatable",
            "description": "创建 DataTable 资产",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "path": {"type": "string"},
                    "row_struct": {"type": "string"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_dataasset",
            "description": "创建 DataAsset 资产",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "path": {"type": "string"},
                    "asset_class": {"type": "string"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fix_broken_graph_nodes",
            "description": "删除蓝图/关卡蓝图中失效的 CallFunction 等编译错误节点并重新编译。修之前建议先 backup_blueprint_graph。",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {"type": "string", "description": "蓝图或地图路径，如 /Game/Map/NewMap"},
                },
                "required": ["asset_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_user_defined_enum",
            "description": "创建 UserDefinedEnum。",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "path": {"type": "string", "description": "如 /Game/Enum_98"},
                    "enumerators": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "枚举项显示名列表",
                    },
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "refresh_blueprint_nodes",
            "description": "刷新蓝图所有节点引脚（ReconstructNode）。优先于删除坏节点。",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {"type": "string"},
                },
                "required": ["asset_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "backup_blueprint_graph",
            "description": "备份蓝图/关卡 .uasset/.umap，并导出 graph_summary.json 到 Saved/AIUEBridge/blueprint_backups/。",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {"type": "string"},
                },
                "required": ["asset_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "restore_blueprint_graph",
            "description": "从 backup_blueprint_graph 生成的 backup_dir 恢复资产文件。会覆盖目标 .uasset/.umap，必须 confirm=true。",
            "parameters": {
                "type": "object",
                "properties": {
                    "backup_dir": {"type": "string", "description": "备份目录路径"},
                    "asset_path": {"type": "string", "description": "可选，用于定位恢复目标"},
                    "confirm": {
                        "type": "boolean",
                        "description": "必须为 true。未确认时拒绝覆盖，不写文件",
                    },
                },
                "required": ["backup_dir", "confirm"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_graph_node",
            "description": "向蓝图图添加节点：custom_event / call_function / variable_get / variable_set。",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {"type": "string"},
                    "node_type": {
                        "type": "string",
                        "description": "custom_event | call_function | variable_get | variable_set",
                    },
                    "graph": {"type": "string", "description": "默认 EventGraph"},
                    "event_name": {"type": "string"},
                    "function_name": {"type": "string"},
                    "member_parent": {"type": "string", "description": "call_function 的类/蓝图路径，可选"},
                    "variable_name": {"type": "string"},
                    "pos_x": {"type": "number"},
                    "pos_y": {"type": "number"},
                },
                "required": ["asset_path", "node_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "connect_pins",
            "description": "按节点标题与引脚名连接蓝图引脚。",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {"type": "string"},
                    "graph": {"type": "string"},
                    "from_node": {"type": "string"},
                    "from_pin": {"type": "string"},
                    "to_node": {"type": "string"},
                    "to_pin": {"type": "string"},
                    "from_node_index": {"type": "integer"},
                    "to_node_index": {"type": "integer"},
                },
                "required": ["asset_path", "from_node", "from_pin", "to_node", "to_pin"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_project_info",
            "description": "读取当前 UE 项目身份：名称、工程文件、Content 目录和引擎版本。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "import_texture",
            "description": "把磁盘上的图片导入到 /Game/ 下。默认不覆盖已有资产。",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "源图片绝对路径"},
                    "package_path": {"type": "string", "description": "目标包路径，如 /Game/Generated/Textures"},
                    "asset_name": {"type": "string"},
                    "overwrite": {"type": "boolean", "description": "覆盖已有资产，默认 false"},
                    "save": {"type": "boolean", "description": "导入后保存，默认 true"},
                },
                "required": ["file_path", "package_path", "asset_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "import_model",
            "description": "把磁盘上的 glb/gltf/fbx/obj 模型导入到 /Game/ 下，返回 StaticMesh 对象路径。默认不覆盖已有资产。",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "源模型绝对路径"},
                    "package_path": {"type": "string", "description": "目标包路径，如 /Game/Generated/Models"},
                    "asset_name": {"type": "string"},
                    "overwrite": {"type": "boolean", "description": "覆盖已有资产，默认 false"},
                    "save": {"type": "boolean", "description": "导入后保存，默认 true"},
                },
                "required": ["file_path", "package_path", "asset_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_material_from_texture",
            "description": "按受控模板创建材质：纹理采样接到 Base Color。默认不覆盖。",
            "parameters": {
                "type": "object",
                "properties": {
                    "material_name": {"type": "string"},
                    "package_path": {"type": "string"},
                    "texture_path": {"type": "string", "description": "已导入纹理的对象路径"},
                    "overwrite": {"type": "boolean"},
                    "save": {"type": "boolean", "description": "默认 false"},
                },
                "required": ["material_name", "package_path", "texture_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_material_texture_sample",
            "description": "在已有材质上添加纹理采样，并接到 BaseColor、Metallic、Specular、Roughness、Normal、EmissiveColor 或 AmbientOcclusion。该引脚已有连接时默认拒绝。",
            "parameters": {
                "type": "object",
                "properties": {
                    "material_path": {"type": "string", "description": "材质对象路径"},
                    "texture_path": {"type": "string", "description": "已导入纹理的对象路径"},
                    "material_property": {
                        "type": "string",
                        "description": "BaseColor、Metallic、Specular、Roughness、Normal、EmissiveColor 或 AmbientOcclusion",
                    },
                    "parameter_name": {"type": "string", "description": "纹理参数名。默认是属性名加 Texture"},
                    "overwrite": {"type": "boolean", "description": "引脚已连接时是否替换。默认 false。"},
                    "save": {"type": "boolean", "description": "写入后是否保存材质。默认 true。"},
                },
                "required": ["material_path", "texture_path", "material_property"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_material_texture_parameter",
            "description": "设置材质或材质实例上的纹理参数。",
            "parameters": {
                "type": "object",
                "properties": {
                    "material_path": {"type": "string"},
                    "parameter_name": {"type": "string", "description": "默认模板参数名为 BaseColorTexture"},
                    "texture_path": {"type": "string"},
                    "mesh_names": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选。把该材质赋给当前关卡中静态网格名称匹配的物体，不保存关卡",
                    },
                },
                "required": ["material_path", "parameter_name", "texture_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_actor_material",
            "description": (
                "把已有材质/材质实例赋给当前关卡中指定标签 Actor 的网格材质槽，可保存关卡。"
                "用于『把某纹理/材质设为场景 Cube 的材质』这类请求。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "actor_label": {"type": "string", "description": "关卡中 Actor 的标签，如 Cube"},
                    "material_path": {
                        "type": "string",
                        "description": "材质或材质实例的对象路径，如 /Game/Generated/Textures/AIUEBridge_00004__Mat.AIUEBridge_00004__Mat；也接受不带对象后缀的包路径或近似名称（工具会按名称解析已有材质）",
                    },
                    "slot_index": {"type": "integer", "minimum": 0, "description": "材质槽索引，默认 0"},
                    "save_level": {"type": "boolean", "description": "是否保存当前关卡 .umap，默认 true"},
                },
                "required": ["actor_label", "material_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_asset",
            "description": "保存 /Game/ 下的资产包。",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_path": {"type": "string", "description": "包路径或对象路径"},
                },
                "required": ["asset_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "capture_editor_screenshot",
            "description": "截取当前编辑器视口，写入 Saved/AIUEBridge/Screenshots。",
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": {"type": "string", "description": "文件名，不含目录。留空则按时间生成"},
                },
            },
        },
    },
]

# 服务端生产能力（不转发给 UE，由 Web 服务创建任务）
PRODUCTION_TEMPLATES = [
    "texture_to_ue_material_v1",
    "blueprint_setup_v1",
    "widget_setup_v1",
    "gameplay_setup_v1",
]

PRODUCTION_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "run_production_template",
            "description": (
                "把生产类请求交给任务系统异步执行（纹理生成→资产→UE 导入→材质、蓝图搭建、"
                "Widget 搭建、Gameplay 配置）。必须收集齐模板必需参数后再调用；"
                "缺参数时先向用户追问，不要调用本工具。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "template": {
                        "type": "string",
                        "enum": PRODUCTION_TEMPLATES,
                        "description": "计划模板",
                    },
                    "workflow_id": {
                        "type": "string",
                        "description": "ComfyUI 工作流 ID（纹理生成模板必填）",
                    },
                    "parameters": {
                        "type": "object",
                        "description": "模板参数，如 name/path/width/height/prompt",
                    },
                    "ue_target": {
                        "type": "object",
                        "description": "UE 目标，如 content_path=/Game/Generated",
                    },
                },
                "required": ["template", "parameters"],
            },
        },
    }
]

# 后端能力工具：ComfyUI 生成、Blender 处理与统一进度查询，由 Web 服务直接执行
BACKEND_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_comfyui_workflows",
            "description": "列出已注册的 ComfyUI 工作流（workflow_id、名称、说明）。提交生成前先用它确认可用工作流。",
            "parameters": {
                "type": "object",
                "properties": {
                    "include_disabled": {
                        "type": "boolean",
                        "description": "是否包含已停用的工作流，默认 false",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_comfyui_workflow",
            "description": (
                "把 ComfyUI 工作流提交为异步任务（不直接占用对话）。"
                "必须提供已注册的 workflow_id；参数名需匹配该工作流的 schema（prompt/width/height/steps/seed 等）。"
                "提交成功后把 task_id 告诉用户，并提示在「任务」面板查看进度。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "workflow_id": {
                        "type": "string",
                        "description": "ComfyUI 工作流 ID，如 text2img_zimage",
                    },
                    "parameters": {
                        "type": "object",
                        "description": "工作流参数，如 prompt、negative_prompt、width、height、steps、seed",
                    },
                    "asset_type": {
                        "type": "string",
                        "enum": ["AUTO", "TEXTURE", "VIDEO", "MODEL"],
                        "description": "产出登记到资产库的类型，默认 AUTO（按工作流推断）",
                    },
                    "register_asset": {
                        "type": "boolean",
                        "description": "是否把产出登记进资产库，默认 true",
                    },
                },
                "required": ["workflow_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_comfyui_progress",
            "description": "查询某个 AIUEBridge 任务对应的 ComfyUI 原生进度（队列位置、执行状态）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string", "description": "AIUEBridge 任务 ID（T- 开头的真实 ID）。只能使用提交类工具刚返回的 task_id；没有真实 task_id 时禁止调用本工具，严禁使用文档示例或占位符"},
                },
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_blender_status",
            "description": "探测 Blender 是否可用，返回版本、路径与支持的原子 op。执行 Blender 作业前先调用。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_blender_job",
            "description": (
                "把一次 Blender 处理提交为异步任务（import/uv/lod/optimize/preview/export）。"
                "source_path 为待处理模型文件的绝对路径；op 参数（如 tri_budget、export、resolution）放在 parameters。"
                "提交成功后把 task_id 告诉用户。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "op": {
                        "type": "string",
                        "enum": ["import", "uv", "lod", "optimize", "preview", "export"],
                        "description": "Blender 原子操作",
                    },
                    "source_path": {
                        "type": "string",
                        "description": "待处理模型文件的绝对路径，如 D:/Assets/model.fbx",
                    },
                    "parameters": {
                        "type": "object",
                        "description": "op 参数，如 tri_budget、export={format, ue_preset}、resolution、angle_limit",
                    },
                    "register_asset": {
                        "type": "boolean",
                        "description": "是否把导出结果登记进资产库（仅 export 有意义），默认 false",
                    },
                },
                "required": ["op"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_blender_progress",
            "description": "查询 Blender 作业进度（阶段、百分比、已用时、产物）。作业记录仅存在于当前服务进程内。",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string", "description": "AIUEBridge 任务 ID（T- 开头的真实 ID）。只能使用提交类工具刚返回的 task_id；没有真实 task_id 时禁止调用本工具，严禁使用文档示例或占位符"},
                },
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_task_progress",
            "description": "查询任意 AIUEBridge 任务的统一进度（百分比、当前步骤、后端原生进度、耗时）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string", "description": "AIUEBridge 任务 ID（T- 开头的真实 ID）。只能使用提交类工具刚返回的 task_id；没有真实 task_id 时禁止调用本工具，严禁使用文档示例或占位符"},
                },
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "blender_live_status",
            "description": "探测用户已经打开的 Blender 实时桥是否连通（需在 Blender 中启用 AIUEBridge Live 插件并点击启动）。返回 Blender 版本、当前 .blend、渲染引擎与连接地址。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "blender_live_scene",
            "description": "查看已打开的 Blender 会话：对象列表、选中项、相机/灯光数量、材质与总面数。传 object_name 时返回单个对象的详细信息（修改器、集合、自定义属性）。不确定对象名时先调用本工具，不要猜。",
            "parameters": {
                "type": "object",
                "properties": {
                    "object_name": {"type": "string", "description": "要查看详情的对象名（可选）"},
                    "name_filter": {"type": "string", "description": "按对象名子串过滤（可选）"},
                    "limit": {"type": "integer", "description": "对象列表最多返回条数，默认 200"},
                    "include_materials": {"type": "boolean", "description": "是否返回材质名，默认 true"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "blender_live_apply",
            "description": (
                "在已打开的 Blender 会话里同步执行一次结构化修改。"
                "支持 op：create_object/delete_object/transform_object/duplicate_object/rename_object/"
                "assign_material/add_light/set_camera/select_objects/set_frame/render_preview/save_blend/"
                "import_file/export_scene。rotation 为角度制；渲染/导出/保存 .blend 只能写入插件配置的输出目录。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "op": {
                        "type": "string",
                        "enum": [
                            "create_object",
                            "delete_object",
                            "transform_object",
                            "duplicate_object",
                            "rename_object",
                            "assign_material",
                            "add_light",
                            "set_camera",
                            "select_objects",
                            "set_frame",
                            "render_preview",
                            "save_blend",
                            "import_file",
                            "export_scene",
                        ],
                        "description": "要执行的实时操作",
                    },
                    "params": {
                        "type": "object",
                        "description": (
                            "操作参数。示例："
                            "create_object={primitive:'cube',name:'Cube_01',location:[0,0,1],base_color:'#FF8800'}；"
                            "transform_object={name:'Cube_01',location:[2,0,1],rotation:[0,0,45]}；"
                            "assign_material={object:'Cube_01',material_name:'M_Red',base_color:'#CC2222',metallic:0.2,roughness:0.35}；"
                            "add_light={type:'area',name:'KeyLight',location:[3,-3,4],energy:800}；"
                            "set_camera={name:'Camera',location:[6,-6,4],look_at:[0,0,1],lens:50}；"
                            "render_preview={file_name:'preview.png',resolution_x:1280,resolution_y:720}；"
                            "export_scene={file_name:'hero.fbx',format:'fbx',selected_only:true}"
                        ),
                    },
                },
                "required": ["op"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "blender_live_exec",
            "description": (
                "在已打开的 Blender 主线程执行一段 bpy Python（高风险）。"
                "仅当服务端 BLENDER_LIVE_ALLOW_EXEC 与插件 allow_python_exec 都已开启时可用，"
                "且必须显式传 confirm=true；执行前先向用户说明将要执行的代码。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "要执行的 Python 代码（可读 bpy，stdout 会回传）"},
                    "confirm": {"type": "boolean", "description": "必须为 true，确认执行任意代码"},
                },
                "required": ["code", "confirm"],
            },
        },
    },
]

BACKEND_TOOL_NAMES: frozenset[str] = frozenset(
    item["function"]["name"] for item in BACKEND_TOOL_DEFINITIONS
)

# 对话 Agent 可用的完整工具集：UE 工具 + 服务端任务桥接 + ComfyUI/Blender 控制
AGENT_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    *TOOL_DEFINITIONS,
    *PRODUCTION_TOOL_DEFINITIONS,
    *BACKEND_TOOL_DEFINITIONS,
]


def to_mcp_tools() -> list[dict[str, Any]]:
    """转换为 MCP list_tools 所需的 Tool 描述。

    除 UE 工具外也暴露 ComfyUI / Blender / 实时桥工具：
    stdio MCP 服务会把 `BACKEND_TOOL_NAMES` 转发到 8080 的 AIUEBridge 服务。
    """
    tools = []
    for item in [*TOOL_DEFINITIONS, *BACKEND_TOOL_DEFINITIONS]:
        fn = item["function"]
        tools.append(
            {
                "name": fn["name"],
                "description": fn["description"],
                "inputSchema": fn["parameters"],
            }
        )
    return tools
