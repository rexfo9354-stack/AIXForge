# DEPENDENCY_CONFIG — 依赖、配置与运行环境基线

- 审计日期：2026-11-03
- 标记：**CONFIRMED** / **NOT_FOUND** / **UNKNOWN**

## 1. UE 侧

| 项 | 值 | 状态 | 证据 |
|---|---|---|---|
| 引擎版本 | UE 5.3（`.uplugin` EngineVersion 5.3.0；Target 使用 `Unreal5_3`） | CONFIRMED | `AIUEBridge.uplugin:17`、`_StandaloneTargets/*.Target.cs:10` |
| 模块类型 | Editor | CONFIRMED | `AIUEBridge.uplugin:21-26` |
| 支持平台 | Win64 | CONFIRMED | `AIUEBridge.uplugin:18-20` |
| 项目描述文件 | 根 `.uproject` 缺失；仅 `_StandaloneTargets/AIUEBridgeTest.uproject.bak` | NOT_FOUND | 全仓 glob 无 `.uproject` |
| 已编译产物 | `Binaries/Win64/UnrealEditor-AIUEBridge.dll`（2026-09-08） | CONFIRMED | 文件枚举 |
| 插件副本 | `Plugins/AIUEBridge` 已 `.disabled`，源码过期 | CONFIRMED | 文件后缀与文件大小对比 |

### 1.1 Build.cs 依赖

Public：`Core`、`CoreUObject`、`DeveloperSettings`、`Engine`、`Json`、`JsonUtilities`。
Private：`AssetRegistry`、`AssetTools`、`BlueprintGraph`、`EditorSubsystem`、`EnhancedInput`、`EngineSettings`、`GameplayTags`、`HTTP`、`HTTPServer`、`InputCore`、`Kismet`、`KismetCompiler`、`Projects`、`ToolMenus`、`UMG`、`UMGEditor`、`UnrealEd`。

证据：`Source/AIUEBridge/AIUEBridge.Build.cs:9-42`。

### 1.2 插件依赖

| 插件 | 状态 | 证据 |
|---|---|---|
| `EnhancedInput` | 已在 `.uplugin` 启用 | `AIUEBridge.uplugin:28-33` |
| `HTTPServer` | 运行时模块，`StartupModule` 动态加载 | `AIUEBridgeModule.cpp:14-24` |

## 2. Python 侧

| 项 | 值 | 状态 | 证据 |
|---|---|---|---|
| 解释器 | Python 3.12.10（`python --version`） | CONFIRMED | 实测 |
| 虚拟环境 | 目录内未发现 `.venv` | NOT_FOUND | 目录枚举 |
| `requirements.txt` | 6 项声明 | CONFIRMED | `mcp_server/requirements.txt` |

### 2.1 声明与实测版本

| 包 | requirements 声明 | 已安装 | 状态 |
|---|---|---|---|
| `mcp` | `>=1.0.0` | `2.3.0` | CONFIRMED |
| `httpx` | `>=0.27.0` | `0.28.1` | CONFIRMED |
| `fastapi` | `>=0.115.0` | `0.115.6` | CONFIRMED |
| `uvicorn` | `>=0.30.0` | `0.32.1` | CONFIRMED |
| `python-dotenv` | `>=1.0.0` | `1.2.4` | CONFIRMED |
| `pydantic` | `>=2.0.0` | `2.10.3` | CONFIRMED |
| `starlette`（传递依赖） | — | `0.41.3` | CONFIRMED |

### 2.2 目标阶段需要但尚未声明/安装

| 依赖 | 用途 | 状态 |
|---|---|---|
| `websockets` | ComfyUI `/ws` 跟踪 | NOT_FOUND（未声明） |
| `Pillow` | 输出图像可解码性/尺寸校验 | NOT_FOUND（未声明） |
| SQLite | 任务库 | 标准库可用；无代码 |
| pytest / pytest-asyncio | 单元与集成测试 | NOT_FOUND（未声明、未安装） |

是否引入这些依赖需在对应 PHASE 开始前批准（`03-python-quality` 要求配置集中、迁移可回滚）。

## 3. 配置项

### 3.1 Python `.env`

加载：`config.py:11-12`；热重载：`web_app.py:456-467`。

| 变量 | 默认值 | 当前 `.env` | 作用 | 证据 |
|---|---|---|---|---|
| `UE_BRIDGE_URL` | `http://127.0.0.1:8765` | `http://127.0.0.1:18765` | UE 根地址 | `config.py:59`、`.env:7` |
| `UE_BRIDGE_TIMEOUT` | `60` | `60` | UE 调用超时（秒） | `config.py:60` |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | 同默认 | Ollama 地址 | `config.py:61` |
| `OLLAMA_MODEL` | `qwen2.5:7b` | 同默认 | 默认模型 | `config.py:62` |
| `OLLAMA_TIMEOUT` | `120` | 同默认 | 单次请求超时 | `config.py:63` |
| `OLLAMA_KEEP_ALIVE` | `24h` | 同默认 | 模型驻留 | `config.py:64` |
| `WEB_HOST` | `127.0.0.1` | 同默认 | 监听地址 | `config.py:55` |
| `WEB_PORT` | `8080` | 同默认 | Web 端口 | `config.py:66` |
| `WEB_DEBUG` | `false` | 同默认 | uvicorn reload | `config.py:67` |
| `MAX_TOOL_ROUNDS` | `8` | 同默认 | Agent 工具轮数 | `config.py:68` |
| `SYSTEM_PROMPT` | 内置中文提示 | 未设置 | Agent 系统提示 | `config.py:69-83` |
| `ENABLE_SHELL` | localhost 下 `true` | `true` | 是否允许任意命令 | `config.py:57,84`、`.env:24` |
| `SHELL_CWD` | `mcp_server/` | 未设置 | 命令工作目录 | `config.py:85` |
| `SHELL_TIMEOUT` | `120` | `3600` | 命令超时 | `config.py:86`、`.env:25` |
| `UE_PROJECT_PATH` | 空 | 未设置 | 项目浏览器默认路径 | `config.py:87` |
| `PROJECT_ALLOW_ROOTS` | 空 | 未设置 | 允许扫描根 | `config.py:88` |
| `PROJECT_MAX_FILE_BYTES` | `524288` | 同默认 | 单文件预览上限 | `config.py:89` |

**安全事实**：`ENABLE_SHELL` 在 `WEB_HOST` 为 localhost 时默认 `true`，且 `.env` 显式设为 `true`；`SHELL_TIMEOUT=3600`。与 `docs/operations/01_SECURITY.md` 的 `ENABLE_SHELL=false` 默认值冲突（CONFIRMED）。

### 3.2 UE 插件配置

| 项 | 默认值（类） | 实际 INI | 证据 |
|---|---|---|---|
| `MCPPort` | `8765` | `18765` | `AIUEBridgeSettings.h:15-16`、`Config/DefaultAIUEBridge.ini:1-3` |
| `bAutoStartServer` | `true` | `true` | 同上 |

### 3.3 端口矩阵与漂移

| 服务 | 代码默认 | 实际配置 | 文档 | 结论 |
|---|---|---|---|---|
| UE HTTP | 8765 | 18765 | README 8765；`05_UNREAL.md` 18765 | 三方不一致，CONFIRMED |
| Web GUI | 8080 | 8080 | 8080 | 一致 |
| Ollama | 11434 | 11434 | 11434 | 一致 |
| ComfyUI | — | 8188（默认） | 文档未写具体端口 | 未监听，UNKNOWN |

## 4. 运行环境实测

| 服务 | 端口 | 结果 | 备注 |
|---|---|---|---|
| UE 插件 | 18765 | 未监听 | 编辑器未启动 |
| Ollama | 11434 | 可用 | `/api/tags` 返回以下模型 |
| ComfyUI | 8188 | 未监听 | 安装路径/版本 UNKNOWN |

Ollama 已安装模型（2026-11-03 实测）：

```
nomic-embed-text:latest
qwen3:30b-a3b
qwen3.5:9b
qwen3:8b
qwen2.5-coder:7b
qwen2.5:3b
qwen2.5:7b
qwen2.5-coder:14b-instruct
qwen2.5:14b-instruct
```

## 5. 配置风险

| 项 | 风险 | 状态 |
|---|---|---|
| 端口 8765 vs 18765 | 客户端按文档配置会连不上 | CONFIRMED |
| `ENABLE_SHELL=true` + `SHELL_TIMEOUT=3600` | 任意命令长时执行 | CONFIRMED |
| `PROJECT_ALLOW_ROOTS` 为空 | 项目扫描仅校验 `.uproject` 存在；无根目录限制 | CONFIRMED（`project_scanner.py:63-70`） |
| `WEB_HOST=0.0.0.0` 时 shell 仍可能开启 | 默认值仅在 localhost 自动开启；显式 `ENABLE_SHELL=true` 会越过 | CONFIRMED |
| `.env` 纳入工作区 | 当前不含密钥，但后续不得写入 secret | CONFIRMED |
| 无配置 schema 校验 | 非法端口/超时会导致启动失败 | CONFIRMED |
