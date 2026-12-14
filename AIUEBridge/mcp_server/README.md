# AIUEBridge MCP Server & Web GUI

Python 桥接层：将 AIUEBridge UE 插件暴露为标准 MCP 协议，并提供 **Web 聊天 GUI** 与 **Ollama 自然语言 CLI**（无需 Cursor）。

## 目录

- [架构](#架构)
- [环境要求](#环境要求)
- [安装](#安装)
- [配置说明](#配置说明)
- [Web GUI 操作指南](#web-gui-操作指南)
- [用法：自然语言 CLI](#用法自然语言-cli)
- [用法：MCP Server（Cursor）](#用法mcp-servercursor)
- [用法：Python 直接调用](#用法python-直接调用)
- [Cursor C++ 代码生成](#cursor-c-代码生成)
- [UE Tool 完整列表（28 个）](#ue-tool-完整列表28-个)
- [文件说明](#文件说明)
- [故障排查](#故障排查)

---

## 架构

```
浏览器 Web GUI (:8080)  /  终端 CLI  /  Cursor MCP
              ↓
     mcp_server（本目录）
       web_app.py + agent.py + Ollama
              ↓ HTTP (:18765)
     AIUEBridge UE 插件（21 Tools）
              ↓
     Unreal Engine 编辑器
              ↓
Saved/AIUEBridge/cursor_blueprint_context.md  →  Cursor C++
```

| 组件 | 端口 | 职责 |
|------|------|------|
| Web GUI | `8080` | 浏览器聊天、状态展示、Tool 日志 |
| UE 插件 | `18765` | 执行 UE Tool（创建蓝图等） |
| Ollama | `11434` | 自然语言理解与规划 |

---

## 环境要求

- Python **3.10+**
- UE 5.3 编辑器已启动，AIUEBridge 插件 HTTP 服务运行中（`:18765`）
- [Ollama](https://ollama.com/) 已安装（Web GUI / CLI 自然语言功能）

---

## 安装

```bash
cd mcp_server
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS / Linux
# source .venv/bin/activate

pip install -r requirements.txt

# 复制并编辑配置
copy .env.example .env    # Windows
# cp .env.example .env    # Linux/macOS
```

### 拉取 Ollama 模型

```bash
ollama serve          # 若未运行
ollama pull qwen2.5:7b
```

推荐支持 function calling 的模型：`qwen2.5:7b`、`llama3.1`、`mistral` 等。

---

## 配置说明

### 配置文件位置

| 文件 | 说明 |
|------|------|
| `.env.example` | 配置模板（含注释，可提交 Git） |
| `.env` | 实际配置（本地使用，**勿提交 Git**） |

创建方式：

```bash
copy .env.example .env
```

配置由 `config.py` 加载，Web GUI 与 CLI 共用。

---

### Python 配置项（`.env`）

#### UE 插件连接

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `UE_BRIDGE_URL` | `http://127.0.0.1:18765` | UE 插件 HTTP 根地址，**必须与 UE Project Settings 中 MCPPort 一致** |
| `UE_BRIDGE_TIMEOUT` | `60` | 单次 UE Tool 调用超时（秒）；创建/编译蓝图建议 `90`–`120` |

#### Ollama 本地 AI

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama API 地址 |
| `OLLAMA_MODEL` | `qwen2.5:7b` | 默认模型，需支持 function calling |
| `OLLAMA_TIMEOUT` | `120` | Ollama 单次 chat 请求超时（秒） |

#### Web GUI 服务

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `WEB_HOST` | `127.0.0.1` | 绑定地址；`0.0.0.0` 允许局域网其他设备访问 |
| `WEB_PORT` | `8080` | Web 聊天页端口 |
| `WEB_DEBUG` | `false` | `true` 时启用 uvicorn 热重载（仅开发） |

#### Agent 行为

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `MAX_TOOL_ROUNDS` | `8` | 单次用户消息最多连续 Tool 调用轮数 |
| `SYSTEM_PROMPT` | （内置） | 留空使用默认；可自定义 Agent 系统提示词 |

#### 完整 `.env` 示例

```ini
UE_BRIDGE_URL=http://127.0.0.1:18765
UE_BRIDGE_TIMEOUT=90

OLLAMA_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen2.5:7b
OLLAMA_TIMEOUT=120

WEB_HOST=127.0.0.1
WEB_PORT=8080
WEB_DEBUG=false

MAX_TOOL_ROUNDS=8
```

#### 命令行覆盖（临时，不改 .env）

```bash
python web_app.py --host 0.0.0.0 --port 9000 --reload
python nl_chat.py --model llama3.1:8b --ollama-url http://127.0.0.1:11434
```

---

### UE 插件配置（Project Settings）

Web/CLI 依赖 UE 插件 HTTP 服务，需在 UE 编辑器中配置：

**路径**：`Edit → Project Settings → Plugins → AIUEBridge`

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| **MCP Port** | `18765` | 插件 HTTP 监听端口 |
| **Auto Start Server** | `true` | 编辑器启动时自动开启 HTTP 服务 |

**INI 等价配置**（`Config/DefaultAIUEBridge.ini`）：

```ini
[/Script/AIUEBridge.AIUEBridgeSettings]
MCPPort=18765
bAutoStartServer=True
```

> 修改 UE `MCPPort` 后，必须同步更新 `.env` 中 `UE_BRIDGE_URL`，并重启 Web 服务。

---

### Cursor 配置（可选）

`.cursor/mcp.json`：

```json
{
  "mcpServers": {
    "aiue-bridge": {
      "command": "C:/path/to/mcp_server/.venv/Scripts/python.exe",
      "args": ["C:/path/to/AIUEBridge/mcp_server/server.py"],
      "env": {
        "UE_BRIDGE_URL": "http://127.0.0.1:18765"
      }
    }
  }
}
```

---

## Web GUI 操作指南

### 访问地址

| 场景 | URL |
|------|-----|
| 默认本机访问 | **http://127.0.0.1:8080** |
| 自定义端口 | `http://127.0.0.1:<WEB_PORT>` |
| 局域网访问 | `http://<本机IP>:8080`（需 `WEB_HOST=0.0.0.0`） |

### 启动 Web 服务

```bash
cd mcp_server
.venv\Scripts\activate
python web_app.py
```

成功启动后终端输出：

```
========================================================
  AIUEBridge Web GUI
========================================================
  打开浏览器: http://127.0.0.1:8080
  UE Bridge  : http://127.0.0.1:18765
  Ollama     : http://127.0.0.1:11434  模型: qwen2.5:7b
========================================================
```

**前置条件检查清单**：

- [ ] UE 编辑器已打开，项目已加载 AIUEBridge
- [ ] Output Log 有 `AIUEBridge HTTP server started on port 18765`
- [ ] `ollama serve` 在运行
- [ ] 已 `ollama pull` 与 `.env` 中一致的模型
- [ ] 已创建 `.env` 并 `pip install -r requirements.txt`

### 页面布局

```
┌─────────────────────────────────────────────────────────────┐
│  AIUEBridge — UE AI 控制台          Session: xxxxxxxx...    │
├──────────────┬──────────────────────────────────────────────┤
│  左侧面板     │  主聊天区                                      │
│              │                                                │
│  连接状态     │  [AI] 欢迎消息与使用提示                        │
│  ● UE 插件    │  [你] 用户输入的自然语言指令                    │
│  ● Ollama    │  [AI] 执行结果摘要 + Tool 徽章                  │
│  [刷新状态]   │                                                │
│              ├──────────────────────────────────────────────┤
│  配置（只读）  │  工具执行日志（可折叠）                          │
│  UE 地址     │  ✓ create_blueprint                            │
│  Ollama 地址 │    参数: {"name":"BP_Demo",...}               │
│  模型        │    结果: {"success":true,...}                  │
│              ├──────────────────────────────────────────────┤
│  快捷指令     │  [ 输入自然语言指令...              ] [发送]    │
│  [列出蓝图]   │                                                │
│  [创建蓝图]   │                                                │
│  [搜索Player] │                                                │
│  [清空对话]   │                                                │
└──────────────┴──────────────────────────────────────────────┘
```

### 界面功能详解

#### 左侧面板

| 元素 | 操作 | 说明 |
|------|------|------|
| **UE 插件** 状态灯 | 自动 / 点击「刷新状态」 | 绿=已连接 `:18765`；红=UE 未启动或插件未加载 |
| **Ollama** 状态灯 | 自动 / 点击「刷新状态」 | 绿=Ollama 可用；红=未运行或未拉取模型 |
| **刷新状态** 按钮 | 点击 | 立即调用 `/api/status` 检测连接 |
| **配置信息** | 只读 | 显示当前 `.env` 中的 UE 地址、Ollama 地址、模型名 |
| **快捷指令** 芯片 | 点击 | 自动填入并发送预设指令 |
| **清空对话** 按钮 | 点击 | 清除当前 Session 历史，开始新对话 |

> 配置信息下方提示：修改 `mcp_server/.env` 后需**重启 Web 服务**。

#### 主聊天区

| 元素 | 操作 | 说明 |
|------|------|------|
| **输入框** | 输入文字 | 支持多行；`Enter` 发送，`Shift+Enter` 换行 |
| **发送** 按钮 | 点击 | 提交消息；处理中按钮显示加载动画并禁用 |
| **AI 消息 Tool 徽章** | 点击 | 展开底部工具执行日志 |
| **Session ID** | 只读 | 标题栏右侧；页面刷新后通过 localStorage 保持会话 |

#### 工具执行日志

| 内容 | 说明 |
|------|------|
| Tool 名称 | 如 `create_blueprint`、`add_component` |
| 参数 | JSON 格式，AI 自动生成的 Tool 参数 |
| 结果 | UE 插件返回的完整 JSON |
| 成功/失败 | `✓` 或 `✗` 前缀 |

点击日志面板右上角 `×` 可关闭。

### 典型操作流程

#### 流程 1：创建蓝图并添加组件

1. 确认左侧 **UE 插件**、**Ollama** 均为绿色
2. 在输入框输入：
   ```
   在 /Game/Characters 下创建名为 BP_Enemy 的 Actor 蓝图
   ```
3. 等待 AI 回复，查看 Tool 日志确认 `create_blueprint` 成功
4. 继续输入：
   ```
   给 /Game/Characters/BP_Enemy 添加 StaticMeshComponent，名字叫 Mesh
   ```
5. 在 UE Content Browser 中确认资产已创建

#### 流程 2：扫描项目资产

1. 点击快捷指令 **「列出蓝图」**，或输入：
   ```
   列出 /Game 目录下所有 Blueprint 资产
   ```
2. 查看 AI 回复中的资产列表摘要
3. 点击 Tool 徽章查看完整 JSON 返回

#### 流程 3：使用快捷指令

| 快捷按钮 | 发送内容 |
|----------|----------|
| 列出蓝图 | `列出 /Game 目录下所有蓝图资产` |
| 创建蓝图 | `在 /Game/Test 下创建一个名为 BP_Demo 的 Actor 蓝图` |
| 搜索 Player | `搜索名称包含 Player 的资产` |

### Web 后端 API

`web_app.py` 提供的 HTTP 接口（除 `/` 外均为 JSON）：

| 方法 | 路径 | 请求体 | 响应 |
|------|------|--------|------|
| `GET` | `/` | — | 聊天页 HTML |
| `GET` | `/api/status` | — | `{ue, ollama, ready}` 连接状态 |
| `GET` | `/api/config` | — | 公开配置（UE 地址、模型等） |
| `GET` | `/api/tools` | — | UE 插件 Tool 列表（需 UE 已连接） |
| `POST` | `/api/chat` | `{message, session_id?}` | `{session_id, reply, tool_executions, error?}` |
| `POST` | `/api/chat/reset` | `{session_id}` | `{status: "ok"}` |

**curl 示例 — 对话**：

```bash
curl -X POST http://127.0.0.1:8080/api/chat \
  -H "Content-Type: application/json" \
  -d "{\"message\":\"在 /Game/Test 创建 BP_Demo 蓝图\"}"
```

**curl 示例 — 状态**：

```bash
curl http://127.0.0.1:8080/api/status
```

**curl 示例 — 清空 Session**：

```bash
curl -X POST http://127.0.0.1:8080/api/chat/reset \
  -H "Content-Type: application/json" \
  -d "{\"session_id\":\"你的-session-id\"}"
```

#### 流程 4：导出 Cursor C++ 上下文

1. 确认 UE 插件已连接
2. 输入：
   ```
   调用 export_for_cursor，扫描 /Game 并写入 Saved/AIUEBridge/cursor_blueprint_context.md
   ```
3. 在 Cursor 中 `@Saved/AIUEBridge/cursor_blueprint_context.md` 编写 C++

或直接 HTTP：

```bash
curl -X POST http://127.0.0.1:18765/api/tool/execute \
  -H "Content-Type: application/json" \
  -d "{\"tool\":\"export_for_cursor\",\"params\":{\"path\":\"/Game\",\"write_to_file\":true}}"
```

详细工作流见 [../docs/CURSOR_CPP_CODEGEN.md](../docs/CURSOR_CPP_CODEGEN.md)。

### Web 可选启动参数

```bash
python web_app.py                      # 使用 .env 默认配置
python web_app.py --host 0.0.0.0       # 允许局域网访问
python web_app.py --port 9000          # 自定义端口
python web_app.py --reload             # 开发热重载（等同 WEB_DEBUG=true）
```

---

## 用法：自然语言 CLI

终端交互，与 Web GUI 共用 `agent.py` 和 `.env` 配置。

```bash
python nl_chat.py
```

示例：

```
你> 在 /Game/Characters 下创建一个叫 BP_Enemy 的 Actor 蓝图
[UE] create_blueprint → 成功
助手> 已成功创建蓝图 BP_Enemy...

你> 给它添加 StaticMeshComponent，名字叫 Mesh
[UE] add_component → 成功
助手> 已添加组件 Mesh...
```

CLI 可选参数：

```bash
python nl_chat.py --model llama3.1:8b
python nl_chat.py --ollama-url http://127.0.0.1:11434
```

输入 `quit` / `exit` / `q` 退出。

---

## 用法：MCP Server（Cursor）

### 启动

```bash
python server.py
```

### Cursor 配置

见上文 [Cursor 配置](#cursor-配置可选)。配置后重启 Cursor，在对话中通过 MCP Tool 操作 UE。

---

## 用法：Python 直接调用

不经过自然语言，直接调用 UE Tool：

```python
from ue_bridge_client import UEBridgeClient

client = UEBridgeClient()  # 读取 .env 中 UE_BRIDGE_URL

print(client.health())
print(client.list_tools())

result = client.execute("create_blueprint", {
    "name": "BP_Test",
    "path": "/Game/Test",
    "parent_class": "Actor",
})
print(result)
```

---

## Cursor C++ 代码生成

Python 层通过 `tools_schema.py` 将 UE 插件的 **BlueprintSchemaTools**（5 个 Tool）暴露给 Ollama / MCP，配合 Cursor 完成「蓝图 → C++」工作流。

### 相关 Tool

| Tool | 用途 |
|------|------|
| `scan_blueprint_assets` | 分类梳理 Blueprint / Interface / Widget / Input 等 |
| `read_blueprint_interface` | 读取 BPI + C++ `UINTERFACE` 骨架 |
| `create_blueprint_interface` | 创建 Blueprint Interface |
| `add_interface_function` | 向 BPI 添加函数 |
| `export_for_cursor` | 导出 `cursor_blueprint_context.md` / `.json` |

### 推荐流程

```
Web GUI 或 MCP 调用 export_for_cursor
    → Saved/AIUEBridge/cursor_blueprint_context.md
    → Cursor @引用 + .cursor/rules/aiuebridge-cpp-codegen.mdc
    → 生成 Source/*.h / *.cpp → UE 编译
```

### Cursor 配置要点

1. 复制 `../.cursor/mcp.json.example` 为 `.cursor/mcp.json`
2. 确保 `env.UE_BRIDGE_URL` 与 UE `MCPPort` 一致
3. 重启 Cursor 后可直接在对话中调用上述 Tool

完整步骤：[../docs/CURSOR_CPP_CODEGEN.md](../docs/CURSOR_CPP_CODEGEN.md)

---

## UE Tool 完整列表（28 个）

与 UE 插件 `AIToolRegistry` 及 `tools_schema.py` 保持一致。

| 模块 | Tool |
|------|------|
| **Asset** | `list_assets`, `get_asset_info`, `search_assets` |
| **Blueprint** | `create_blueprint`, `read_blueprint`, `add_component`, `add_variable`, `add_function`, `compile_blueprint`, `configure_game_mode`, `set_project_default_game_mode`, `set_blueprint_defaults` |
| **Schema / Cursor** | `scan_blueprint_assets`, `read_blueprint_interface`, `create_blueprint_interface`, `add_interface_function`, `export_for_cursor` |
| **Widget** | `create_widget`, `add_widget_node` |
| **Gameplay** | `create_input_action`, `read_input_action`, `create_input_mapping`, `read_input_mapping`, `add_input_mapping`, `remove_input_mapping`, `create_gameplay_tag`, `create_datatable`, `create_dataasset` |

一键创建并配置 GameMode（`BP_GameMode2` Classes 面板）及 Phase A 运行时配置：见 [../docs/GAME_MODE_SETUP.md](../docs/GAME_MODE_SETUP.md)。

验证 Tool 数量：

```bash
curl http://127.0.0.1:18765/api/tools
# 期望包含 set_project_default_game_mode / set_blueprint_defaults / remove_input_mapping；count=28
```

---

## 文件说明

| 文件 | 说明 |
|------|------|
| `web_app.py` | Web GUI FastAPI 服务入口 |
| `static/index.html` | 聊天页结构 |
| `static/style.css` | 深色 UI 样式 |
| `static/app.js` | 前端交互逻辑 |
| `config.py` | 统一配置加载（`.env`） |
| `agent.py` | 对话 Agent（Web / CLI 共用） |
| `.env.example` | 配置模板 |
| `ue_bridge_client.py` | UE 插件 HTTP 客户端 |
| `tools_schema.py` | Tool 的 Ollama/MCP schema（含 `configure_game_mode`） |
| `server.py` | MCP stdio Server |
| `nl_chat.py` | 终端自然语言 CLI |
| `requirements.txt` | Python 依赖 |

---

## 故障排查

### Web 页面

| 现象 | 处理 |
|------|------|
| 无法打开 `http://127.0.0.1:8080` | 确认 `python web_app.py` 在运行 |
| 端口被占用 | 改 `.env` 中 `WEB_PORT` 或 `--port` |
| UE 状态红灯 | 打开 UE，确认 AIUEBridge 插件已加载，Log 有 HTTP started |
| Ollama 状态红灯 | 运行 `ollama serve`；`ollama pull <模型名>` |
| 发送后无响应 / 超时 | 增大 `OLLAMA_TIMEOUT`、`UE_BRIDGE_TIMEOUT` |
| AI 回复但不操作 UE | 换支持 function calling 的模型（`qwen2.5:7b`） |
| 改 `.env` 无效 | 重启 `web_app.py` |

### UE 插件

| 现象 | 处理 |
|------|------|
| curl `:18765/api/health` 失败 | 检查 Project Settings → AIUEBridge → Auto Start Server |
| 端口不一致 | 统一 UE `MCPPort` 与 `.env` `UE_BRIDGE_URL` |

### Ollama

| 现象 | 处理 |
|------|------|
| 连接拒绝 | `ollama serve` |
| 模型不存在 | `ollama pull qwen2.5:7b` |
| Tool 不被调用 | 换模型或使用更明确指令 |

---

## 相关文档

- 项目总览与 UE Tool 详情：[../README.md](../README.md)
- Cursor C++ 工作流：[../docs/CURSOR_CPP_CODEGEN.md](../docs/CURSOR_CPP_CODEGEN.md)
- Cursor C++ 规则：[../.cursor/rules/aiuebridge-cpp-codegen.mdc](../.cursor/rules/aiuebridge-cpp-codegen.mdc)
- Cursor MCP 配置示例：[../.cursor/mcp.json.example](../.cursor/mcp.json.example)
