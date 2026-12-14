# API_BASELINE — 现有 API / MCP / CLI 契约基线

- 审计日期：2026-11-03
- 目的：冻结 AS-IS 契约，作为 PHASE 01~07 的兼容性回归基线
- 标记：**CONFIRMED** / **NOT_FOUND** / **UNKNOWN**

## 1. UE 插件 HTTP API

实现：`Source/AIUEBridge/Private/AIMCPBridge.cpp:29-51`。实际端口以 `Config/DefaultAIUEBridge.ini` 与 `mcp_server/.env` 为准：**18765**；代码默认值与文档仍写 8765，属于已知漂移。

| # | 方法 | 路径 | 请求 | 成功响应 | 失败响应 | 证据 |
|---|---|---|---|---|---|---|
| 1 | GET | `/api/health` | 无 | `200 {"status":"ok","service":"AIUEBridge","port":18765}` | — | `AIMCPBridge.cpp:73-81` |
| 2 | GET | `/api/tools` | 无 | `200 {"count":35,"tools":[{"name","description"}]}` | — | `AIMCPBridge.cpp:83-88`、`AIToolRegistry.cpp:41-56` |
| 3 | POST | `/api/tool/execute` | `{"tool":"<name>","params":{...}}` | `200 {"success":true,"message":"...","data":{...}}` | `400 {"success":false,"message":"..."}` | `AIMCPBridge.cpp:90-132` |

补充事实：

- 非法 JSON → `400 {"success":false,"message":"Invalid JSON body"}`（`AIMCPBridge.cpp:95-102`）。
- 缺少 `tool` → `400 {"success":false,"message":"Missing required field: tool"}`（`:104-111`）。
- 未知工具 → `400 {"success":false,"message":"Unknown tool: <name>"}`（`AIToolRegistry.cpp:27-38`）。
- 响应字段仅 `success/message/data`；**NOT_FOUND**：`error_code`、`operation_id`、`duration_ms`、`risk_level`、`input_schema`。
- 无鉴权、无 CORS、无请求体大小限制、无服务端超时/取消（CONFIRMED 缺失）。
- `/api/tools` 只返回 name/description；**不返回** input schema（CONFIRMED）。

## 2. Web GUI / FastAPI API

实现：`mcp_server/web_app.py`，默认 `127.0.0.1:8080`。共 21 个路由 + 1 个静态挂载。

| # | 方法 | 路径 | 请求模型 | 响应/行为 | 证据行 |
|---|---|---|---|---|---|
| 1 | GET | `/` | — | 返回 `static/index.html` | 315-317 |
| 2 | GET | `/api/status` | — | `{ue:{ok,...}, ollama:{ok,...}, ready:bool}` | 319-328 |
| 3 | GET | `/api/config` | — | `AppConfig.public_dict()` + `active_model` | 330-335 |
| 4 | GET | `/api/ollama/library` | — | 预置模型列表与 ollama.com 链接 | 337-351 |
| 5 | POST | `/api/shell/run` | `ShellRunRequest{command(1..4000)}` | 执行任意本地命令；未启用返回 403 | 353-364 |
| 6 | POST | `/api/ollama/pull` | `OllamaPullRequest{model}` | NDJSON 流式转发 | 366-374 |
| 7 | POST | `/api/ollama/delete` | `OllamaDeleteRequest{model}` | 删除本机模型 | 376-382 |
| 8 | POST | `/api/ollama/unload` | `OllamaDeleteRequest{model}` | 卸载内存模型 | 384-390 |
| 9 | POST | `/api/tool/execute` | `ToolExecuteRequest{tool,params}` | 转发 UE；UE 不在线返回 503 | 392-398 |
| 10 | POST | `/api/project/open` | `ProjectOpenRequest{path}` | 扫描并缓存项目树 | 400-406 |
| 11 | GET | `/api/project/current` | — | 当前项目树；未打开 404 | 408-410 |
| 12 | GET | `/api/project/file` | `?rel=` | 读取项目内文本文件 | 412-414 |
| 13 | POST | `/api/project/close` | — | 清空项目会话 | 416-419 |
| 14 | POST | `/api/blueprint/export-batch` | `{items:[{name,content,asset_path}],project_root}` | 写入 `{root}/Content/BP_Code/*.txt` | 421-426 |
| 15 | POST | `/api/ollama/model` | `SetOllamaModelRequest{model}` | 固定模型、预加载、清空会话 | 428-454 |
| 16 | POST | `/api/reload` | — | 重读 `.env` 并清空会话；测试模式 400 | 456-467 |
| 17 | POST | `/api/restart` | — | 异步重启进程 | 469-480 |
| 18 | GET | `/api/tools` | — | 转发 UE `/api/tools`；UE 不在线 503 | 482-488 |
| 19 | POST | `/api/chat` | `ChatRequest{message, session_id?}` | `ChatResponseModel{session_id,reply,tool_executions,error}` | 490-507 |
| 20 | POST | `/api/chat/reset` | `ResetRequest{session_id}` | `{"status":"ok"}` | 509-512 |
| 21 | GET | `/static/*` | — | `StaticFiles` 挂载 | 514 |

请求模型定义：`web_app.py:43-94`。

### 2.1 中间件与安全

| 项 | 现状 | 证据 |
|---|---|---|
| CORS | `allow_origins=[http://{WEB_HOST}:{WEB_PORT}, http://127.0.0.1:8080]`，`allow_methods/headers=*`，`allow_credentials=true` | `web_app.py:304-313` |
| 鉴权 | 无 | NOT_FOUND |
| shell | 本地默认开启；`cmd.exe /c <原始字符串>` | `config.py:57,84`、`shell_runner.py:22-32` |
| 请求体限制 | Pydantic 单字段长度限制，无全局 Body 限制 | `web_app.py:43-94` |

### 2.2 响应时间与阻塞

- `/api/chat` 在 async handler 中调用同步 `ChatSession.chat()`；内部 `httpx.Client` 同步请求 Ollama 与 UE（`agent.py:57-70,145-155`）。
- `/api/ollama/pull` 使用 `AsyncClient` 流式转发（`agent.py:354-382`），是唯一异步外部调用。
- **NOT_FOUND**：`request_id`、耗时统计、统一错误码。

### 2.3 目标 v1 接口

`docs/architecture/03_API_CONTRACTS.md` 规划的 `/api/v1/tasks`、`/api/v1/workflows`、`/api/v1/assets` 等全部 **NOT_FOUND**。PHASE 01~05 必须新增且不得替换旧 `/api/*`。

## 3. MCP Server（stdio）

实现：`mcp_server/server.py`。

| 能力 | 行为 | 证据 |
|---|---|---|
| `list_tools` | 由 `tools_schema.to_mcp_tools()` 输出 35 个工具（name/description/inputSchema） | `server.py:34-45`、`tools_schema.py:635-647` |
| `call_tool` | 先 `client.is_available()`；UE 不在线返回 `{success:false,message}`；否则同步执行 | `server.py:48-61` |
| 长任务 | 无 task_id，整条链路同步 | 同上 |

**兼容基线**：MCP 工具名、description、inputSchema 是外部契约（Cursor 等客户端），不得擅自删除/重命名。

## 4. CLI

实现：`mcp_server/nl_chat.py`。

| 参数 | 默认值 | 说明 | 证据 |
|---|---|---|---|
| `--model` | `CONFIG.ollama_model`（当前 `.env` 为 `qwen2.5:7b`） | Ollama 模型 | `nl_chat.py:18` |
| `--ollama-url` | `CONFIG.ollama_url`（`http://127.0.0.1:11434`） | Ollama 地址 | `nl_chat.py:19` |

CLI 参数属于兼容基线（FR-001/FR-003），不得删除或改名。

## 5. 兼容性冻结清单（后续阶段不得破坏）

1. UE：`GET /api/health`、`GET /api/tools`、`POST /api/tool/execute` 的路径、请求字段 `tool/params`、响应字段 `success/message/data`。
2. Web：上表 21 个路由的路径与方法；`/api/chat` 请求 `message/session_id`，响应 `session_id/reply/tool_executions/error`。
3. MCP：35 个工具名与 inputSchema 字段名。
4. CLI：`--model`、`--ollama-url`。
5. 配置键：`UE_BRIDGE_URL`、`UE_BRIDGE_TIMEOUT`、`OLLAMA_*`、`WEB_*`、`MAX_TOOL_ROUNDS`、`ENABLE_SHELL`、`SHELL_*`、`PROJECT_*`。

## 6. 实测记录

| 探测 | 结果 | 时间 |
|---|---|---|
| `127.0.0.1:18765`（UE） | 未监听 | 2026-11-03 |
| `127.0.0.1:11434`（Ollama） | 可用，`/api/tags` 返回 9 个模型 | 2026-11-03 |
| `127.0.0.1:8188`（ComfyUI） | 未监听 | 2026-11-03 |
| Web `8080` | 未启动（未探测） | 2026-11-03 |
