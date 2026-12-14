# TOOL_BASELINE — UE 工具清单与契约基线

- 审计日期：2026-11-03
- 数据源：`Source/AIUEBridge/Private/AIToolRegistry.cpp:58-210`（注册）与 `mcp_server/tools_schema.py`（Ollama/MCP schema）
- 结论：两侧均为 **35 个工具**，名称一致；README 的 28/21 已过期。

## 1. 数量核实

| 来源 | 数量 | 证据 |
|---|---|---|
| UE `RegisterTool` 调用 | 35 | `AIToolRegistry.cpp` 第 61~207 行，35 次调用（第 15 行为函数定义） |
| Python `TOOL_DEFINITIONS` | 35 | `python -c "len(TOOL_DEFINITIONS)"` → 35 |
| `README.md` 声称 | 28 | `README.md:7`；速查表 28 行 |
| `mcp_server/README.md` 声称 | 28 / 21 | `mcp_server/README.md:16,30` |
| `README.md` 的 `/api/tools` 示例 | 21 | `README.md:739` |

**结论**：以 35 为准。数量漂移属于文档缺陷，代码本身两侧一致（CONFIRMED）。

## 2. 按模块统计

| 模块 | 数量 | 工具 |
|---|---|---|
| Asset | 3 | list/get/search |
| Blueprint | 16 | create/read/component/variable/function/compile/game_mode/defaults/graph 系列 |
| Blueprint Schema | 5 | scan/interface/export |
| Widget | 2 | create/add_node |
| Gameplay | 9 | Input/GameplayTag/DataTable/DataAsset |
| **合计** | **35** | |

## 3. 工具明细

风险级别为**审计推断**（依据 `docs/operations/01_SECURITY.md` 的低/中/高风险定义），代码中**未实现** `risk_level` 元数据。

| # | Tool | 模块 | 必填参数 | 描述（英文原文摘要） | 推断风险 |
|---|---|---|---|---|---|
| 1 | `list_assets` | Asset | — | 扫描 Content 资产（平铺） | 低 |
| 2 | `get_asset_info` | Asset | `asset_path` | 单个资产详情 | 低 |
| 3 | `search_assets` | Asset | `query` | 名称/路径模糊搜索 | 低 |
| 4 | `create_blueprint` | Blueprint | `name` | 创建 Blueprint | 中 |
| 5 | `read_blueprint` | Blueprint | `asset_path` | 解析组件/变量/函数/Graph | 低 |
| 6 | `add_component` | Blueprint | `asset_path, component_class, component_name` | 添加组件 | 中 |
| 7 | `add_variable` | Blueprint | `asset_path, var_name` | 添加成员变量 | 中 |
| 8 | `add_function` | Blueprint | `asset_path, function_name` | 添加函数 Graph | 中 |
| 9 | `compile_blueprint` | Blueprint | `asset_path` | 编译蓝图 | 中 |
| 10 | `configure_game_mode` | Blueprint | `asset_path` | 设置 GameMode CDO 类 | 中 |
| 11 | `set_project_default_game_mode` | Blueprint | `game_mode_path` | 写 DefaultEngine.ini 默认 GameMode | 高 |
| 12 | `set_blueprint_defaults` | Blueprint | `asset_path, properties` | 改 CDO 属性 | 中 |
| 13 | `fix_broken_graph_nodes` | Blueprint | `asset_path` | 删除失效节点并重编译 | 高 |
| 14 | `create_user_defined_enum` | Blueprint | `name` | 创建 UserDefinedEnum | 中 |
| 15 | `refresh_blueprint_nodes` | Blueprint | `asset_path` | Reconstruct 全图节点 | 中 |
| 16 | `backup_blueprint_graph` | Blueprint | `asset_path` | 备份 `.uasset/.umap` + graph JSON | 低 |
| 17 | `restore_blueprint_graph` | Blueprint | `backup_dir, asset_path` | 覆盖恢复包文件 | 高 |
| 18 | `add_graph_node` | Blueprint | `asset_path, node_type` | 添加图节点 | 中 |
| 19 | `connect_pins` | Blueprint | `asset_path, from_node, from_pin, to_node, to_pin` | 连接引脚 | 中 |
| 20 | `scan_blueprint_assets` | Schema | — | 分类梳理蓝图/接口/Widget/Enum/Struct/Input/DataTable | 低 |
| 21 | `read_blueprint_interface` | Schema | `asset_path` | 读取 BPI + C++ 骨架 | 低 |
| 22 | `create_blueprint_interface` | Schema | `name` | 创建 BPI | 中 |
| 23 | `add_interface_function` | Schema | `asset_path, function_name` | BPI 添加函数 | 中 |
| 24 | `export_for_cursor` | Schema | — | 导出 Cursor Markdown/JSON | 中（写文件） |
| 25 | `create_widget` | Widget | `name` | 创建 Widget Blueprint | 中 |
| 26 | `add_widget_node` | Widget | `asset_path, widget_name` | 添加 UI 节点 | 中 |
| 27 | `create_input_action` | Gameplay | `name` | 创建 Enhanced Input Action | 中 |
| 28 | `read_input_action` | Gameplay | `asset_path` | 读取 Action 配置 | 低 |
| 29 | `create_input_mapping` | Gameplay | `name` | 创建 IMC | 中 |
| 30 | `read_input_mapping` | Gameplay | `asset_path` | 读取按键绑定 | 低 |
| 31 | `add_input_mapping` | Gameplay | `mapping_context_path, action_path, key` | 添加 Action↔Key | 中 |
| 32 | `remove_input_mapping` | Gameplay | `mapping_context_path, action_path` | 删除按键绑定 | 高（删除） |
| 33 | `create_gameplay_tag` | Gameplay | `tag` | 注册 Gameplay Tag | 中 |
| 34 | `create_datatable` | Gameplay | `name` | 创建 DataTable | 中 |
| 35 | `create_dataasset` | Gameplay | `name` | 创建 DataAsset | 中 |

完整参数与描述见 `mcp_server/tools_schema.py`；注册顺序见 `AIToolRegistry.cpp`。

## 4. 响应契约

| 字段 | 类型 | 现状 | 说明 |
|---|---|---|---|
| `success` | bool | CONFIRMED | 业务成功标志 |
| `message` | string | CONFIRMED | 人类可读信息 |
| `data` | object | CONFIRMED（成功时） | 工具特定结果 |
| `error_code` | string | NOT_FOUND | 目标契约要求 |
| `operation_id` | string | NOT_FOUND | 长操作/异步所需 |
| `duration_ms` | number | NOT_FOUND | 观测所需 |

HTTP 状态码当前与业务成功绑定：成功 200，失败 400（`AIMCPBridge.cpp:126-130`）。文档要求“HTTP 200 不代表 Editor 业务成功”，现状是**失败返回 400**，比文档描述更严格，但仍缺少结构化 `error_code`。

## 5. 缺失的元数据

以下字段在 `tools_schema.py` 与 UE 注册表中均 **NOT_FOUND**：

- `input_schema`（UE 侧 `/api/tools` 不返回）
- `risk_level`
- `timeout`
- `requires_editor`
- `idempotency`
- `approval`
- 工具白名单/资源等级

这些是 `docs/architecture/05_UNREAL.md` 与 PHASE 04 的验收项，需在兼容层中新增，不能改动现有 35 个工具的参数名。

## 6. 兼容性规则

1. 35 个工具名不得删除/重命名。
2. 现有必填参数不得改名；新增参数必须可选并提供默认值。
3. `success/message/data` 顶层字段保持不变；新增字段只能追加。
4. UE `/api/tool/execute` 的请求 `{tool, params}` 保持不变。
5. MCP inputSchema 只允许追加可选字段。
