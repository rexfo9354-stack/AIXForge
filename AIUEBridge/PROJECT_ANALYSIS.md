# AIUEBridge 项目分析文档

> 位置：`D:\UrealEngie\gameBaseFatapro\Plugins\AIUEBridge`
> 分析时间：2026-07-18
> 代码规模：C++ 约 194 KB / Python 约 152 KB / 前端约 76 KB

---

## 1. 项目定位

**AIUEBridge** 是 Unreal Engine 内部的 **AI 执行层（Execution Layer）**：

- 它 **不是** AI，也 **不是** MCP Server
- 它是 **UE 编辑器能力 → 可被 AI 调用的工具层**
- 所有资产/蓝图操作均通过 **UE Editor API** 在编辑器内真正执行

```
AI 负责规划（Plan）
UE 负责执行（Execute）
MCP 负责通信（Protocol）
```

**当前版本能力**：**35 个 Tool**（C++ 注册表与 Python schema 完全一致）

---

## 2. 整体架构

```
浏览器 Web GUI (:8080) / Cursor MCP / 终端 CLI / curl
        ↓
mcp_server（Python，通信层，可选）
        ↓ HTTP JSON
AIUEBridge UE 插件 (:18765)  ← 执行层核心
        ↓
Unreal Engine Editor API
        ↓
Saved/AIUEBridge/cursor_blueprint_context.md  →  Cursor C++ 编写
```

| 层级 | 组件 | 职责 |
|------|------|------|
| AI 层 | Cursor / Ollama / 外部 AI | 规划、推理、**C++ 代码编写** |
| 通信层 | mcp_server / Web GUI | MCP 协议、自然语言、HTTP 转发 |
| 执行层 | **AIUEBridge 插件** | 梳理/创建蓝图资产、导出 Cursor 上下文 |
| 输出层 | `cursor_blueprint_context.md` | UE 蓝图 → Cursor 可理解的 C++ 提示 |

---

## 3. 目录结构

```
AIUEBridge/                              ← 当前目录（既是工程也是插件）
├── AIUEBridge.uplugin                   插件描述（Editor 模块 + EnhancedInput 依赖）
├── AIUEBridgeTest.sln / _StandaloneTargets/   VS 工程与 Target 定义
├── Source/                              ← 当前生效的插件 C++ 源码
│   ├── AIUEBridge/                      插件模块（Build.cs + Public + Private）
│   └── AIUEBridgeTest/                  测试游戏模块
├── Plugins/AIUEBridge/                  ← ⚠ 插件的嵌套旧副本（AIBlueprintTools.cpp 33KB vs Source 62KB）
├── Config/                              UE INI 配置（DefaultAIUEBridge.ini 端口 18765）
├── Content/                             10 个示例资产（4 蓝图 + 6 Input）
├── mcp_server/                          Python 通信层
│   ├── agent.py  web_app.py  server.py  nl_chat.py
│   ├── tools_schema.py  ue_bridge_client.py  config.py
│   ├── asset_factory.py  project_scanner.py  shell_runner.py
│   ├── static/                          前端（index.html / app.js / style.css / …）
│   ├── recipes/  scripts/
│   └── .env  .env.example  requirements.txt
├── docs/                                CURSOR_CPP_CODEGEN.md / GAME_MODE_SETUP.md / PHASE_A_TOOLS.md
├── .cursor/                             mcp.json.example + rules/
├── Saved/  Binaries/  Intermediate/  DerivedDataCache/
└── README.md  PROJECT_ANALYSIS.md
```

---

## 4. UE 插件架构

### 4.1 模块定义

```json
// AIUEBridge.uplugin
"Modules": [{ "Name": "AIUEBridge", "Type": "Editor", "LoadingPhase": "Default" }]
"Plugins": [{ "Name": "EnhancedInput", "Enabled": true }]
```

- 引擎版本：UE **5.3.0**，平台 Win64
- 仅编辑器加载，不进入打包产物

### 4.2 依赖模块（Build.cs）

| 类别 | 依赖 |
|------|------|
| **Public** | Core, CoreUObject, DeveloperSettings, Engine, Json, JsonUtilities |
| **Private** | AssetRegistry, AssetTools, BlueprintGraph, EditorSubsystem, EnhancedInput, EngineSettings, GameplayTags, HTTP, HTTPServer, InputCore, Kismet, KismetCompiler, Projects, ToolMenus, UMG, UMGEditor, UnrealEd |

> `EditorSubsystem` / `EngineSettings` / `Projects` / `ToolMenus` / `InputCore` 是本版本新增依赖（支撑 GameMode 配置、关卡蓝图、菜单注册）。

### 4.3 三层内部设计

```
FAIMCPBridge  (HTTP 路由层)
      ↓
FAIToolRegistry  (单例调度层)
      ↓
Asset / Blueprint / Schema / Widget / Gameplay Tools  (实现层)
```

#### A) HTTP Bridge — `FAIMCPBridge`

| 方法 | 路径 | 说明 |
|------|------|------|
| `GET` | `/api/health` | `{"status":"ok","service":"AIUEBridge","port":…}` |
| `GET` | `/api/tools` | `{"count":35,"tools":[…]}` |
| `POST` | `/api/tool/execute` | `{"tool":"…","params":{…}}` |

#### B) Tool Registry — `FAIToolRegistry`

- 单例 `Get()`，`TMap<FString,int32>` 索引 + `TArray<FToolEntry>` 存储
- 每个工具注册为 `FAIToolHandler` lambda
- `RegisterTool()` 支持同名覆盖（重复注册时替换而非追加）

#### C) 关键类型（`AIUEBridgeTypes.h`）

```cpp
FAIToolRequest   // 工具名 + JSON 参数
FAIToolResponse  // bSuccess / Message / Data
FAIToolHandler   // TFunction<FAIToolResponse(const TSharedPtr<FJsonObject>&)>
```

#### D) 设置（`AIUEBridgeSettings.h`）

```cpp
UAIUEBridgeSettings : public UDeveloperSettings
  MCPPort         : int  (1024–65535, 默认 8765)
  bAutoStartServer : bool (默认 true)
```

```ini
; Config/DefaultAIUEBridge.ini
[/Script/AIUEBridge.AIUEBridgeSettings]
MCPPort=18765
bAutoStartServer=True
```

---

## 5. 全部 35 个 Tool

### 5.1 Asset（3）

| Tool | 说明 |
|------|------|
| `list_assets` | 扫描内容路径下的资产列表 |
| `get_asset_info` | 单资产详细信息 |
| `search_assets` | 按名称/路径模糊搜索 |

### 5.2 Blueprint（16）★ 本版本重点扩充

| Tool | 说明 |
|------|------|
| `create_blueprint` | 创建蓝图资产（`UBlueprintFactory`） |
| `read_blueprint` | 解析蓝图结构（组件/变量/函数/Graph） |
| `add_component` | 添加组件（`USCS_Node`） |
| `add_variable` | 添加成员变量 |
| `add_function` | 添加函数 Graph |
| `compile_blueprint` | 编译蓝图 |
| `configure_game_mode` | 写 GameMode 蓝图 Classes 默认值（DefaultPawn / PlayerController 等） |
| `set_project_default_game_mode` | 写 `UGameMapsSettings::GlobalDefaultGameMode` |
| `set_blueprint_defaults` | 写蓝图 CDO 属性（含 Object 引用，如 IMC / InputAction） |
| `fix_broken_graph_nodes` | 删除失效 CallFunction 节点并重编译 |
| `create_user_defined_enum` | 创建 UserDefinedEnum |
| `refresh_blueprint_nodes` | 重建所有节点引脚（`ReconstructNode`） |
| `backup_blueprint_graph` | 备份 .uasset/.umap + 导出 graph_summary.json |
| `restore_blueprint_graph` | 从备份目录恢复资产 |
| **`add_graph_node`** | **新增节点**：`custom_event` / `call_function` / `variable_get` / `variable_set` |
| **`connect_pins`** | **按节点标题 + 引脚名连线**（支持执行引脚与数据引脚） |

#### 节点级操作详解（本版本新增）

**`add_graph_node`** 参数：

| 参数 | 类型 | 说明 |
|------|------|------|
| `asset_path` | string* | 蓝图或关卡蓝图路径 |
| `node_type` | string* | `custom_event` \| `call_function` \| `variable_get` \| `variable_set` |
| `graph` | string | 目标 Graph，默认 `EventGraph` |
| `event_name` | string | custom_event 专用 |
| `function_name` | string | call_function 专用 |
| `member_parent` | string | call_function 的宿主类/蓝图路径（可空） |
| `variable_name` | string | get/set 专用 |
| `pos_x` / `pos_y` | number | 节点位置 |

实现要点：`UK2Node_CustomEvent` / `UK2Node_CallFunction` / `UK2Node_VariableGet` / `UK2Node_VariableSet`，通过 `FindFunctionByName` 沿父类链查找函数。

**`connect_pins`** 参数：

| 参数 | 类型 | 说明 |
|------|------|------|
| `asset_path` | string* | 蓝图/关卡蓝图路径 |
| `from_node` / `to_node` | string* | 节点标题（`NodeComment/Title`） |
| `from_pin` / `to_pin` | string* | 引脚名（如 `Exec` / `Target`） |
| `graph` | string | 目标 Graph，默认 `EventGraph` |
| `from_node_index` / `to_node_index` | int | 同名节点时的序号，默认 0 |

实现要点：先查 `EGPD_Output` / `EGPD_Input`，回退到任意方向；再经 `Schema->CanCreateConnection()` 校验类型兼容性，`TryCreateConnection()` 建立连接，最后 `MarkBlueprintAsModified` + `CompileBlueprint` + 自动保存。

> 这解决了上一版本「无节点连接工具」的能力缺口。

### 5.3 BlueprintSchema / Cursor Codegen（5）

| Tool | 说明 |
|------|------|
| `scan_blueprint_assets` | 分类扫描蓝图/接口/Widget/Enum/Struct/Input/DataTable |
| `read_blueprint_interface` | 读 BPI 函数 + 生成 C++ UINTERFACE 骨架 |
| `create_blueprint_interface` | 创建 BPI |
| `add_interface_function` | 向 BPI 添加函数 |
| `export_for_cursor` | 导出 Markdown/JSON 到 `Saved/AIUEBridge/` |

### 5.4 Widget（2）

| Tool | 说明 |
|------|------|
| `create_widget` | 创建 Widget Blueprint（含 Canvas 根） |
| `add_widget_node` | 向 Widget 树添加 UI 节点 |

### 5.5 Gameplay（9）

| Tool | 说明 |
|------|------|
| `create_input_action` | 创建 Enhanced Input Action（Boolean/Axis1D/2D/3D） |
| `read_input_action` | 读 ValueType / Triggers / Modifiers |
| `create_input_mapping` | 创建 Input Mapping Context |
| `read_input_mapping` | 读按键绑定 |
| `add_input_mapping` | 绑定 Action↔Key |
| `remove_input_mapping` | **移除**绑定（`UnmapKey` / `UnmapAllKeysFromAction`） |
| `create_gameplay_tag` | 注册 Gameplay Tag |
| `create_datatable` | 创建 DataTable |
| `create_dataasset` | 创建 DataAsset |

---

## 6. Python 通信层

### 6.1 四种访问模式

| 模式 | 入口 | 说明 |
|------|------|------|
| Web GUI | `web_app.py` | FastAPI + 静态前端（推荐） |
| MCP Server | `server.py` | MCP stdio 协议（Cursor） |
| 终端 CLI | `nl_chat.py` | Ollama 自然语言 REPL |
| Python 库 | `ue_bridge_client.py` / `asset_factory.py` | 编程接口 |

### 6.2 文件职责

| 文件 | 大小 | 职责 |
|------|------|------|
| `tools_schema.py` | 24.9 KB | **35 个工具**的 Ollama/OpenAI function-calling schema + `to_mcp_tools()` |
| `agent.py` | 14.1 KB | `ChatSession` 工具循环（最多 8 轮）+ `SessionStore` + Ollama 工具函数 |
| `web_app.py` | 19 KB | FastAPI 服务，20 个 API 端点 |
| `asset_factory.py` | 18.7 KB | 高层 Python 资产 API + recipe 步骤执行 |
| `project_scanner.py` | 10.2 KB | 磁盘侧项目文件扫描（跳过 Intermediate/Binaries/Saved） |
| `config.py` | 6.1 KB | `.env` 统一配置 + 运行时模型 pin |
| `ue_bridge_client.py` | 2 KB | UE HTTP 客户端（health / list_tools / execute） |
| `server.py` | 1.9 KB | MCP stdio Server（list_tools / call_tool） |
| `shell_runner.py` | 1.9 KB | `cmd.exe /c` 命令执行，16KB 截断 |
| `nl_chat.py` | 2.4 KB | 终端 CLI |

### 6.3 Web GUI API（20 端点）

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/` | 聊天页 |
| GET | `/api/status` | UE / Ollama 连接状态 |
| GET | `/api/config` | 公开配置 |
| GET | `/api/tools` | UE 工具列表 |
| GET | `/api/ollama/library` | 本地模型列表 |
| POST | `/api/chat` | 对话（主入口） |
| POST | `/api/chat/reset` | 清空 Session |
| POST | `/api/tool/execute` | 直接执行单个工具 |
| POST | `/api/blueprint/export-batch` | 批量导出蓝图上下文 |
| POST | `/api/reload` | 重载配置 |
| POST | `/api/restart` | 重启服务 |
| POST | `/api/ollama/pull` | 拉取模型 |
| POST | `/api/ollama/delete` | 删除模型 |
| POST | `/api/ollama/unload` | 卸载模型 |
| POST | `/api/ollama/model` | 切换模型 |
| POST | `/api/shell/run` | 执行 Shell 命令 |
| POST | `/api/project/open` | 打开项目 |
| GET | `/api/project/current` | 当前项目 |
| GET | `/api/project/file` | 读取文件 |
| POST | `/api/project/close` | 关闭项目 |

### 6.4 前端

| 文件 | 大小 | 职责 |
|------|------|------|
| `app.js` | 39 KB | 聊天、状态轮询、工具执行日志 |
| `assets-ui.js` | 22.3 KB | 资产浏览 UI |
| `project-browser.js` | 11.8 KB | 项目文件浏览 UI |
| `markdown.js` | 3.4 KB | Markdown 渲染 |
| `index.html` / `style.css` | — | 页面结构 / 深色主题 |

---

## 7. 配置

### 7.1 UE 侧（`Config/DefaultAIUEBridge.ini`）

```ini
[/Script/AIUEBridge.AIUEBridgeSettings]
MCPPort=18765
bAutoStartServer=True
```

> 8765 端口常被百度输入法等占用，因此实际使用 **18765**。`mcp_server/.env` 与此保持一致。

### 7.2 Python 侧（`mcp_server/.env`）

```ini
UE_BRIDGE_URL=http://127.0.0.1:18765
UE_BRIDGE_TIMEOUT=60

OLLAMA_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen2.5:7b
OLLAMA_TIMEOUT=120
OLLAMA_KEEP_ALIVE=24h

WEB_HOST=127.0.0.1
WEB_PORT=8080
WEB_DEBUG=false

MAX_TOOL_ROUNDS=8
ENABLE_SHELL=true
SHELL_TIMEOUT=3600
```

---

## 8. 数据流

```
用户自然语言
    ↓  Web GUI / Cursor / CLI
agent.py ──(tool schema + 对话历史)──→ Ollama :11434
    ↓  tool_calls
UEBridgeClient.execute(tool, params)
    ↓  POST :18765/api/tool/execute
FAIMCPBridge → FAIToolRegistry::ExecuteTool
    ↓
FAIToolRegistry → 对应工具实现 → UE Editor API
    ↓
FAIToolResponse → JSON → Agent 总结 → 用户
```

---

## 9. 关键设计模式

| 模式 | 说明 |
|------|------|
| **单例注册表** | `FAIToolRegistry::Get()` — 中央调度点，支持同名覆盖注册 |
| **Lambda 处理器** | 每个工具一个 lambda，新增工具 = 注册一行 + 写一个实现函数 |
| **仅编辑器模块** | `Type: Editor`，不进打包产物 |
| **双层配置** | UE 侧 `UDeveloperSettings`（编辑器 UI 可改） / Python 侧 `.env` |
| **Agent 循环** | `ChatSession._process_loop()` 最多 8 轮工具调用 |
| **双通道工具调用** | Ollama 原生 `tool_calls` + 文本 JSON 提取兜底（兼容更多模型） |
| **C++/Python 双份 schema** | `AIToolRegistry.cpp` 与 `tools_schema.py` 需手动同步（当前均为 35） |

---

## 10. Cursor C++ 代码生成流程

```
scan_blueprint_assets → read_blueprint_interface → export_for_cursor
    ↓
Saved/AIUEBridge/cursor_blueprint_context.md  +  .json
    ↓
Cursor @引用 + .cursor/rules/aiuebridge-cpp-codegen.mdc
    ↓
生成 Source/*.h / *.cpp → UE 编译
```

---

## 11. 内容资产

| 资产 | 类型 |
|------|------|
| `BP_Pawn.uasset` | Pawn 蓝图（承载 IMC / InputAction 默认值） |
| `BP_GameMode2.uasset` | GameModeBase 蓝图（Classes 默认类） |
| `BP_FocusTargetActor.uasset` | Actor 蓝图 |
| `BP_PlayerController.uasset` | PlayerController 蓝图 |
| `Input/IMC_Default.uasset` | Input Mapping Context |
| `Input/DragAction.uasset` | Input Action (Axis2D) |
| `Input/LookAction.uasset` | Input Action (Axis2D) |
| `Input/ZoomAction.uasset` | Input Action (Axis1D) |
| `Input/MiddleClickAction.uasset` | Input Action (Boolean) |

可由 `mcp_server/scripts/create_assets.py --camera-config --path /Game` 复现。

---

## 12. 文档资源

| 文件 | 内容 |
|------|------|
| `README.md` | 36.9 KB — 主文档（声明 28 个 Tool，实际已 35，**已过时**） |
| `mcp_server/README.md` | 18.2 KB — Python 层文档（同样停留在 28） |
| `docs/CURSOR_CPP_CODEGEN.md` | Cursor C++ 工作流 |
| `docs/GAME_MODE_SETUP.md` | 一键创建并配置 GameMode（BP_GameMode2/BP_Pawn/BP_PlayerController） |
| `docs/PHASE_A_TOOLS.md` | Phase A 新增 3 Tool 的开发说明 |
| `docs/gui-demo/` | Web GUI 演示文件 |

---

## 13. 快速启动

### UE 插件侧

1. 打开 UE 编辑器加载工程
2. 确认 AIUEBridge 插件已加载
3. Output Log 应出现 `AIUEBridge MCP server started on port 18765`

```bash
curl http://127.0.0.1:18765/api/health
curl http://127.0.0.1:18765/api/tools    # 期望 count = 35
```

### Python 侧

```bash
cd mcp_server
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python web_app.py
```

访问 http://127.0.0.1:8080

### MCP Server（Cursor）

```bash
cd mcp_server
python server.py
```

`.cursor/mcp.json.example` → `.cursor/mcp.json` 后重启 Cursor。

---

## 14. 环境要求

| 组件 | 要求 |
|------|------|
| Python | 3.10+（**本机尚未安装**，需先安装后才能启动 mcp_server） |
| Unreal Engine | 5.3+ / Win64 |
| Visual Studio | 2022（含「使用 C++ 的游戏开发」） |
| Ollama | 已安装于 `C:\Users\Admin\AppData\Local\Programs\Ollama` |

---

## 15. 已知问题与风险

| 项 | 说明 |
|----|------|
| **README 数字过时** | 主文档与 mcp_server/README 均写「28 个 Tool」，实际 **35**；端口写 8765，实际 **18765** |
| **嵌套插件副本** | `Plugins/AIUEBridge/` 是旧版副本（`AIBlueprintTools.cpp` 33KB），`Source/AIUEBridge/` 才是新代码（62KB）。两处并存易误改 |
| **schema 双维护** | C++ 注册表与 Python `tools_schema.py` 无自动校验，改一处需同步另一处 |
| **Python 未安装** | 本机 `python` 仅为 WindowsApps 占位符，mcp_server 无法启动 |
| **Phase B 未实现** | `set_level_game_mode`（关卡 World Settings Override）尚未支持 |
| **节点定位脆弱** | `connect_pins` 依赖节点标题字符串，同名节点需靠 `*_node_index` 消歧 |
| **Shell 暴露** | `ENABLE_SHELL=true` 且 Web GUI 暴露 `/api/shell/run`，仅适合本机开发 |
