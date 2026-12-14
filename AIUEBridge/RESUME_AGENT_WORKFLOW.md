# 项目简历 — AIUEBridge

> **AI 驱动的 UE 编辑器执行层：Agent 编排 · 工作流引擎 · 全流程自动化**
> 代码基线：`Source/AIUEBridge/`（35 tools）｜文档版本：2026-10-22

---

## 项目档案

| 项 | 内容 |
|------|------|
| **项目名称** | AIUEBridge — Unreal Engine AI 执行层与工具平台 |
| **周期** | 2026.07 — 至今 |
| **角色** | 架构设计 + 全栈开发（UE C++ / Python / Web 前端） |
| **一句话定位** | 把 UE 编辑器原本只能手工完成的资产生成、蓝图逻辑编排、GameMode 配置等能力，封装为 **35 个 MCP 协议工具**，配套**自研 Agent 循环**与 **Recipe 工作流引擎**，让 AI 客户端直接驱动编辑器完成生产级资产操作 |
| **技术栈** | C++17、Unreal Engine 5.3（UnrealEd / Kismet / BlueprintGraph / UMG）、IHttpRouter、JSON、Python 3.10+、FastAPI、Uvicorn、httpx、MCP 协议、Ollama、JavaScript |
| **代码量** | C++ **3,925** 行 / 24 文件　·　Python **2,535** 行 / 10 文件　·　前端 **4,050** 行 / 6 文件 |

---

## 项目价值

> 多数 AI 应用止步于「输出文本」；本项目让 AI **操作真实软件、产出二进制资产、修改文件、编译产物**——从 UE 反射系统到编辑器扩展 API，从资产包版本控制到图表 Schema 校验，全链路打通。

---

## 整体架构

```
      Cursor (MCP)         Web 控制台 (:8080)        终端 CLI        Python SDK
           │                       │                     │              │
           └───────────────────────┴─────────────────────┴──────────────┘
                                   ↓
        ┌───────────────────  mcp_server (Python 通信层)  ───────────────────┐
        │  Agent 编排中枢 │ Recipe 工作流引擎 │ 模型生命周期 │ Session 管理   │
        └───────────────────────────┬────────────────────────────────────────┘
                                    ↓ HTTP JSON
        ┌────────────────  AIUEBridge UE 插件 (:18765)  ─────────────────────┐
        │  FAIMCPBridge (路由) → FAIToolRegistry (调度) → 35 个工具实现      │
        │  Asset · Blueprint · BlueprintSchema · Widget · Gameplay          │
        └───────────────────────────┬────────────────────────────────────────┘
                                    ↓
                          Unreal Engine Editor API
                                    ↓
              Saved/AIUEBridge/cursor_blueprint_context.md
```

---

## 主线一 · Agent —— 自然语言到工具调用的编排中枢

> **技术定位**：零框架手写 ReAct 形态的工具调用循环。不用 LangChain/LangGraph 是主动选择——单 Agent + 工具循环场景引入图编排框架只增加抽象成本，核心逻辑收敛在 `agent.py` 单文件内，框架可替换性由边界保证。

### 1.1 多轮工具调用循环

**实现**：`mcp_server/agent.py` → `ChatSession._process_loop()`

```python
for _ in range(self.config.max_tool_rounds):                    # 轮次上限 8
    response = self._ollama_chat(tools=TOOL_DEFINITIONS)         # 携带 35 个工具 schema
    tool_calls = message.get("tool_calls") or []
    if tool_calls:
        self.messages.append(message)                           # 保留 assistant 消息
        for call in tool_calls:
            result = self._run_tool(tool_name, params, executions)
            self.messages.append({"role": "tool",
                                  "content": json.dumps(result, ensure_ascii=False)})
        continue                                                 # 结果回喂 → 继续规划
    return content.strip()                                       # 无工具调用则收敛输出
```

**完整实现要素**：

| 要素 | 实现 |
|------|------|
| 规划 | 携带 35 个工具的 JSON Schema 调用 `/api/chat` |
| 行动 | 解析 `tool_calls`，并发调度单工具执行并记录 `ToolExecution` |
| 观察 | 工具结果以 `role: "tool"` 消息回填对话历史 |
| 收敛 | 无 `tool_calls` 时输出最终答复 |
| 熔断 | 8 轮上限，超限返回明确提示而非死循环 |
| 异常 | `httpx.HTTPError` 捕获后回滚用户消息，避免污染 Session 历史 |

### 1.2 双通道 Function Calling 兜底（5 级降级）

**问题**：中小开源模型（qwen 等）的 function calling 能力参差，部分模型会把工具调用写进正文而非 `tool_calls` 字段，直接丢弃会导致 Agent「答非所问」。

**实现**：`agent.py` → `_extract_json_tool_call()` / `_normalize_tool_call_obj()`

| 层级 | 匹配策略 | 覆盖场景 |
|------|----------|----------|
| L1 | 严格 JSON 对象 | `{"name":…,"arguments":…}` / `{"tool":…,"params":…}` |
| L2 | Markdown 代码块 | ` ```json {…} ``` ` |
| L3 | 松散正则 | `ronics {"name":"…","arguments":{…}}`（兼容畸形前缀输出） |
| L4 | 旧版协议 | `{"tool":"…","params":{…}}` |
| L5 | 字段归一化 | `function` 包装展开、`tool`/`tool_name`/`name` 别名、`arguments` 为字符串时自动 `json.loads` |

> 源码注释留有实战痕迹：`# 模型把工具调用写进了正文（如 qwen 输出 "ronics {\"name\":...}"）`

**价值**：产品不假设模型一定守规矩，模型能力不足时功能依然可用，而不是直接失败。

### 1.3 LLM 模型全生命周期管理

**实现**：`agent.py` + `config.py`

| 能力 | 接口 | 技术要点 |
|------|------|----------|
| 状态探测 | `GET /api/tags` + `/api/ps` | 区分「已安装」与「已加载」两个维度 |
| 流式拉取 | `iter_ollama_pull()` | NDJSON 逐行异步转发，前端实时进度条 |
| 预加载 | `load_ollama_model()` | `keep_alive` 常驻 + `num_predict=1` 探活，回传播加载耗时 |
| 显存卸载 | `unload_ollama_model()` | `keep_alive=0` 立即释放 VRAM |
| 模型删除 | `delete_ollama_model()` | `DELETE /api/delete` |
| 热切换 | `POST /api/ollama/model` | 不重启服务换模型 |
| **模型 Pin** | `pin_ollama_model()` | 锁定模型，防止自动漂移导致行为不可预期 |
| **自动降级** | `sync_ollama_model()` | 配置模型本地不存在时自动对齐到可用模型 |

### 1.4 Session 状态管理

`SessionStore` 维护多会话，Session ID 通过 `localStorage` 保持，前端刷新不丢上下文；`/api/chat/reset` 支持清空并开启新会话。

---

## 主线二 · 工作流 —— 可复用的多步骤自动化流水线

> **技术定位**：工作流是**数据（JSON）**而不是代码。业务流程变更由非开发人员改配方文件完成，无需改代码、无需重新部署。

### 2.1 Recipe 引擎

**实现**：`mcp_server/asset_factory.py` → `AssetFactory.run_steps()` / `run_recipe_file()`

```python
def run_recipe_file(self, recipe_path) -> list[StepResult]:
    recipe = json.load(path)
    steps = recipe.get("steps")
    if not isinstance(steps, list):
        raise AssetFactoryError("recipe", "配方文件缺少 steps 数组")
    return self.run_steps(steps)
```

**引擎能力**：

| 能力 | 说明 |
|------|------|
| 配方加载 | 相对 `recipes/` 目录或绝对路径两种寻址 |
| 步骤校验 | 缺 `tool` 字段立即抛 `AssetFactoryError`，不静默跳过 |
| 顺序执行 | 逐步执行，逐步产出 `StepResult`（含 `tool` / `params` / `success` / `data` / `message`） |
| 结果全量回收 | 调用方可拿到每步成败与数据，用于报告与排查 |
| 幂等容错 | `create_missing=False` 时资产已存在则跳过创建、继续后续配置 |

### 2.2 配方示例（`recipes/sample_project_assets.json`，11 步）

```json
{
  "name": "sample_project_assets",
  "steps": [
    { "tool": "create_blueprint", "params": { "name": "BP_FocusTargetActor", "path": "/Game", "parent_class": "Actor" } },
    { "tool": "create_blueprint", "params": { "name": "BP_GameMode2",       "path": "/Game", "parent_class": "GameModeBase" } },
    { "tool": "create_blueprint", "params": { "name": "BP_Pawn",            "path": "/Game", "parent_class": "Pawn" } },
    { "tool": "create_blueprint", "params": { "name": "BP_PlayerController","path": "/Game", "parent_class": "PlayerController" } },
    { "tool": "configure_game_mode", "params": { "asset_path": "/Game/BP_GameMode2",
        "default_pawn_class": "/Game/BP_Pawn", "player_controller_class": "/Game/BP_PlayerController" } },
    { "tool": "create_input_action", "params": { "name": "DragAction", "path": "/Game/Input", "value_type": "Axis2D" } },
    { "tool": "create_input_action", "params": { "name": "LookAction", "path": "/Game/Input", "value_type": "Axis2D" } },
    { "tool": "create_input_action", "params": { "name": "MiddleClickAction", "path": "/Game/Input", "value_type": "Boolean" } },
    { "tool": "create_input_action", "params": { "name": "ZoomAction", "path": "/Game/Input", "value_type": "Axis1D" } },
    { "tool": "create_input_mapping", "params": { "name": "IMC_Default", "path": "/Game/Input",
        "mappings": [ { "action_path": "/Game/Input/DragAction", "key": "LeftMouseButton", "triggers": ["InputTriggerDown"] },
                      { "action_path": "/Game/Input/LookAction",  "key": "Mouse2D" },
                      { "action_path": "/Game/Input/ZoomAction",  "key": "MouseWheelAxis" },
                      { "action_path": "/Game/Input/MiddleClickAction", "key": "MiddleMouseButton" } ] } },
    { "tool": "read_input_mapping", "params": { "asset_path": "/Game/Input/IMC_Default" } }
  ]
}
```

**一条配方完成**：4 个蓝图类 + GameMode 默认类绑定 + 4 个 Enhanced Input Action + 1 个带 4 组按键绑定的 IMC + 绑定结果校验。

### 2.3 三套内置工作流

| 工作流 | 步骤数 | 覆盖场景 |
|--------|-------|----------|
| `setup_sample_project_assets()` | 11 | 全新工程资产冷启动：蓝图 + GameMode + Input 体系 |
| `setup_game_mode_framework()` | 4 | 已有工程补齐 GameMode / Pawn / PlayerController 三件套并配置 Classes |
| `setup_camera_interaction_config()` | 4 | 运行时配置：写项目默认 GameMode → 注入 CDO 的 IMC/Input 引用 → 摘除错误绑定 |

> 第三个工作流是典型的「**幂等重配置**」场景：可对已存在的资产重复执行，只改需要改的部分（如 `remove_input_mapping` 摘除 `LookAction ← Mouse2D`），并对「C++ 父类未声明对应 UPROPERTY」的失败做字段级容错。

---

## 主线三 · 自动化 —— 35 个工具接管 UE 全流程

> **技术定位**：把「面向人类的手工操作」重构为「面向程序的确定性接口」。每个工具参数全部 JSON Schema 化，可校验、可枚举、可被 LLM 正确调用。

### 3.1 工具全景（35 个 / 5 分类）

| 分类 | 数量 | 工具 |
|------|------|------|
| **Asset** | 3 | `list_assets` `get_asset_info` `search_assets` |
| **Blueprint** | 16 | `create_blueprint` `read_blueprint` `add_component` `add_variable` `add_function` `compile_blueprint` `configure_game_mode` `set_project_default_game_mode` `set_blueprint_defaults` `create_user_defined_enum` `add_graph_node` `connect_pins` `refresh_blueprint_nodes` `fix_broken_graph_nodes` `backup_blueprint_graph` `restore_blueprint_graph` |
| **BlueprintSchema / Cursor** | 5 | `scan_blueprint_assets` `read_blueprint_interface` `create_blueprint_interface` `add_interface_function` `export_for_cursor` |
| **Widget** | 2 | `create_widget` `add_widget_node` |
| **Gameplay** | 9 | `create_input_action` `read_input_action` `create_input_mapping` `read_input_mapping` `add_input_mapping` `remove_input_mapping` `create_gameplay_tag` `create_datatable` `create_dataasset` |

### 3.2 核心突破：蓝图图（Graph）节点级自动化

多数「AI 操作编辑器」止步于摆资产（创建蓝图、加组件）。本项目实现**蓝图逻辑层**的自动化。

**`add_graph_node`** —— 向图内插入 4 类节点：

| node_type | UE 节点类 | 关键处理 |
|-----------|-----------|----------|
| `custom_event` | `UK2Node_CustomEvent` | 需 `event_name` |
| `call_function` | `UK2Node_CallFunction` | `FindFunctionByName` 沿父类链解析目标函数，支持 `member_parent` 跨蓝图调用 |
| `variable_get` | `UK2Node_VariableGet` | 需 `variable_name` |
| `variable_set` | `UK2Node_VariableSet` | 需 `variable_name` |

**`connect_pins`** —— 按「节点标题 + 引脚名」连线：

```cpp
// 定位：优先匹配输出/输入方向，回退任意方向
UEdGraphPin* FromPin = FindPinByName(FromNode, FromPinName, EGPD_Output);
if (!FromPin) FromPin = FindPinByName(FromNode, FromPinName);
UEdGraphPin* ToPin = FindPinByName(ToNode, ToPinName, EGPD_Input);
if (!ToPin) ToPin = FindPinByName(ToNode, ToPinName);

// 关键：连线前做类型兼容性校验，避免生成非法蓝图
const FPinConnectionResponse Response = Schema->CanCreateConnection(FromPin, ToPin);
if (Response.Response == CONNECT_RESPONSE_DISALLOW) { /* 报错并附原因 */ }

Schema->TryCreateConnection(FromPin, ToPin);

// 连线后闭环：标脏 → 编译 → 存盘
FBlueprintEditorUtils::MarkBlueprintAsModified(Blueprint);
FKismetEditorUtilities::CompileBlueprint(Blueprint);
FEditorFileUtils::PromptForCheckoutAndSave(PackagesToSave, false, false);
```

**两个易错点的工程化处理**：
- 节点定位用「标题 + 同名序号（`from_node_index` / `to_node_index`）」双重消歧，应对同名节点
- 同时支持**关卡蓝图**（`ResolveBlueprintOrLevelScript` 统一解析蓝图与 Level Script）

### 3.3 「蓝图 → C++」跨语言契约桥

**`export_for_cursor`** 把二进制 `.uasset` 的结构反向导出为 AI 可读上下文：

| 产物 | 路径 |
|------|------|
| Markdown（Cursor `@` 引用） | `Saved/AIUEBridge/cursor_blueprint_context.md` |
| 结构化 JSON | `Saved/AIUEBridge/cursor_blueprint_context.json` |

导出内容含变量、函数、组件、已实现的 Blueprint Interface，并附带建议宏（`UPROPERTY` / `UFUNCTION(BlueprintCallable)` / `UINTERFACE`），配合 `.cursor/rules/aiuebridge-cpp-codegen.mdc` 规则，使 AI 生成的 C++ 严格对齐既有蓝图契约，**杜绝臆造变量名与函数名**。

> 技术判断：UE 资产的「语义」是确定的（变量名、函数签名、Interface 继承关系），精确结构化检索比向量相似度检索更可靠——这是 RAG 思想在确定域上的轻量化落地。

---

## 支撑体系

### MCP 协议服务

`mcp_server/server.py` 基于官方 `mcp` Python SDK 实现 stdio Server：

```python
app = Server("aiue-bridge")

@app.list_tools()          # 35 个工具 → MCP Tool 描述（含 inputSchema）
async def list_tools() -> list[Tool]: ...

@app.call_tool()           # MCP 调用 → 转发 UE 插件 → 返回 TextContent
async def call_tool(name, arguments) -> list[TextContent]: ...
```

### FastAPI 后台（20 端点）

| 能力 | 端点 |
|------|------|
| 状态与配置 | `/api/status` `/api/config` `/api/tools` |
| Agent 对话 | `/api/chat` `/api/chat/reset` |
| 模型管理 | `/api/ollama/library` `/api/ollama/model` `/api/ollama/pull` `/api/ollama/delete` `/api/ollama/unload` |
| 工具直调 | `/api/tool/execute` `/api/blueprint/export-batch` |
| 工程运维 | `/api/reload` `/api/restart` `/api/shell/run` |
| 项目浏览 | `/api/project/open` `/api/project/current` `/api/project/file` `/api/project/close` |

工程亮点：模型拉取走 **NDJSON 流式转发**（`httpx.AsyncClient` + `aiter_lines()`），前端实时进度；`/api/reload` 支持配置热重载，`/api/restart` 支持服务自重启。

### 产品化前端（4,050 行 / 6 文件）

| 文件 | 行数 | 职责 |
|------|------|------|
| `app.js` | 39 KB | 聊天、状态轮询、工具执行日志、模型面板 |
| `assets-ui.js` | 22 KB | 资产浏览 UI |
| `project-browser.js` | 12 KB | 项目文件浏览器 |
| `markdown.js` | 3.4 KB | Markdown 渲染器（自实现） |
| `index.html` / `style.css` | — | 深色主题布局 |

交互细节：Tool 执行徽章可展开查看每次调用的参数与完整 JSON 返回；左右分栏状态灯实时反映 UE 插件 / Ollama 连通性。

### 可靠性工程（AI 改资产的安全网）

| 机制 | 作用 |
|------|------|
| `backup_blueprint_graph` | 复制 `.uasset`/`.umap` 原始文件 + 导出 `graph_summary.json` |
| `restore_blueprint_graph` | 从备份目录整体还原 |
| `refresh_blueprint_nodes` | 全图 `ReconstructNode` 重建引脚（优先于删节点） |
| `fix_broken_graph_nodes` | 清理失效 `CallFunction` 节点并重新编译 |
| Agent 双通道 | 模型不守规矩时自动降级 |
| 契约同步 | C++ 注册表 ↔ Python schema 双份维护（当前均为 35） |

> 核心原则：**AI 动手前必须能备份，动手后必须能自愈**。这是让 AI 敢碰生产资产的前提，也是多数同类项目缺失的一环。

---

## 关键指标

| 指标 | 数值 |
|------|------|
| 暴露给 AI 的 UE 工具 | **35**（5 分类） |
| Agent 最大工具调用轮次 | 8 |
| Function Calling 降级层级 | 5 |
| 内置工作流 | 3（11 / 4 / 4 步） |
| Recipe 配方步骤数 | 11 |
| 可靠性工具 | 4 |
| Web 后台端点 | 20 |
| MCP 接入形态 | 4（MCP Server / Web 控制台 / CLI / Python SDK） |
| C++ 代码 | 3,925 行 / 24 文件 |
| Python 代码 | 2,535 行 / 10 文件 |
| 前端代码 | 4,050 行 / 6 文件 |

---

## 简历粘贴版（精简）

> 按 JD「Agent + 工作流 + 自动化」三主线组织，可直接填入简历项目栏。

**AIUEBridge — Unreal Engine AI 执行层与工具平台**（2026.07 – 至今｜个人项目）

将 UE 编辑器原本只能手工完成的资产生成、蓝图逻辑编排、GameMode 配置等能力封装为 **35 个 MCP 协议工具**，配套自研 Agent 循环与 Recipe 工作流引擎，让 Cursor 等 AI 客户端直接驱动编辑器完成生产级资产操作。

- **Agent 编排**：零框架手写 ReAct 形态工具调用循环（8 轮熔断、工具结果回喂、异常回滚）；针对中小模型 function calling 能力参差，设计**原生 `tool_calls` + 纯文本 JSON 提取（5 级降级）双通道**机制；实现 LLM 模型全生命周期管理（流式拉取、`keep_alive` 预加载/显存卸载、热切换、**模型 Pin 与不可用自动降级**）。
- **工作流引擎**：设计 JSON 描述的 Recipe 工作流引擎（步骤校验 → 顺序执行 → 逐步结果回收 → 异常中断），内置 3 套工作流（资产冷启动 11 步 / GameMode 框架补齐 / 运行时幂等重配置），业务流程变更由配方文件驱动而非改代码。
- **全流程自动化**：实现 UE 编辑器 35 个工具（Asset / Blueprint / Schema / Widget / Gameplay 五类），核心突破为**蓝图图节点级自动化**——`add_graph_node` 插入 4 类图节点、`connect_pins` 按节点标题+引脚名连线并经 `UEdGraphSchema::CanCreateConnection` 做类型校验，连线后自动编译存盘；`export_for_cursor` 将二进制资产结构反导出为 AI 上下文，支撑「蓝图定义契约 → AI 生成 C++」闭环。
- **工程与产品化**：基于官方 MCP SDK 实现 stdio Server；FastAPI 后台 20 端点（含 NDJSON 流式模型拉取、配置热重载）；4,050 行原生前端（Markdown 渲染器、工具执行日志、资产与项目浏览器）；设计 **backup / restore / refresh / fix 四件套**作为 AI 改写资产的安全网。

**技术栈**：C++17、Unreal Engine 5.3（UnrealEd / Kismet / BlueprintGraph / UMG）、Python、FastAPI、httpx、MCP 协议、Ollama、JavaScript

---

## 面试要点速查

| 追问 | 答题要点 |
|------|----------|
| **不用 LangChain/LangGraph？** | 单 Agent + 工具循环场景下图编排用不上，引入框架只增抽象成本；核心逻辑收敛在 `agent.py` 单文件，替换成本低。 |
| **模型不按格式返回工具调用？** | 5 级降级：严格 JSON → 代码块 → 松散正则 → 旧协议 → 字段归一化。生产不能假设模型守规矩。 |
| **AI 把蓝图改坏怎么办？** | 三层防护：动手前备份 → 出错后优先 `refresh`、兜底 `fix` → 必要时 `restore` 整体回滚。 |
| **工作流和硬编码脚本区别？** | 流程是数据不是代码；配方文件可由非开发人员维护，改流程不动代码，且逐步回收结果可观测。 |
| **35 个工具会不会撑爆上下文？** | 全量 schema 约 25KB 可接受；若继续增长应按分类渐进式披露——先暴露 `scan_*` 检索工具，命中后再暴露细粒度执行工具。 |
| **C++ 与 Python 两份 schema 怎么防漂移？** | 当前人工同步，已识别为风险；方案是 CI 拉起插件 `GET /api/tools` 与 `tools_schema.py` 自动比对差异。 |
| **为什么用 `export_for_cursor` 而不是 RAG？** | UE 资产语义是确定的（变量名/函数签名/Interface 继承），精确结构化检索比 embedding 更可靠；这是确定域上对 RAG 的取舍。 |
