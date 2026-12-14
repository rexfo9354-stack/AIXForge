# AIUEBridge

> Unreal Engine AI 执行层插件 — 将 UE 编辑器能力封装为 AI 可调用的 HTTP 工具集。

**引擎版本**：UE 5.3+（已在 5.7 实测）  
**模块类型**：Editor（仅编辑器内可用）  
**Tool 数量**：**41 个**  
**默认端口**：UE 插件 `18765` / Web GUI `8080`

---

## 目录

- [核心定位](#核心定位)
- [整体架构](#整体架构)
- [安装与启动](#安装与启动)
- [配置说明](#配置说明)
- [Web GUI 操作指南](#web-gui-操作指南)
- [Cursor C++ 代码生成](#cursor-c-代码生成)
- [使用方法](#使用方法)
- [功能列表（Tools）](#功能列表tools)
- [Tool 速查表](#tool-速查表)
- [HTTP API 参考](#http-api-参考)
- [对外集成](#对外集成)
- [典型使用场景](#典型使用场景)
- [能力边界](#能力边界)
- [项目结构](#项目结构)
- [常见问题](#常见问题)

---

## 核心定位

AIUEBridge 是 Unreal Engine 内部的 **AI 执行引擎（Execution Layer）**：

- 它 **不是** AI，也 **不是** MCP Server
- 它是 **UE 内部能力 → 可被 AI 调用的工具层**
- 所有资产/蓝图操作均通过 **UE Editor API** 在编辑器内真正执行

```
AI 负责规划（Plan）
UE 负责执行（Execute）
MCP 负责通信（Protocol）
```

---

## 整体架构

```
浏览器 Web GUI (:8080) / Cursor MCP / 终端 CLI / curl
        ↓
mcp_server（Python，可选）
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

## 安装与启动

### 环境要求

- Unreal Engine **5.3+**（仓库当前随 5.7 编译验证）
- Visual Studio 2022（含「使用 C++ 的游戏开发」工作负载）
- Windows 64-bit

### C++ 编译路径要求（重要）

UE/MSVC 不能在含非 ASCII 字符的工程路径下编译：UBT 生成的 `.rsp` 为 UTF-8，而 cl.exe 按系统 ANSI 代码页（936/GBK）解析，中文目录名会被读成乱码并报 `c1xx: fatal error C1083`。

本仓库实际路径 `D:\软件\AIUEBridge_SingleWorkstation\AIUEBridge` 含中文，因此 C++ 编译统一通过 ASCII 目录联接执行（已创建，重启后仍有效）：

```
D:\AIUEBridgeBuild  →  D:\软件\AIUEBridge_SingleWorkstation\AIUEBridge
```

```bat
"%UE_5.3%\Engine\Build\BatchFiles\Build.bat" AIUEBridgeTestEditor Win64 Development ^
    -Project="D:\AIUEBridgeBuild\AIUEBridgeTest.uproject" -WaitMutex
```

直接对中文路径执行构建必然失败；纯资产/蓝图操作与前端服务不受此限制。

### 方式一：使用测试工程（推荐）

1. 双击打开 `AIUEBridgeTest.uproject`
2. 提示生成 VS 工程时选择 **Yes**
3. 提示编译 `AIUEBridge` 插件时选择 **Yes**
4. 若缺少 HTTPServer 插件：`Edit → Plugins → 搜索 "HTTP Server" → 启用 → 重启编辑器`

### 方式二：安装到已有项目

1. 复制插件目录：

   ```
   AIUEBridge/Plugins/AIUEBridge  →  YourProject/Plugins/AIUEBridge
   ```

2. 在目标项目 `.uproject` 中启用依赖插件：

   ```json
   {
     "Plugins": [
       { "Name": "AIUEBridge",     "Enabled": true },
       { "Name": "HTTPServer",     "Enabled": true },
       { "Name": "EnhancedInput",  "Enabled": true },
       { "Name": "GameplayTags",   "Enabled": true }
     ]
   }
   ```

3. 重新生成 VS 工程并编译

### 启动验证

编辑器启动后，Output Log 中应出现：

```
LogAIUEBridge: AIUEBridge MCP server started on port 18765
LogAIUEBridge: AIUEBridge execution layer initialized (UE 5.3+)
```

命令行验证：

```bash
curl http://127.0.0.1:18765/api/health
curl http://127.0.0.1:18765/api/tools
```

---

## 配置说明

项目配置分三层：**UE 插件**、**Python Web/CLI**、**Cursor（可选）**。修改端口时需保持 UE 与 Python 侧地址一致。

### 配置总览

| 层级 | 配置文件 / 入口 | 作用 | 修改后需重启 |
|------|-----------------|------|-------------|
| UE 插件 | Project Settings → Plugins → AIUEBridge | HTTP 服务端口、是否自动启动 | 重启 UE 编辑器 |
| UE 插件 INI | `Config/DefaultAIUEBridge.ini` | 同上（项目级持久化） | 重启 UE 编辑器 |
| Python | `mcp_server/.env` | Web 端口、Ollama、UE 地址、Agent 行为 | 重启 `web_app.py` |
| Python 模板 | `mcp_server/.env.example` | 配置项说明与默认值参考 | — |
| Cursor（可选） | `.cursor/mcp.json` | MCP Server 路径与环境变量 | 重启 Cursor |

### 端口对应关系

| 服务 | 默认端口 | 配置项 | 访问地址 |
|------|----------|--------|----------|
| UE 插件 HTTP | `18765` | `MCPPort` / `UE_BRIDGE_URL` | `http://127.0.0.1:18765` |
| Web GUI | `8080` | `WEB_PORT` | `http://127.0.0.1:8080` |
| Ollama | `11434` | `OLLAMA_URL` | `http://127.0.0.1:11434` |

> **重要**：若修改 UE 的 `MCPPort`，必须同步修改 `mcp_server/.env` 中的 `UE_BRIDGE_URL`（例如改为 `http://127.0.0.1:9000`）。

---

### 一、UE 插件配置

#### 方式 A：编辑器 Project Settings（推荐）

1. 打开 UE 编辑器并加载含 AIUEBridge 的项目
2. 菜单：**Edit → Project Settings**
3. 左侧：**Plugins → AIUEBridge**

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| **MCP Port** | 整数 (1024–65535) | `18765` | 插件 HTTP 服务监听端口，供 Web/CLI/MCP 调用 |
| **Auto Start Server** | 布尔 | `true` | 编辑器启动时是否自动开启 HTTP 服务；设为 `false` 则插件加载但不监听端口 |

#### 方式 B：INI 文件

编辑项目或插件目录下的 `Config/DefaultAIUEBridge.ini`：

```ini
[/Script/AIUEBridge.AIUEBridgeSettings]
MCPPort=18765
bAutoStartServer=True
```

插件自带默认配置：`Plugins/AIUEBridge/Config/DefaultAIUEBridge.ini`。

#### 验证 UE 配置生效

Output Log 中应出现：

```
LogAIUEBridge: AIUEBridge HTTP server started on port 18765
LogAIUEBridge: AIUEBridge execution layer initialized (UE 5.3+)
```

命令行验证：

```bash
curl http://127.0.0.1:18765/api/health
# 期望返回: {"status":"ok","service":"AIUEBridge","port":18765}
```

---

### 二、Python 配置（`mcp_server/.env`）

#### 创建配置文件

```bash
cd mcp_server
copy .env.example .env    # Windows
# cp .env.example .env    # Linux/macOS
```

#### 完整配置项

| 变量 | 默认值 | 必填 | 说明 |
|------|--------|------|------|
| `UE_BRIDGE_URL` | `http://127.0.0.1:18765` | 是 | UE 插件 HTTP 根地址，**须与 MCPPort 一致** |
| `UE_BRIDGE_TIMEOUT` | `60` | 否 | 调用 UE Tool 的超时时间（秒），复杂操作建议 `90`–`120` |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | 是 | Ollama API 地址 |
| `OLLAMA_MODEL` | `qwen2.5:7b` | 是 | 默认 LLM 模型，需支持 function calling |
| `OLLAMA_TIMEOUT` | `120` | 否 | Ollama 单次请求超时（秒） |
| `WEB_HOST` | `127.0.0.1` | 否 | Web GUI 绑定地址；`0.0.0.0` 允许局域网访问 |
| `WEB_PORT` | `8080` | 否 | Web GUI 端口 |
| `WEB_DEBUG` | `false` | 否 | `true` 启用 uvicorn 热重载（开发用） |
| `MAX_TOOL_ROUNDS` | `8` | 否 | 单轮对话最多连续 Tool 调用次数 |
| `SYSTEM_PROMPT` | （内置） | 否 | 自定义 Agent 系统提示词，留空用默认 |

#### 配置示例

```ini
# UE 插件（端口与 Project Settings 中 MCPPort 一致）
UE_BRIDGE_URL=http://127.0.0.1:18765
UE_BRIDGE_TIMEOUT=90

# Ollama
OLLAMA_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen2.5:7b
OLLAMA_TIMEOUT=120

# Web GUI
WEB_HOST=127.0.0.1
WEB_PORT=8080
WEB_DEBUG=false

# Agent
MAX_TOOL_ROUNDS=8
```

#### 命令行覆盖（不改 .env）

```bash
# Web GUI
python web_app.py --host 127.0.0.1 --port 8080 --reload

# 终端 CLI
python nl_chat.py --model llama3.1:8b --ollama-url http://127.0.0.1:11434
```

---

### 三、Cursor 配置（可选）

复制 `.cursor/mcp.json.example` 为 `.cursor/mcp.json`：

```json
{
  "mcpServers": {
    "aiue-bridge": {
      "command": "python",
      "args": ["C:/Users/你的用户名/Desktop/AIUEBridge/mcp_server/server.py"],
      "env": {
        "UE_BRIDGE_URL": "http://127.0.0.1:18765"
      }
    }
  }
}
```

| 字段 | 说明 |
|------|------|
| `command` | Python 解释器；使用 venv 时改为 `.venv/Scripts/python.exe` 绝对路径 |
| `args` | `server.py` 的**绝对路径** |
| `env.UE_BRIDGE_URL` | 与 UE `MCPPort` 对应 |

修改后**重启 Cursor** 生效。

---

## Web GUI 操作指南

Web GUI 是推荐的图形化入口：在浏览器中用自然语言操作 UE，无需 Cursor。

### 访问地址

| 环境 | 地址 | 说明 |
|------|------|------|
| 本机默认 | **http://127.0.0.1:8080** | `WEB_HOST=127.0.0.1` 且 `WEB_PORT=8080` |
| 自定义端口 | `http://127.0.0.1:<WEB_PORT>` | 修改 `.env` 中 `WEB_PORT` 后重启服务 |
| 局域网 | `http://<本机IP>:8080` | 需设置 `WEB_HOST=0.0.0.0` |

### 启动步骤（完整流程）

```bash
# 步骤 1：启动 UE 编辑器
# 打开 AIUEBridgeTest.uproject，确认 Output Log 有 HTTP server started

# 步骤 2：启动 Ollama（若未运行）
ollama serve
ollama pull qwen2.5:7b

# 步骤 3：配置 Python（首次）
cd mcp_server
copy .env.example .env
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 步骤 4：启动 Web 服务
python web_app.py

# 步骤 5：打开浏览器
# 访问 http://127.0.0.1:8080
```

终端启动成功时会显示：

```
========================================================
  AIUEBridge Web GUI
========================================================
  打开浏览器: http://127.0.0.1:8080
  UE Bridge  : http://127.0.0.1:18765
  Ollama     : http://127.0.0.1:11434  模型: qwen2.5:7b
========================================================
```

### 页面布局

```
┌─────────────────────────────────────────────────────────────┐
│  AIUEBridge — UE AI 控制台                                   │
├──────────────┬──────────────────────────────────────────────┤
│  左侧面板     │  主聊天区                                      │
│              │  ┌────────────────────────────────────────┐  │
│  ● UE 插件    │  │  AI 欢迎消息 / 对话历史                  │  │
│  ● Ollama    │  └────────────────────────────────────────┘  │
│  [刷新状态]   │                                              │
│              │  ┌─ 工具执行日志（可展开）──────────────────┐  │
│  配置信息     │  │  ✓ create_blueprint / 参数 / 结果       │  │
│  UE 地址     │  └────────────────────────────────────────┘  │
│  Ollama 地址 │  ┌────────────────────────────────────────┐  │
│  模型名      │  │  输入框                          [发送]  │  │
│              │  └────────────────────────────────────────┘  │
│  快捷指令     │                                              │
│  [列出蓝图]   │  Session ID 显示于标题栏右侧                  │
│  [创建蓝图]   │                                              │
│  [搜索Player] │                                              │
│              │                                              │
│  [清空对话]   │                                              │
└──────────────┴──────────────────────────────────────────────┘
```

### 界面区域说明

| 区域 | 位置 | 功能 |
|------|------|------|
| **连接状态** | 左侧顶部 | 显示 UE 插件、Ollama 是否已连接；绿点=正常，红点=异常 |
| **刷新状态** | 左侧 | 手动检测连接；页面每 15 秒自动刷新 |
| **配置信息** | 左侧 | 只读展示当前 `UE_BRIDGE_URL`、Ollama 地址、模型名（来自 `.env`） |
| **快捷指令** | 左侧 | 一键填入常用指令并发送 |
| **清空对话** | 左侧底部 | 清除当前 Session 对话历史（不影响 UE 资产） |
| **对话区** | 中间 | 用户与 AI 的消息；AI 回复可带「执行了 N 个 UE 工具」徽章 |
| **工具执行日志** | 对话区下方 | 展示每次 Tool 调用的名称、参数、JSON 结果 |
| **输入框** | 底部 | 输入自然语言；`Enter` 发送，`Shift+Enter` 换行 |
| **Session ID** | 标题栏右侧 | 当前会话标识，刷新页面后仍保留（localStorage） |

### 基本操作

#### 1. 检查连接

打开页面后查看左侧状态：

- **UE 插件：已连接** — 可执行创建蓝图等操作
- **UE 插件：未连接** — 先启动 UE 并加载 AIUEBridge
- **Ollama：已连接** — 可进行自然语言对话
- **Ollama：未连接** — 运行 `ollama serve` 并拉取模型

#### 2. 发送自然语言指令

在底部输入框输入，点击 **发送** 或按 **Enter**：

```
在 /Game/Test 下创建一个名为 BP_Hero 的 Actor 蓝图
```

```
给 /Game/Test/BP_Hero 添加 StaticMeshComponent，名字叫 Mesh
```

```
列出 /Game 目录下所有蓝图
```

#### 3. 使用快捷指令

点击左侧芯片按钮，自动发送预设指令：

| 按钮 | 等效指令 |
|------|----------|
| 列出蓝图 | `列出 /Game 目录下所有蓝图资产` |
| 创建蓝图 | `在 /Game/Test 下创建一个名为 BP_Demo 的 Actor 蓝图` |
| 搜索 Player | `搜索名称包含 Player 的资产` |

#### 4. 查看 Tool 执行详情

- AI 回复下方出现 **「⚙ 执行了 N 个 UE 工具」** 时，点击可展开日志
- 或操作后底部 **工具执行日志** 面板自动显示
- 日志包含：Tool 名称、参数 JSON、UE 返回结果、成功/失败标记

#### 5. 清空对话

点击 **清空对话**：清除当前 Session 消息，可开始新话题（UE 中已创建的资产不受影响）。

### Web 服务 API（供二次开发）

Web GUI 后端由 `web_app.py`（FastAPI）提供：

| 方法 | 路径 | 说明 |
|------|------|------|
| `GET` | `/` | 聊天页面 HTML |
| `GET` | `/api/status` | UE + Ollama 连接状态 |
| `GET` | `/api/config` | 当前公开配置（不含敏感信息） |
| `GET` | `/api/tools` | 转发 UE 插件 Tool 列表 |
| `POST` | `/api/chat` | 自然语言对话（body: `{message, session_id?}`） |
| `POST` | `/api/chat/reset` | 清空 Session（body: `{session_id}`） |

**对话请求示例**：

```bash
curl -X POST http://127.0.0.1:8080/api/chat \
  -H "Content-Type: application/json" \
  -d "{\"message\":\"在 /Game/Test 创建 BP_Demo 蓝图\"}"
```

**状态检查示例**：

```bash
curl http://127.0.0.1:8080/api/status
# {"ue":{"ok":true,...},"ollama":{"ok":true,...},"ready":true}
```

### Web GUI 故障排查

| 现象 | 可能原因 | 处理 |
|------|----------|------|
| 页面打不开 | Web 服务未启动 | 运行 `python web_app.py` |
| 8080 端口被占用 | 其他程序占用 | 修改 `.env` 中 `WEB_PORT` 或 `--port` 参数 |
| UE 显示未连接 | 编辑器未开 / 插件未加载 | 打开 UE，确认 Output Log 有 HTTP started |
| Ollama 显示未连接 | Ollama 未运行 | `ollama serve` |
| 发送后长时间无响应 | 模型慢或 Tool 多 | 增大 `OLLAMA_TIMEOUT` / `UE_BRIDGE_TIMEOUT` |
| AI 不执行 UE 操作 | 模型不支持 function calling | 换 `qwen2.5:7b` 或 `llama3.1` |
| 修改 .env 不生效 | 未重启 Web 服务 | 停止 `web_app.py` 后重新启动 |

更详细的 Web / Python 说明见 [mcp_server/README.md](mcp_server/README.md)。

---

## Cursor C++ 代码生成

将 UE 蓝图/接口/Input 映射等资产梳理为 Cursor 可理解的 Markdown + JSON，驱动 C++ 编写。

### 流程

```
scan_blueprint_assets  →  项目资产清单
export_for_cursor      →  Saved/AIUEBridge/cursor_blueprint_context.md
Cursor @引用 / MCP     →  生成 Source/*.h / *.cpp
UE 编译                →  原生类与蓝图协作
```

### 新增 Tool

| Tool | 说明 |
|------|------|
| `scan_blueprint_assets` | 梳理 Blueprint / Interface / Widget / Enum / Struct / Input / DataTable |
| `read_blueprint_interface` | 读取 BPI + C++ `UINTERFACE` 骨架 |
| `create_blueprint_interface` | 创建 Blueprint Interface |
| `add_interface_function` | 向 BPI 添加函数 |
| `export_for_cursor` | 导出 Cursor 上下文（Markdown + JSON） |

### 快速示例

```bash
# 导出 Cursor 上下文
curl -X POST http://127.0.0.1:18765/api/tool/execute \
  -H "Content-Type: application/json" \
  -d "{\"tool\":\"export_for_cursor\",\"params\":{\"path\":\"/Game\",\"write_to_file\":true}}"
```

输出文件：
- `Saved/AIUEBridge/cursor_blueprint_context.md` — 在 Cursor 中 `@` 引用
- `Saved/AIUEBridge/cursor_blueprint_context.json` — 完整 schema

实现说明见 [mcp_server/README.md](mcp_server/README.md) 与 [docs/design/02_SYSTEM_ARCHITECTURE.md](docs/design/02_SYSTEM_ARCHITECTURE.md)  
一键 GameMode：见 [mcp_server/README.md](mcp_server/README.md) 中的「GameMode 配置」小节  
Cursor 规则：`.cursor/rules/aiuebridge-cpp-codegen.mdc`

---

## 使用方法

### 基本调用流程

1. 启动 UE 编辑器并加载含 AIUEBridge 的项目
2. 确认 HTTP 服务已在 `18765` 端口运行
3. 向 `/api/tool/execute` 发送 JSON 请求
4. 解析返回的 JSON 结果

### 请求格式

```http
POST http://127.0.0.1:18765/api/tool/execute
Content-Type: application/json

{
  "tool": "<tool_name>",
  "params": {
    "<param_key>": "<param_value>"
  }
}
```

### 响应格式

```json
{
  "success": true,
  "message": "操作说明（可选）",
  "data": {
    "...": "具体返回数据"
  }
}
```

失败时 `success` 为 `false`，`message` 包含错误原因。

### 完整示例：创建蓝图并添加组件

**Step 1 — 创建蓝图**

```bash
curl -X POST http://127.0.0.1:18765/api/tool/execute \
  -H "Content-Type: application/json" \
  -d "{\"tool\":\"create_blueprint\",\"params\":{\"name\":\"BP_Enemy\",\"path\":\"/Game/Characters\",\"parent_class\":\"Actor\"}}"
```

**Step 2 — 添加 StaticMesh 组件**

```bash
curl -X POST http://127.0.0.1:18765/api/tool/execute \
  -H "Content-Type: application/json" \
  -d "{\"tool\":\"add_component\",\"params\":{\"asset_path\":\"/Game/Characters/BP_Enemy\",\"component_class\":\"StaticMeshComponent\",\"component_name\":\"Mesh\"}}"
```

**Step 3 — 读取蓝图结构确认**

```bash
curl -X POST http://127.0.0.1:18765/api/tool/execute \
  -H "Content-Type: application/json" \
  -d "{\"tool\":\"read_blueprint\",\"params\":{\"asset_path\":\"/Game/Characters/BP_Enemy\"}}"
```

### 资产路径说明

- 支持完整路径：`/Game/Blueprints/BP_Test.BP_Test`
- 支持包路径（自动补全）：`/Game/Blueprints/BP_Test`
- 路径分隔符支持 `/` 和 `\`

---

## 功能列表（Tools）

共 **41 个 Tool**，分 **五** 大模块。

### 一、资产管理（AssetTools）

| Tool | 说明 | 参数 |
|------|------|------|
| `list_assets` | 扫描指定路径下的 UE 资产 | `path`（默认 `/Game`）、`recursive`（默认 `true`）、`class_filter`（可选） |
| `get_asset_info` | 获取单个资产详情 | `asset_path`（必填） |
| `search_assets` | 按名称或路径模糊搜索 | `query`（必填）、`path`（默认 `/Game`） |

---

### 二、蓝图系统（BlueprintTools）

| Tool | 说明 | 参数 |
|------|------|------|
| `create_blueprint` | 创建 Actor 等蓝图资产 | `name`（必填）、`path`、`parent_class`（默认 `Actor`） |
| `read_blueprint` | 解析蓝图结构（含接口、C++ 提示） | `asset_path`（必填） |
| `add_component` | 向蓝图添加组件 | `asset_path`、`component_class`、`component_name` |
| `add_variable` | 添加成员变量 | `asset_path`、`var_name`、`var_type`（默认 `bool`） |
| `add_function` | 添加函数 Graph | `asset_path`、`function_name` |
| `compile_blueprint` | 编译蓝图 | `asset_path` |
| `configure_game_mode` | 配置 GameMode Classes 默认类 | `asset_path`、各类 class 参数 |
| `set_project_default_game_mode` | 写入项目 Maps & Modes 默认 GameMode | `game_mode_path`、`game_default_map`（可选） |
| `set_blueprint_defaults` | 设置蓝图 Class Defaults（CDO）属性 | `asset_path`、`properties` |

**`read_blueprint` 增强返回字段**：

```json
{
  "name": "BP_Enemy",
  "kind": "Blueprint",
  "parent_class": "Character",
  "components": [...],
  "variables": [...],
  "functions": [...],
  "event_graphs": [...],
  "implemented_interfaces": [{ "name": "BPI_Interactable", "path": "..." }],
  "cpp_class_skeleton": "UCLASS(BlueprintType)\nclass ABP_Enemy : public ACharacter\n{ ... };"
}
```

**支持的 `var_type`**：`bool` / `byte` / `int` / `int64` / `float` / `string` / `name` / `text` / `vector` / `rotator` / `transform`

---

### 三、蓝图梳理与 Cursor 代码生成（BlueprintSchemaTools）⭐

| Tool | 说明 | 参数 |
|------|------|------|
| `scan_blueprint_assets` | 分类梳理项目蓝图相关资产 | `path`、`recursive`、`include_details` |
| `read_blueprint_interface` | 读取 BPI 函数 + C++ `UINTERFACE` 骨架 | `asset_path` |
| `create_blueprint_interface` | 创建 Blueprint Interface | `name`、`path`（默认 `/Game/Interfaces`） |
| `add_interface_function` | 向 BPI 添加函数 | `asset_path`、`function_name` |
| `export_for_cursor` | 导出 Cursor 可读 Markdown/JSON | `path`、`asset_path`（可选）、`format`、`write_to_file`、`max_assets` |

**`scan_blueprint_assets` 返回分类**：

```json
{
  "blueprints": [...],
  "interfaces": [...],
  "widget_blueprints": [...],
  "enums": [...],
  "structs": [...],
  "input_actions": [...],
  "input_mappings": [...],
  "data_tables": [...],
  "total_count": 42
}
```

**`export_for_cursor` 输出文件**（`write_to_file: true`）：

| 文件 | 用途 |
|------|------|
| `Saved/AIUEBridge/cursor_blueprint_context.md` | Cursor 中 `@` 引用，驱动 C++ 编写 |
| `Saved/AIUEBridge/cursor_blueprint_context.json` | 完整机器可读 schema |

---

### 四、UI 系统（WidgetTools）

| Tool | 说明 | 参数 |
|------|------|------|
| `create_widget` | 创建 Widget Blueprint（含 Canvas 根节点） | `name`（必填）、`path`（默认 `/Game/UI`） |
| `add_widget_node` | 向 Widget 树添加节点 | `asset_path`、`widget_name`（必填）、`widget_class`（默认 `TextBlock`）、`parent_name`（可选，默认根节点） |

---

### 五、玩法 / 数据系统（GameplayTools）

| Tool | 说明 | 参数 |
|------|------|------|
| `create_input_action` | 创建 Enhanced Input Action | `name`（必填）、`path`（默认 `/Game/Input`）、`value_type`（`Boolean`/`Axis1D`/`Axis2D`/`Axis3D`） |
| `read_input_action` | 读取 Input Action 配置 | `asset_path` |
| `create_input_mapping` | 创建 Input Mapping Context | `name`（必填）、`path`（默认 `/Game/Input`） |
| `read_input_mapping` | 读取 IMC 按键绑定 | `asset_path` |
| `add_input_mapping` | 向 IMC 添加 Action↔Key | `mapping_context_path`、`action_path`、`key` |
| `remove_input_mapping` | 从 IMC 删除绑定 | `mapping_context_path`、`action_path`、`key`（可选） |
| `create_gameplay_tag` | 注册 Gameplay Tag | `tag`（必填，如 `Ability.Attack`） |
| `create_datatable` | 创建 DataTable | `name`（必填）、`path`（默认 `/Game/Data`）、`row_struct`（默认 `TableRowBase`） |
| `create_dataasset` | 创建 DataAsset | `name`（必填）、`path`、`asset_class` |

---

## Tool 速查表

| # | Tool | 模块 | 一句话 |
|---|------|------|--------|
| 1 | `list_assets` | Asset | 扫描 Content 资产 |
| 2 | `get_asset_info` | Asset | 单个资产详情 |
| 3 | `search_assets` | Asset | 模糊搜索资产 |
| 4 | `create_blueprint` | Blueprint | 创建蓝图 |
| 5 | `read_blueprint` | Blueprint | 读取蓝图结构 + C++ 骨架 |
| 6 | `add_component` | Blueprint | 添加组件 |
| 7 | `add_variable` | Blueprint | 添加变量 |
| 8 | `add_function` | Blueprint | 添加函数 |
| 9 | `compile_blueprint` | Blueprint | 编译蓝图 |
| 10 | `configure_game_mode` | Blueprint | 配置 GameMode Classes |
| 11 | `set_project_default_game_mode` | Blueprint | 项目默认 GameMode |
| 12 | `set_blueprint_defaults` | Blueprint | 设置蓝图 CDO 属性 |
| 13 | `scan_blueprint_assets` | Schema | 分类梳理蓝图/接口/Input 等 |
| 14 | `read_blueprint_interface` | Schema | 读取 BPI |
| 15 | `create_blueprint_interface` | Schema | 创建 Blueprint Interface |
| 16 | `add_interface_function` | Schema | BPI 添加函数 |
| 17 | `export_for_cursor` | Schema | 导出 Cursor C++ 上下文 |
| 18 | `create_widget` | Widget | 创建 Widget Blueprint |
| 19 | `add_widget_node` | Widget | 添加 UI 节点 |
| 20 | `create_input_action` | Gameplay | 创建 Input Action |
| 21 | `read_input_action` | Gameplay | 读取 Input Action |
| 22 | `create_input_mapping` | Gameplay | 创建 Input Mapping Context |
| 23 | `read_input_mapping` | Gameplay | 读取 IMC |
| 24 | `add_input_mapping` | Gameplay | 添加按键绑定 |
| 25 | `remove_input_mapping` | Gameplay | 删除按键绑定 |
| 26 | `create_gameplay_tag` | Gameplay | 注册 Gameplay Tag |
| 27 | `create_datatable` | Gameplay | 创建 DataTable |
| 28 | `create_dataasset` | Gameplay | 创建 DataAsset |

---

## HTTP API 参考

| 方法 | 路径 | 说明 |
|------|------|------|
| `GET` | `/api/health` | 健康检查，返回服务状态与端口 |
| `GET` | `/api/tools` | 列出所有已注册 Tool 及描述 |
| `POST` | `/api/tool/execute` | 执行指定 Tool |

### GET /api/health

```json
{
  "status": "ok",
  "service": "AIUEBridge",
  "port": 18765
}
```

### GET /api/tools

```json
{
  "count": 21,
  "tools": [
    { "name": "list_assets", "description": "Scan UE assets under a content path" },
    { "name": "create_blueprint", "description": "Create a new Blueprint asset" }
  ]
}
```

### POST /api/tool/execute

请求体：

```json
{
  "tool": "list_assets",
  "params": {
    "path": "/Game",
    "recursive": true
  }
}
```

HTTP 状态码：`200` 成功，`400` 参数错误或 Tool 执行失败。

---

## 对外集成

> **已实现**：项目内 `mcp_server/` 目录提供完整 Python MCP Server 与 Ollama 自然语言 CLI，**无需 Cursor 即可用自然语言操作 UE**。详见 [mcp_server/README.md](mcp_server/README.md)。

### 四种接入方式

| 方式 | 是否需要 Cursor | 命令 / 地址 |
|------|-----------------|-------------|
| **Web GUI 聊天页** ⭐ | ❌ 不需要 | `python mcp_server/web_app.py` → http://127.0.0.1:8080 |
| **自然语言 CLI（Ollama）** | ❌ 不需要 | `python mcp_server/nl_chat.py` |
| **MCP Server（可选 Cursor）** | 可选 | `python mcp_server/server.py` |
| **HTTP 直接调用** | ❌ 不需要 | `curl POST :18765/api/tool/execute` |

> 配置项与 Web 页面操作详见上文 [配置说明](#配置说明)、[Web GUI 操作指南](#web-gui-操作指南)。

### Web GUI 快速开始

```bash
# 1. 启动 UE 编辑器并加载 AIUEBridge 插件
# 2. 配置并安装
cd mcp_server
copy .env.example .env
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 3. 启动 Ollama
ollama pull qwen2.5:7b

# 4. 启动 Web GUI
python web_app.py
# 浏览器打开 http://127.0.0.1:8080
```

### 自然语言 CLI 快速开始

```bash
# 1. 启动 UE 编辑器并加载 AIUEBridge 插件
# 2. 安装 Python 依赖
cd mcp_server
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 3. 启动 Ollama 并拉取模型
ollama pull qwen2.5:7b

# 4. 运行自然语言助手
python nl_chat.py
```

示例：

```
你> 在 /Game/Characters 创建 BP_Enemy 蓝图，父类 Actor
你> 给它添加 StaticMeshComponent，名字叫 Mesh
```

### 与 MCP Server 集成（架构）

```
自然语言 / Cursor / 其他 MCP 客户端
              ↓
     mcp_server/（Python）
              ↓  HTTP POST :18765
AIUEBridge UE 插件
              ↓
Unreal Engine
```

**Python 客户端示例**：

```python
from ue_bridge_client import UEBridgeClient

client = UEBridgeClient()
result = client.execute("create_blueprint", {
    "name": "BP_Test",
    "path": "/Game/Test",
    "parent_class": "Actor",
})
print(result)
```

### 与 Cursor 集成（可选）

复制 `.cursor/mcp.json.example` 为 `.cursor/mcp.json`，修改 `server.py` 路径后重启 Cursor：

```json
{
  "mcpServers": {
    "aiue-bridge": {
      "command": "python",
      "args": ["C:/path/to/AIUEBridge/mcp_server/server.py"],
      "env": { "UE_BRIDGE_URL": "http://127.0.0.1:18765" }
    }
  }
}
```

### 与其他 HTTP 工具集成

任何能发送 HTTP 请求的工具均可直接调用：

| 工具 | 用法 |
|------|------|
| **curl** | 命令行测试与脚本 |
| **Postman / Insomnia** | 接口调试 |
| **Python httpx / requests** | 自动化脚本 |
| **Node.js fetch / axios** | 前端或 CI 集成 |
| **LangGraph / Ollama 工作流** | AI Agent 工具节点 |

### 集成注意事项

1. **UE 编辑器必须处于运行状态**，插件才会启动 HTTP 服务
2. 服务仅监听本地（`127.0.0.1`），不对外网暴露
3. 不支持 HTTPS（TLS），仅用于本地开发
4. 所有 Tool 调用在 **Editor 主线程** 同步执行，复杂操作可能耗时较长
5. 建议 MCP Server 设置 **30 秒以上超时**

---

## 典型使用场景

### 场景 1：AI 驱动蓝图创建

```
AI 规划 → create_blueprint → add_component → add_variable → compile_blueprint
```

适用于：程序化生成 Actor、道具、NPC 等蓝图原型。

### 场景 2：项目资产审计

```
AI 分析 → list_assets / search_assets → get_asset_info
```

适用于：让 AI 了解 Content 目录结构后再做决策。

### 场景 3：蓝图结构分析

```
AI 读取 → read_blueprint → 分析组件/变量/Graph → 给出修改建议
```

适用于：理解现有蓝图、Refactor 规划。

### 场景 4：快速搭建基础系统

```
create_input_action + create_input_mapping   → 输入系统
create_widget + add_widget_node              → UI 框架
create_datatable + create_dataasset          → 配置数据
create_gameplay_tag                          → 标签体系
```

### 场景 5：蓝图梳理 → Cursor 编写 C++

```
scan_blueprint_assets → export_for_cursor → Cursor @引用 md → 生成 C++ → UE 编译
```

适用于：将现有 Blueprint/Interface/Input 映射转为 C++ 原生类，或新建 BPI 后生成对应 `UINTERFACE`。

---

## 能力边界

### 当前可以做

- 创建 / 读取 / 修改蓝图与基础资产
- 添加蓝图组件、变量、函数 Graph
- 创建 Widget Blueprint 及 UI 节点
- 创建 Enhanced Input、DataTable、DataAsset、Gameplay Tag
- **梳理蓝图资产并导出 Cursor C++ 上下文**（`export_for_cursor`）
- 将操作结果以 JSON 返回给外部 AI

### 当前不能做

| 限制 | 说明 |
|------|------|
| 编辑器专用 | 无法打入 Shipping / 打包版本 |
| 无 Graph 连线 | 不能添加或连接蓝图节点 Pin |
| 无 Material / Level | 尚未实现材质、关卡操作 |
| 无自动 C++ 写入 | 可导出 schema 供 Cursor 编写，**不能**自动写入 Source 或触发 UBT 编译 |
| 无 AI 推理 | 不含 LLM、RAG、规划逻辑（属于 AIUE 外部层） |
| 无 HTTPS | 不支持 TLS 加密 |

### 开发路线图

| 阶段 | 内容 | 状态 |
|------|------|------|
| Phase 1 | `list_assets` / `read_blueprint` / `create_blueprint` | ✅ 已完成 |
| Phase 2 | `add_component` / `add_variable` / `compile_blueprint` | ✅ 已完成 |
| Phase 3 | Widget / Input / Tag / DataTable | ✅ 已完成 |
| Phase 3.5 | 蓝图梳理 + `export_for_cursor` + Cursor 规则 | ✅ 已完成 |
| Phase 4 | 自动 C++ 文件生成 + UBT 编译 | 🔲 规划中 |
| Phase 5 | MCP + Web GUI + Cursor 完整闭环 | 🟡 部分完成（MCP/Web 已可用） |

---

## 项目结构

```
AIUEBridge/
├── README.md                          # 项目总文档
├── docs/
│   ├── README.md                      # 文档索引
│   ├── requirements/                  # 功能/非功能需求（FR/NFR 编号）
│   ├── design/                        # 架构、任务/资产模型、API 契约
│   ├── implementation/                # PHASE 00–13 实施记录
│   └── testing/                       # 验收清单与基线
├── mcp_server/                        # Python MCP + Web GUI + Ollama
│   ├── README.md                      # Python 层详细说明
│   ├── web_app.py                     # Web GUI 服务 ⭐
│   ├── static/                        # 聊天页 HTML/CSS/JS
│   ├── config.py                      # 统一配置
│   ├── agent.py                       # 对话 Agent
│   ├── tools_schema.py                # 41 个 Tool 的 Ollama/MCP schema
│   ├── .env.example                   # 配置模板
│   ├── server.py                      # MCP stdio Server
│   ├── nl_chat.py                     # 终端 CLI
│   └── ue_bridge_client.py            # UE HTTP 客户端
├── Config/DefaultAIUEBridge.ini       # UE 插件配置
├── .cursor/
│   ├── mcp.json.example               # Cursor MCP 配置示例
│   └── rules/
│       └── aiuebridge-cpp-codegen.mdc # Cursor C++ 生成规则
├── AIUEBridgeTest.uproject            # 测试工程
├── Config/
│   ├── DefaultEngine.ini
│   ├── DefaultEditor.ini
│   └── DefaultGame.ini
├── Content/                           # 内容目录
├── Source/
│   ├── AIUEBridgeTest/                # 测试工程 C++ 模块
│   ├── AIUEBridgeTest.Target.cs
│   └── AIUEBridgeTestEditor.Target.cs
└── Plugins/
    └── AIUEBridge/
        ├── AIUEBridge.uplugin         # 插件描述
        └── Source/AIUEBridge/
            ├── AIUEBridge.Build.cs
            ├── Public/
            │   ├── AIUEBridgeModule.h       # 模块入口
            │   ├── AIMCPBridge.h            # HTTP 桥接层
            │   ├── AIToolRegistry.h         # Tool 注册与路由
            │   ├── AIAssetTools.h           # 资产管理
            │   ├── AIBlueprintTools.h       # 蓝图操作
            │   ├── AIBlueprintSchemaTools.h # 蓝图梳理 + Cursor 导出 ⭐
            │   ├── AIWidgetTools.h            # UI 系统
            │   ├── AIGameplayTools.h          # 玩法 / 数据
            │   ├── AIUEBridgeSettings.h       # Project Settings
            │   └── AIUEBridgeHelpers.h        # 公共辅助
            └── Private/                     # 对应实现
```

---

## 常见问题

**Q：插件编译失败，提示找不到 HTTPServer？**  
A：在编辑器中启用 `Edit → Plugins → HTTP Server`，重启后重新编译。

**Q：curl 连接被拒绝？**  
A：确认 UE 编辑器已启动且项目已加载 AIUEBridge 插件，检查 Output Log 是否有端口启动日志。

**Q：Tool 返回 success:false？**  
A：检查 `message` 字段，`asset_path` 是否正确，目标资产是否存在于 Content 目录。

**Q：能否在打包游戏中使用？**  
A：不能。本插件为 Editor 模块，仅用于开发阶段 AI 辅助工作流。

**Q：如何修改默认端口？**  
A：UE 插件端口在 **Project Settings → Plugins → AIUEBridge → MCPPort**（或 `Config/DefaultAIUEBridge.ini`）。Web GUI 端口在 `mcp_server/.env` 的 `WEB_PORT`。修改后重启对应服务。

**Q：Web GUI 连接不上 UE？**  
A：确认 UE 编辑器已打开，Output Log 有 `HTTP server started on port 18765`，且 `.env` 中 `UE_BRIDGE_URL` 与 UE `MCPPort` 一致。在 Web 页左侧点击「刷新状态」验证。

**Q：Web 页面显示 Ollama 未连接？**  
A：运行 `ollama serve`，并执行 `ollama pull qwen2.5:7b`（或与 `.env` 中 `OLLAMA_MODEL` 一致的模型）。

**Q：修改配置后不生效？**  
A：UE 配置需重启编辑器；Python `.env` 需重启 `web_app.py`；Cursor 配置需重启 Cursor。

**Q：Web GUI 与 UE 插件的区别？**  
A：UE 插件（`:18765`）是执行层，只接受 JSON Tool 调用；Web GUI（`:8080`）是交互层，负责自然语言理解（Ollama）并转发到 UE 插件。

**Q：如何导出蓝图给 Cursor 写 C++？**  
A：调用 `export_for_cursor`（HTTP / Web GUI / MCP 均可），设置 `write_to_file: true`。输出在 `Saved/AIUEBridge/cursor_blueprint_context.md`，在 Cursor 中 `@` 引用即可。详见 [docs/CURSOR_CPP_CODEGEN.md](docs/CURSOR_CPP_CODEGEN.md)。

---

## 一句话总结

> **AIUEBridge = 把 UE 编辑器 API 封装成 AI 可调用工具的执行引擎，是 UE 被 AI 控制的唯一入口。**
