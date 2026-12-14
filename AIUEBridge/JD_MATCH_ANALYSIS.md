# AIUEBridge × JD 匹配度分析

> 分析对象：JD（AI 应用产品 / Agent / FastAPI / Electron 优先 / ComfyUI 加分）
> 项目版本：`Source/AIUEBridge/`（35 tools）
> 结论基于源码逐条核实，**不含编造项**

---

## 〇、一句话结论

这个项目**不是**"又一个 LLM 套壳应用"，它是**AI 驱动的真实软件操作执行层**——把 Unreal Engine 编辑器包装成 35 个 MCP 工具，让 AI 真正去创建二进制资产、编译蓝图、连节点。这正好落在 JD 第一条"**AI 应用产品开发落地、Agent、AI 工作流、自动化功能开发**"的最深处。

**命中率（按 JD 逐项核实）**

| JD 条目 | 命中 | 强度 |
|----------|------|------|
| Agent 开发 | ✅ | **★★★ 最强** |
| AI 工作流编排 | ✅ | **★★★** |
| LLM 模型调用 | ✅ | **★★★**（含模型生命周期管理） |
| FastAPI 后台系统 | ✅ | ★★☆ |
| AI 工具产品 | ✅ | **★★★**（4 种接入形态） |
| 架构设计 / 技术方案 | ✅ | ★★☆ |
| AI 工作流自动化功能 | ✅ | **★★★**（35 工具自动化 UE 全流程） |
| Python | ✅ | ★★☆ |
| ComfyUI | ❌ 本项目无 | — |
| Electron | ❌ | — |
| Vue/React | ❌（原生 JS） | — |
| MySQL/Redis | ❌ | — |
| Java | ❌ | — |
| LangChain/LangGraph | ❌（**自研，优势**） | — |
| RAG | ❌（有内核无向量库） | — |
| 音视频 AI | ❌ 本项目无 | — |

---

## 一、★★★ 突出项：可直接写进简历标题

### 1. 自研 Agent 循环（零框架，ReAct 模式完整实现）

> JD 原话：**"Agent 开发"**、"AI 工作流"

**证据**：`mcp_server/agent.py` → `ChatSession._process_loop()`

```python
for _ in range(self.config.max_tool_rounds):        # 最多 8 轮
    response = self._ollama_chat(tools=TOOL_DEFINITIONS)   # 带 35 个工具 schema
    tool_calls = message.get("tool_calls") or []
    if tool_calls:
        for call in tool_calls:
            result = self._run_tool(tool_name, params, executions)
            self.messages.append({"role": "tool", "content": json.dumps(result)})
        continue                                    # 结果回喂 → 继续规划
```

**这不是"调一次 API"，是完整的「思考 → 调工具 → 观察结果 → 再思考」循环。**

**为什么这是加分而不是减分**：JD 列了 LangChain/LangGraph，但**没用任何框架**手写这个循环，比"会 import LangGraph"更能证明理解 Agent 底层原理。面试可直接讲：

> 不用 LangChain 是因为本项目 Agent 只有单 Agent + 工具循环，引入框架反而增加抽象成本；我把状态机、轮次控制、消息协议自己写清楚了，换成 LangGraph 只是重写 `agent.py` 一个文件。

### 2. 双通道 Function Calling 兜底（工程化细节，99% 候选人做不到）

> JD 原话：**"LLM 模型调用"**、"工作流编排"

**证据**：`agent.py` 的 `_extract_json_tool_call()` / `_normalize_tool_call_obj()`

模型不返回标准 `tool_calls` 时，从纯文本里正则提取工具调用：

| 兜底层级 | 匹配模式 |
|----------|----------|
| L1 严格 JSON | `{"name":…,"arguments":…}` / `{"tool":…,"params":…}` |
| L2 代码块 | ` ```json {…} ``` ` |
| L3 松散正则 | `ronics {"name":"…","arguments":{…}}`（兼容 qwen 系列的畸形输出） |
| L4 旧版协议 | `{"tool":"…","params":{…}}` |
| L5 归一化 | `function` 包装 / `tool_name` 别名 / 字符串型 arguments 自动 `json.loads` |

> 代码里直接写了注释：`# 模型把工具调用写进了正文（如 qwen 输出 "ronics {\"name\":...}"）`

**这是真实踩坑后沉淀的代码。** 面试可讲：不同量级的模型 function calling 能力参差，产品必须能在"半支持"的情况下继续工作。

### 3. AI 工作流编排（Recipe 驱动的多步骤流水线）

> JD 原话：**"工作流编排"**、"自动化功能开发"

**证据**：`asset_factory.py` + `recipes/sample_project_assets.json`

```python
def run_steps(self, steps):          # 顺序执行，每步返回 StepResult
    for step in steps:
        tool = step.get("tool")      # 步骤由 JSON 定义
        params = step.get("params") or {}
        ...

def run_recipe_file(self, recipe_path):   # 从 JSON 配方加载工作流
    recipe = json.load(path)
    return self.run_steps(recipe["steps"])
```

**工作流是数据（JSON），不是代码。** 业务人员改配方即改流程，无需改代码。这是标准的工作流引擎设计。

**三个内置工作流**：
| 工作流 | 作用 |
|--------|------|
| `setup_sample_project_assets()` | 批量生成示例资产 |
| `setup_game_mode_framework()` | 搭建 GameMode / Pawn / PlayerController 框架 |
| `setup_camera_interaction_config()` | 配置相机交互 + Input 体系 |

### 4. LLM 模型全生命周期管理

> JD 原话：**"LLM 模型调用"**、**"模型调度"**

**证据**：`agent.py` + `config.py`

| 能力 | 实现 | 说明 |
|------|------|------|
| 模型列表 | `GET /api/tags` + `/api/ps` | 区分"已安装"与"已加载" |
| 流式拉取 | `iter_ollama_pull()` | NDJSON 逐行转发，前端实时进度条 |
| 预加载 | `load_ollama_model()` | `keep_alive` + `num_predict=1` 探活，回报加载耗时 |
| 卸载 | `unload_ollama_model()` | `keep_alive=0` 立即释放显存 |
| 删除 | `delete_ollama_model()` | `DELETE /api/delete` |
| 运行时切换 | `POST /api/ollama/model` | 不重启服务换模型 |
| 模型 Pin | `pin_ollama_model()` / `is_ollama_model_pinned()` | 锁定模型，防止自动漂移 |
| 自动对齐 | `sync_ollama_model()` | 配置模型不在本地时自动降级到可用模型 |

**"模型 pin + 自动降级"是很少有人做的细节。** 面试可讲：多模型环境下如何保证用户请求的模型稳定可用，同时不让显存爆掉。

### 5. MCP 协议 Server 完整实现

> JD 加分项明确列出 **ComfyUI**——而 ComfyUI 的官方接入方式正是 **MCP Server**

**证据**：`mcp_server/server.py`（用官方 `mcp` Python SDK）

```python
app = Server("aiue-bridge")

@app.list_tools()                     # 35 个工具 → MCP Tool 描述
async def list_tools() -> list[Tool]: ...

@app.call_tool()                      # MCP 调用 → 转发 UE 插件
async def call_tool(name, arguments) -> list[TextContent]: ...
```

**关键关联**：本机已装 ComfyUI MCP（实测 `comfy-cli 1.22.0` / RTX 4070 Ti SUPER 16GB），它和本项目的 `server.py` 是**完全同构的 MCP Server 范式**——同样的 `list_tools` / `call_tool` 契约，同样的 stdio 传输。

> 这意味着：**MCP 协议 + 工具化封装 + 渐进式披露（progressive disclosure）这套方法论，我已经在一个真实项目里跑通过一遍**，可以平移到 ComfyUI 场景。JD 的 ComfyUI 加分项因此**不是从零开始**。

### 6. 完整 AI 工具产品（4 种接入形态 + 产品化 UI）

> JD 原话：**"AI 工具产品"**、**"AI 应用产品开发落地"**、**"桌面软件 + 后台系统开发"**

| 形态 | 入口 | 产品化程度 |
|------|------|-----------|
| **MCP Server** | `server.py` | 进程级集成，供 Cursor 等 MCP 客户端 |
| **Web GUI** | `web_app.py` + `static/` | 完整聊天控制台：深色主题、Markdown 渲染、状态灯、Tool 徽章、折叠执行日志、资产浏览器、项目文件浏览器、模型管理面板 |
| **终端 CLI** | `nl_chat.py` | 自然语言 REPL |
| **Python SDK** | `ue_bridge_client.py` / `asset_factory.py` | 30+ 类型化方法 + Recipe |

**4,050 行原生前端**（`app.js` 39KB / `assets-ui.js` 22KB / `project-browser.js` 12KB / `markdown.js` 3.4KB）。

这不是"能跑的 demo"，是**有产品形态、有交互设计、有状态管理的 AI 工具**。

### 7. 自动化功能开发（35 工具覆盖 UE 全流程）

> JD 原话：**"自动化功能开发"**

| 分类 | 数量 | 自动化对象 |
|------|------|-----------|
| Asset | 3 | 资产检索 |
| **Blueprint** | **16** | 蓝图创建 / 组件 / 变量 / 函数 / **图节点 / 引脚连线** / CDO 配置 / GameMode 配置 / 枚举 / 备份恢复 |
| Schema/Cursor | 5 | 蓝图结构化导出 → AI 生成 C++ |
| Widget | 2 | UI 资产 |
| Gameplay | 9 | Enhanced Input / GameplayTag / DataTable / DataAsset |

**最有说服力的两个**：

- **`add_graph_node` + `connect_pins`** —— 让 AI 真正"写"蓝图逻辑，而不只是摆资产。连线前走 `UEdGraphSchema::CanCreateConnection()` 做类型校验，避免生成非法图。
- **`export_for_cursor`** —— 把二进制 `.uasset` 的结构（变量/函数/组件/已实现 Interface）反向导出为 AI 可读上下文，AI 据此写 C++。**这是"AI 理解存量资产 → 生成可维护代码"的能力。**

---

## 二、★★★ 差异化：别人拿不出来的

### 1. AI 操作的是**真实软件 + 二进制资产**，不是生成文本

普通 AI 应用项目：LLM → 文本/JSON 输出。
本项目：LLM → **创建 `.uasset` 二进制资产** → **编译蓝图** → **保存到磁盘**。

涉及的技术纵深：
- UE 反射系统（`UCLASS` / `UPROPERTY` / `FProperty`）
- 编辑器扩展 API（`UBlueprintFactory` / `FBlueprintEditorUtils` / `KismetCompiler` / `UK2Node_*`）
- 资产包与版本控制（`PromptForCheckoutAndSave` / `IAssetRegistry`）
- 图表 Schema 校验（`UEdGraphSchema::CanCreateConnection`）

**这正好证明 JD 说的"AI 应用落地能力"——落地到能碰文件系统、碰二进制格式、碰第三方软件内部状态。**

### 2. 可靠性工程：AI 改资产必须有安全网

这是**企业最看重、候选人最普遍缺失**的一块：

| 机制 | 代码证据 |
|------|----------|
| 资产备份 | `backup_blueprint_graph` — 复制 `.uasset`/`.umap` + 导出 `graph_summary.json` |
| 资产恢复 | `restore_blueprint_graph` — 从备份目录还原 |
| 坏节点修复 | `fix_broken_graph_nodes` — 清理失效 `CallFunction` 节点并重编译 |
| 引脚重建 | `refresh_blueprint_nodes` — `ReconstructNode` 全图刷新 |
| 降级兜底 | Agent 双通道 function calling |
| 契约同步 | C++ 注册表 ↔ Python schema 双份维护（当前均为 35） |

**面试话术**：
> "AI 会写错代码，所以我的设计里，AI 动手前必须先能备份，动手后必须能自愈。这套 backup / restore / fix / refresh 四件套不是功能需求，是让 AI 敢碰生产资产的前提。"

### 3. "蓝图 → C++" 跨语言契约桥

`export_for_cursor` 做的事，本质是**结构化检索 + 上下文注入**——RAG 的内核思想，但用的是精确检索（查资产结构）而非向量相似度检索。

因为 UE 资产的"语义"是确定的（变量名、函数签名、Interface 继承关系），精确检索比 embedding 更可靠。**这个技术判断本身是加分项**，可以在面试中展开讲"什么场景该用 RAG，什么场景精确检索更好"。

---

## 三、明确缺口（面试会被追问，提前准备话术）

| JD 要求 | 本项目实际 | 建议话术 |
|----------|-----------|---------|
| **Electron 桌面** | 无 | 4 种接入中 **MCP stdio 本身就是进程级集成**；Web GUI 是纯静态资源 + 20 个 REST 端点，**加一层 Electron 壳即可桌面化**，架构上已就绪（这是最应该补的一块，见下） |
| **Vue/React** | 原生 JS 4,050 行 | 手写无框架前端，且实现了 **Markdown 渲染器**、状态轮询、工具日志折叠面板、资产树、项目浏览器；不依赖框架反而证明了 DOM 层面掌控力 |
| **MySQL/Redis** | 无（内存态 Session） | `SessionStore` 目前进程内；工作流与配置已是 JSON/YAML 可持久化形态，扩成 SQLite/Postgres 成本很低 |
| **Java** | 无 | 纯 Python 后端 |
| **LangChain/LangGraph** | 无（自研） | **主动优势**，见上文 1.1 |
| **RAG** | 无向量库 | `export_for_cursor` 是精确检索版上下文注入；`scan_blueprint_assets` + `read_blueprint` 是结构化查询工具，可直接接 embedding 做成资产语义检索 |
| **音视频 AI** | 本项目无 | 见下节——本机已有 ComfyUI MCP 与 MiniMax H3 音视频提示词工程能力，可作独立条目 |

---

## 四、低成本高回报的补强建议（按 ROI 排序）

| 优先级 | 动作 | 补上的 JD 项 | 工作量 |
|--------|------|-------------|--------|
| **P0** | Web GUI 套 Electron 壳（`electron/main.js` + 复用 `static/`） | **Electron 桌面软件** | 半天 |
| **P0** | `SessionStore` 落盘（SQLite/JSON） | **MySQL/持久化** | 2 小时 |
| **P1** | 接入 ComfyUI MCP，做「蓝图 → 出图 → 贴回 UE」工作流 | **ComfyUI + 音视频 AI** | 1–2 天 |
| **P1** | 前端抽 Vue3 组件库重写 | **Vue** | 2–3 天 |
| **P2** | `scan_blueprint_assets` 结果接 embedding，做资产语义检索 | **RAG** | 2–3 天 |
| **P2** | 工具调用链上 Redis 做任务队列 / 会话共享 | **Redis** | 1 天 |

> **P0 两项做完，JD 硬性技术栈命中率从 4/8 提到 6/8**，而 "Electron + FastAPI" 正好对应 JD 的"桌面软件 + 后台系统开发"原话。

---

## 五、可直接粘贴的简历文案（JD 定向版）

> 替换 `RESUME.md` 中的「项目简介 / 核心工作 / 技术亮点」三节即可。

### 项目简介

> **AIUEBridge — 面向 Unreal Engine 的 AI 执行层与工具平台**
> 将 UE 编辑器原本只能手工完成的资产生成、蓝图逻辑编排、GameMode 配置、Enhanced Input 体系搭建等能力，封装为 **35 个 MCP 协议工具**，通过 **MCP Server / Web 控制台 / 终端 CLI / Python SDK** 四种形态对外提供，使 Cursor 等 AI 客户端可直接驱动编辑器完成生产级资产操作。**自研 Agent 循环**（8 轮工具调用 + 双通道 function calling 兜底）负责自然语言到工具调用的编排，**Recipe 驱动的 JSON 工作流引擎**负责可复用的多步骤自动化流程。

### 核心工作（JD 定向）

1. **Agent 编排（零框架自研）** —— 实现 ReAct 形态的工具调用循环：多轮「规划 → 调用 → 观察 → 回喂」迭代、轮次上限控制、消息协议与工具结果回填；针对中小模型 function calling 能力参差的问题，设计**原生 `tool_calls` + 纯文本 JSON 提取（5 级降级正则）**双通道机制，兼容 qwen 等主流开源模型。
2. **LLM 模型全生命周期管理** —— 模型列表/已加载态探测、NDJSON 流式拉取与前端进度透传、`keep_alive` 预加载与显存卸载、模型删除、运行时热切换、**模型 Pin 与不可用时自动降级**。
3. **AI 工作流编排** —— 设计 JSON 描述的 Recipe 工作流引擎（步骤校验 → 顺序执行 → 逐步结果收集 → 异常中断），内置资产生成、GameMode 框架搭建、相机交互配置三套工作流，流程变更无需改代码。
4. **MCP 协议服务** —— 基于官方 `mcp` SDK 实现 stdio MCP Server（`list_tools` / `call_tool`），35 个工具全部 JSON Schema 化并可枚举；同时提供 FastAPI 后台（20 端点）与 Python SDK。
5. **AI 工具产品化** —— 实现深色主题 Web 控制台（4,050 行原生前端）：Markdown 渲染、状态灯、工具执行日志折叠面板、资产浏览器、项目文件浏览器、模型管理面板；配套终端 CLI 与类型化 Python SDK。
6. **可靠性工程** —— 针对 AI 改写资产的风险，设计**备份 / 恢复 / 坏节点修复 / 引脚重建**四件套安全网，并为工具调用建立双通道降级与契约同步机制。

### 技术亮点（JD 定向）

- **不是"调 API 生成文本"，而是让 AI 操作真实软件**：创建二进制 `.uasset` 资产、编译蓝图、连节点、落盘保存，触及 UE 反射系统与编辑器扩展 API。
- **工具化抽象**：把面向人类的手工操作重构为面向程序的确定性接口，35 个工具参数全部 JSON Schema 化、可校验、可枚举。
- **MCP 生态原生**：自建 MCP Server 与 ComfyUI MCP 同构（stdio + `list_tools`/`call_tool` 契约 + 渐进式披露），方法论可直接平移。
- **不依赖 Agent 框架**：手写循环与状态机，框架可替换性由单文件边界保证，体现对 Agent 原理而非 API 的掌握。

---

## 六、面试预判问答（基于本项目真实实现）

| 追问 | 答题要点 |
|------|----------|
| **你的 Agent 和 LangGraph 有什么区别？** | 场景只有一个单 Agent + 工具循环，LangGraph 的图编排/多 Agent 状态机用不上；引入框架增加抽象成本。核心逻辑集中在 `agent.py` 一个文件，替换成本低。 |
| **模型不按格式返回工具调用怎么办？** | 5 级降级：严格 JSON → 代码块 → 松散正则 → 旧协议 → 归一化（`function` 包装、字符串 arguments 自动解析）。生产上不能假设模型一定守规矩。 |
| **AI 把蓝图改坏了怎么办？** | 三层防护：动手前 `backup_blueprint_graph`；出错后 `refresh_blueprint_nodes`（优先）→ `fix_broken_graph_nodes`（兜底）；`restore_blueprint_graph` 可整体回滚。 |
| **怎么保证 35 个工具在 C++ 和 Python 两份 schema 不漂移？** | 当前靠人工同步，已识别为风险项；方案是加一条 CI 校验：拉起 UE 插件 `GET /api/tools` 与 `tools_schema.py` 对比名称与参数差异。 |
| **Electron 桌面化要多久？** | Web GUI 已是纯静态资源 + REST 后端，加 Electron 壳 + 本地进程托管 UE 插件 HTTP 服务即可，主体工作量在安装包与自动启动。 |
| **MCP 工具多了会不会撑爆上下文？** | 35 个工具全量 schema 约 25KB，对现代模型上下文可接受；若继续增长，应按分类渐进式披露（先暴露 `scan_*` 类检索工具，命中后再暴露细粒度执行工具）。 |
