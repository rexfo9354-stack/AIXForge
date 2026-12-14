# REPOSITORY_MAP — 仓库地图与入口基线

- 审计日期：2026-11-03
- 审计方式：只读（目录枚举、源码阅读、端口探测、依赖查询）
- 适用基线：`docs/README.md` v2.0、`.cursor/rules/00~05`
- 标记约定：**CONFIRMED**（有文件/实测证据）、**NOT_FOUND**（检索或实测不存在）、**UNKNOWN**（无法确证）

## 1. 结论摘要

| 结论 | 状态 | 证据 |
|---|---|---|
| 项目是“UE 插件 + Python 桥接层”的 AS-IS 形态 | CONFIRMED | 顶层目录、`Source/`、`mcp_server/` |
| 文档目标中的 ComfyUI / Task / Asset / Orchestrator 均不存在 | CONFIRMED | 全局检索 `comfyui/sqlite3/prompt_id/TaskStep/AssetVersion` 无代码命中 |
| UE 插件实际注册 **35** 个工具 | CONFIRMED | `AIToolRegistry.cpp` 35 个 `RegisterTool`；`tools_schema.py` 长度 35 |
| 根目录没有 `.uproject` | NOT_FOUND | 全仓 `**/*.uproject` 无结果；仅 `_StandaloneTargets/AIUEBridgeTest.uproject.bak` |
| 存在两份 UE 源码，其中 `Plugins/AIUEBridge` 为过期副本且已禁用 | CONFIRMED | `AIUEBridge.uplugin.disabled`；`AIToolRegistry.cpp` 8063B vs 根 `Source` 9838B |
| 没有任何自动化测试 | NOT_FOUND | 无 `tests/`、无 pytest 配置；`AIUEBridgeTest.cpp` 仅模块占位 |
| 不是 git 仓库，无提交基线 | CONFIRMED | `git status` 返回 `not a git repository` |

## 2. 顶层目录

| 路径 | 内容 | 状态 | 说明 |
|---|---|---|---|
| `Source/AIUEBridge/` | UE 插件主源码（Public 11 头 / Private 12 实现） | CONFIRMED | 当前功能最完整的一份 |
| `Source/AIUEBridgeTest/` | 测试工程模块（仅 1 个 .cpp + Build.cs） | CONFIRMED | 无业务逻辑、无测试 |
| `Plugins/AIUEBridge/` | 插件副本（含 Binaries/Config/Source） | CONFIRMED | `AIUEBridge.uplugin.disabled`，源码明显落后 |
| `_StandaloneTargets/` | `AIUEBridgeTest.Target.cs`、`AIUEBridgeTestEditor.Target.cs`、`.uproject.bak` | CONFIRMED | 项目描述文件被移动/备份，根目录缺失 `.uproject` |
| `mcp_server/` | Python Web GUI、Agent、MCP、CLI、Shell、项目扫描、recipes | CONFIRMED | 单进程同步实现 |
| `Config/` | UE 项目配置；`DefaultAIUEBridge.ini` 端口 18765 | CONFIRMED | 另有 `Layouts/` |
| `Content/` | UE 资产（BP/Input 等） | CONFIRMED | 平台不管理，仅 UE 权威 |
| `docs/` | 设计、需求、架构、实施阶段、验收、安全、运维 | CONFIRMED | 无 `docs/audit/`，本次新增 |
| `.cursor/rules/` | 6 条 alwaysApply 规则 | CONFIRMED | 00 baseline ~ 05 phase discipline |
| `Binaries/Win64/` | 已编译 `UnrealEditor-AIUEBridge.dll`（2026-09-08） | CONFIRMED | 说明曾成功编译 |
| `Intermediate/`、`Saved/`、`DerivedDataCache/`、`.vs/` | 生成物 | CONFIRMED | 不应纳入业务审计 |
| `README.md`、`PROJECT_ANALYSIS.md`、`RESUME*.md`、`JD_MATCH_ANALYSIS.md` | 说明/分析文档 | CONFIRMED | README 中工具数与端口已过期 |

## 3. 入口与启动方式

| 入口 | 文件 | 启动条件 | 端口/协议 | 状态 |
|---|---|---|---|---|
| UE 插件 HTTP | `Source/AIUEBridge/Private/AIUEBridgeModule.cpp` | UE 5.3 Editor 加载项目 | HTTP `18765`（实际 INI/`.env`） | CONFIRMED |
| Web GUI | `mcp_server/web_app.py` | `python web_app.py` | HTTP `127.0.0.1:8080` | CONFIRMED |
| 自然语言 CLI | `mcp_server/nl_chat.py` | `python nl_chat.py` | 调用 Ollama + UE | CONFIRMED |
| MCP stdio Server | `mcp_server/server.py` | `python server.py` | stdio | CONFIRMED |
| 脚本化资产 | `mcp_server/scripts/create_assets.py` | 读取 `recipes/*.json` | 调用 UE | CONFIRMED |
| 浏览器静态页 | `mcp_server/static/index.html`、`app.js` 等 | 由 Web 挂载 `/static` | HTTP | CONFIRMED |
| 单元/集成测试 | — | — | — | NOT_FOUND |

### 3.1 UE 启动链

```
UE Editor
→ FAIUEBridgeModule::StartupModule()
→ FAIToolRegistry::RegisterAllTools()            // 35 tools
→ UAIUEBridgeSettings::MCPPort / bAutoStartServer
→ FAIMCPBridge::Start(Port)
→ FHttpServerModule::StartAllListeners()
```

证据：`Source/AIUEBridge/Private/AIUEBridgeModule.cpp:12-41`、`AIUEBridgeSettings.h:15-21`、`Config/DefaultAIUEBridge.ini:1-3`。

### 3.2 Python 启动链

```
uvicorn(web_app:app)
→ FastAPI 路由
→ ChatSession.chat()
→ Ollama POST /api/chat (function calling)
→ UEBridgeClient.execute()
→ UE POST /api/tool/execute
→ FAIToolRegistry::ExecuteTool()
→ AssetRegistry / UnrealEd / UMGEditor / Kismet / AssetTools
```

证据：`mcp_server/web_app.py:490-507`、`mcp_server/agent.py:45-70,157-211`、`mcp_server/ue_bridge_client.py:36-51`、`Source/AIUEBridge/Private/AIMCPBridge.cpp:90-132`。

## 4. 调用关系

| 调用方 | 被调用方 | 方式 | 证据 |
|---|---|---|---|
| 浏览器 | Web GUI `/api/chat`、`/api/status` 等 | HTTP | `web_app.py:315-514` |
| Web GUI | Ollama | `httpx.Client` 同步 | `agent.py:57-70` |
| Web GUI / CLI / MCP | UE 插件 | `httpx.Client` 同步 | `ue_bridge_client.py:19-56` |
| MCP 客户端 | `server.py` | stdio | `server.py:34-61` |
| UE HTTP | `FAIToolRegistry` | 直接函数调用 | `AIMCPBridge.cpp:125` |
| Tool 实现 | UE Editor API | 同线程直接调用 | `AIAssetTools.cpp`、`AIBlueprintTools.cpp` 等 |

## 5. 持久化与生成物

| 数据 | 位置/载体 | 状态 | 说明 |
|---|---|---|---|
| 对话会话 | `SessionStore` 内存字典 | CONFIRMED | 进程重启即丢失；无 DB |
| 任务/步骤/事件 | — | NOT_FOUND | 文档 PHASE 02 目标 |
| 资产登记/版本 | — | NOT_FOUND | 文档 PHASE 03 目标 |
| Workflow Registry | — | NOT_FOUND | 文档 PHASE 01 目标 |
| Cursor 上下文导出 | `Saved/AIUEBridge/cursor_blueprint_context.md/.json` | CONFIRMED（代码内） | 由 `export_for_cursor` 写入 |
| 蓝图备份 | `Saved/AIUEBridge/blueprint_backups/` | CONFIRMED（代码内） | 由 `backup_blueprint_graph` 写入 |
| UE 日志 | `Saved/Logs/` | CONFIRMED | UE 侧日志，无 request_id |
| 蓝图代码导出 | `{project_root}/Content/BP_Code/*.txt` | CONFIRMED | `/api/blueprint/export-batch` 写入 |

## 6. 重复与失效代码

| 项 | 证据 | 影响 |
|---|---|---|
| `Plugins/AIUEBridge/Source/` 是旧副本 | `AIToolRegistry.cpp` 8063B，仅注册早期工具；根 `Source` 9838B，35 工具 | 误改副本会导致编译结果与源码不一致 |
| `Plugins/AIUEBridge/AIUEBridge.uplugin.disabled` | 文件后缀 `.disabled` | 该副本当前不参与加载；根 `.uplugin` 与根 `Source` 的加载关系待确认 |
| 缺少根 `.uproject` | 仅 `_StandaloneTargets/AIUEBridgeTest.uproject.bak` | 无法按 README“双击 uproject”启动；编译目标与模块归属需人工确认 |
| `README.md` 工具数 28、端口 8765 | `README.md:7`、`README.md:721-745` | 与实测 35 / 18765 不一致 |
| `mcp_server/README.md` 工具数 28/21、端口 8765 | `mcp_server/README.md:16,29-30` | 同上 |
| `docs/architecture/05_UNREAL.md` 写 MCPPort 18765 | `05_UNREAL.md:4` | 与 README 8765 不一致；实际 INI 为 18765 |
| README 引用的 `docs/CURSOR_CPP_CODEGEN.md`、`docs/GAME_MODE_SETUP.md` | `README.md:497-499` | 文件不存在，链接失效（NOT_FOUND） |

## 7. 审计边界

- 未修改任何业务代码、依赖或配置。
- 未启动 UE 编辑器；端口 `18765` 实测未监听，因此“运行时线程 ID、真实工具返回”标记为 UNKNOWN。
- ComfyUI `8188` 实测未监听，安装位置/版本为 UNKNOWN。
- Ollama `11434` 实测可用；已安装模型见 `DEPENDENCY_CONFIG.md`。
