# 简历 — AIUEBridge 项目

> 依据 `Source/AIUEBridge/`（当前生效版本，35 个 Tool）整理
> 代码规模：C++ 3,925 行 / Python 2,535 行 / 前端 4,050 行，共约 10,500 行

---

## 项目名称

**AIUEBridge — Unreal Engine AI 执行层插件**

| 项 | 内容 |
|------|------|
| **项目周期** | 2026.07 — 至今 |
| **角色** | 架构设计 + 全栈开发（UE C++ / Python / Web 前端） |
| **技术栈** | C++17、Unreal Engine 5.3、UE Editor API、IHttpRouter、JSON、Python 3.10、FastAPI、Uvicorn、MCP 协议、Ollama、JavaScript |
| **代码量** | 24 个 C++ 文件 / 3,925 行，10 个 Python 文件 / 2,535 行，6 个前端文件 / 4,050 行 |

---

## 项目简介

将 Unreal Engine 编辑器原本只能手工完成的能力（创建蓝图、添加组件、编写蓝图逻辑、配置 GameMode、搭建 Enhanced Input 体系），封装为 **35 个可被 AI 自动调用的 HTTP 工具**，并通过 MCP 协议接入 Cursor / Ollama，使 AI 能够直接驱动编辑器完成资产生成与逻辑编排。

核心定位为三层分工：

```
AI 负责规划（Plan） → UE 负责执行（Execute） → MCP 负责通信（Protocol）
```

---

## 核心工作内容

### 1. 插件架构设计（C++，UE Editor Module）

设计并实现三层解耦架构，替代"一个函数一个 HTTP 接口"的低效写法：

| 层级 | 组件 | 职责 |
|------|------|------|
| 接入层 | `FAIMCPBridge` | 基于 UE `IHttpRouter` 绑定 3 个 REST 端点，统一 JSON 编解码 |
| 调度层 | `FAIToolRegistry` | 单例注册表，`TMap` 索引 + `TArray` 存储，支持同名覆盖注册 |
| 实现层 | 5 个工具类 | Asset / Blueprint / BlueprintSchema / Widget / Gameplay 分域实现 |

**产出**：新增一个工具的成本从"新增路由 + 新增处理函数"降低为"实现一个静态函数 + 注册一行 lambda"。

### 2. 35 个 UE 工具的完整实现

| 分类 | 数量 | 关键实现 |
|------|------|---------|
| Asset 资产 | 3 | 基于 `IAssetRegistry` 的扫描、详情、模糊搜索 |
| Blueprint 蓝图 | 16 | `UBlueprintFactory` / `FBlueprintEditorUtils` / `UK2Node_*` |
| Schema / Cursor | 5 | 蓝图资产分类梳理 + C++ `UINTERFACE` 骨架生成 |
| Widget UI | 2 | `WidgetTree` 节点装配 |
| Gameplay | 9 | Enhanced Input、GameplayTags、DataTable、DataAsset |

### 3. 蓝图图（Graph）节点级自动化 —— 核心技术攻坚

实现 `add_graph_node` 与 `connect_pins`，让 AI 具备**修改蓝图逻辑**而非仅生成静态资产的能力：

- `add_graph_node`：支持 `custom_event` / `call_function` / `variable_get` / `variable_set` 四类节点；`call_function` 通过 `FindFunctionByName` 沿父类链解析目标函数，支持跨蓝图调用
- `connect_pins`：以「节点标题 + 引脚名」定位，优先匹配 `EGPD_Output` / `EGPD_Input`，回退任意方向；连线前经 `UEdGraphSchema::CanCreateConnection()` 做**类型兼容性校验**，避免生成非法连线导致蓝图编译失败
- 连线后自动执行 `MarkBlueprintAsModified` → `CompileBlueprint` → `PromptForCheckoutAndSave`，形成闭环

同时支持关卡蓝图（`ResolveBlueprintOrLevelScript` 统一解析蓝图与 Level Script）。

### 4. 蓝图 → C++ 的自动生成流水线

设计 `export_for_cursor` 工具，将蓝图资产（变量 / 函数 / 组件 / 已实现的 Interface）导出为结构化 Markdown + JSON，落地至 `Saved/AIUEBridge/cursor_blueprint_context.md`，并附带建议的 `UPROPERTY` / `UFUNCTION(BlueprintCallable)` / `UINTERFACE` 宏。配合 `.cursor/rules/aiuebridge-cpp-codegen.mdc` 规则文件，使 AI 生成的 C++ 代码严格对齐既有蓝图契约，避免变量名与函数名臆造。

### 5. 可靠性工程：备份 / 恢复 / 修复

针对 AI 自动化可能破坏资产的风险，设计三件套：

| 工具 | 机制 |
|------|------|
| `backup_blueprint_graph` | 备份 `.uasset`/`.umap` 原始文件 + 导出图 JSON 摘要 |
| `restore_blueprint_graph` | 从备份目录还原资产 |
| `fix_broken_graph_nodes` | 清理失效的 `CallFunction` 节点并重编译 |
| `refresh_blueprint_nodes` | 对所有节点执行 `ReconstructNode` 重建引脚（优先于删节点） |

### 6. Python 通信层与四种接入方式

| 接入方式 | 入口 | 说明 |
|----------|------|------|
| MCP Server | `server.py` | MCP stdio 协议，无缝对接 Cursor |
| Web GUI | `web_app.py` | FastAPI + 20 个 REST 端点 + 深色主题前端 |
| 终端 CLI | `nl_chat.py` | 自然语言 REPL |
| Python 库 | `ue_bridge_client.py` / `asset_factory.py` | 编程接口 + 可复用 recipe 步骤编排 |

**Agent 循环**：实现 `ChatSession._process_loop()`，最多 8 轮工具调用，将每轮 `tool_calls` 的执行结果回喂给模型直至收敛；同时实现**双通道工具调用**——优先使用 Ollama 原生 `tool_calls`，并以纯文本 JSON 提取作为兜底，兼容不支持 function calling 的中小模型。

**项目文件浏览**：实现 `project_scanner.py`，直接扫描磁盘侧 UE 工程结构（跳过 `Intermediate`/`Binaries`/`Saved` 等噪声目录），使 Web GUI 具备不依赖编辑器在线的资产浏览能力。

### 7. 双层配置体系

| 层 | 机制 | 优势 |
|----|------|------|
| UE 侧 | `UAIUEBridgeSettings`（继承 `UDeveloperSettings`） | 可视化配置，暴露于 Project Settings → Plugins → AIUEBridge |
| Python 侧 | `.env` + `python-dotenv` | 通信层参数独立，支持 CLI 覆盖与运行时重载 |

端口、连接超时、模型、工具轮数等关键参数全部外置为环境变量，避免硬编码。

---

## 技术亮点

- **面向 AI 的工具化抽象**：将「面向人类的手工操作」重构为「面向程序的确定性接口」，参数全部 JSON Schema 化、可校验、可枚举（`GET /api/tools`）
- **低耦合扩展点**：单例注册表 + lambda 处理器，新增工具零框架改动
- **类型安全的图连线**：借助 `UEdGraphSchema::CanCreateConnection` 做前置校验，从源头避免 AI 生成非法蓝图
- **可回滚的自动化**：备份 / 恢复 / 修复三件套，为 AI 直接改写资产提供安全网
- **资产 → 代码闭环**：蓝图 schema 导出为 AI 上下文，实现"蓝图定义接口、C++ 承载实现"的职责分离
- **兼容性兜底设计**：原生 function calling 与文本 JSON 提取双通道并行，显著扩大可用模型范围

---

## 量化成果

| 指标 | 数值 |
|------|------|
| 暴露给 AI 的 UE 工具 | **35 个**（5 大分类） |
| 核心 C++ 代码 | 3,925 行 / 24 文件 |
| Python 通信层 | 2,535 行 / 10 文件 |
| Web 前端 | 4,050 行 / 6 文件 |
| Web GUI REST 端点 | 20 个 |
| 单文件最大模块 | `AIBlueprintTools.cpp` 1,681 行（16 个工具） |
| 工具平均 Agent 轮次上限 | 8 轮 |

---

## 项目价值

- **对开发效率**：原本需人工在编辑器中完成蓝图搭建、GameMode 配置、Input 体系接入的工作，压缩为一句自然语言指令
- **对 AI 可用性**：解决了"AI 只懂文本、不懂编辑器"这一断层，把 UE Editor API 变为 AI 的可调用工具面
- **对工程实践**：沉淀出一套"AI 操作 UE 资产"的安全范式（备份 → 操作 → 编译 → 校验 → 可回滚）

---

## 附：架构总览

```
        Cursor (MCP)          Web GUI (:8080)        终端 CLI
             │                      │                    │
             └──────────────┬───────┴────────────────────┘
                            ↓
              mcp_server (Python 通信层 · Agent · 工具循环)
                            ↓  HTTP JSON
              AIUEBridge UE 插件 (:18765)  ← 执行层核心
              FAIMCPBridge → FAIToolRegistry → 35 个工具
                            ↓
                    Unreal Engine Editor API
                            ↓
              Saved/AIUEBridge/cursor_blueprint_context.md
                            ↓
                    Cursor 生成 C++ → VS 编译 → UE 重编译
```

---

## 附：关键技术点速记

| 能力 | 使用的 UE API |
|------|--------------|
| 创建蓝图 | `UBlueprintFactory` / `FKismetEditorUtilities::CompileBlueprint` |
| 添加组件 | `USCS_Node` / `SimpleConstructionScript` |
| 添加变量 | `FBlueprintEditorUtils::AddMemberVariable` |
| 添加函数 | `UEdGraph` / `UK2Node_CustomEvent` |
| 添加节点 | `UK2Node_CallFunction` / `UK2Node_VariableGet` / `UK2Node_VariableSet` |
| 引脚连线 | `UEdGraphPin` / `UEdGraphSchema::CanCreateConnection` / `TryCreateConnection` |
| 资产检索 | `IAssetRegistry` / `FARFilter` |
| 资产保存 | `FEditorFileUtils::PromptForCheckoutAndSave` |
| HTTP 服务 | `FHttpServerModule` / `IHttpRouter` / `FHttpServerRequest` |
| 枚举资产 | `UUserDefinedEnum` |
| 枚举注册 | `UGameplayTagsManager` / `UGameMapsSettings` |
| UI 资产 | `UWidgetBlueprint` / `UWidgetTree` |
