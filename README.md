# AIXForge · 智能体执行与研发平台

AIXForge（AI eXecution & Intelligence Forge）是跑在一台 Windows 工作站上的智能体执行与研发平台。它把自然语言规划、ComfyUI 生成、Blender 处理和 Unreal Editor 落地接成一条本地流水线：人说出要做什么，系统负责规划任务、调用本机工具、把产物登记进资产库，再导入 UE 场景。执行发生在本机，不把工程或模型交给云端。

它要解决的问题是：生成式工具和游戏引擎各管一段，中间靠人工拷贝文件。ComfyUI 能出图、出模型和视频，Blender 能改网格，但这些结果进不了正在打开的 UE 工程；直接让模型操作 UE 又会在非游戏线程上碰到 `UObject`，编辑器会崩溃。生成往往要几分钟，同步 HTTP 会超时，断线后也不知道该不该重跑。AIXForge 把规划、执行和入库拆开：Ollama 只负责把需求写成可校验的计划，调度器按显卡、CPU 和 UE 主线程分别排队，ComfyUI 与 Blender 的产物先校验再入库，UE 插件在游戏线程上真正创建蓝图、控件、Gameplay 资产和场景物体。失败时任务停在待核对，而不是悄悄再跑一遍。

平台目前能做这些事：

- **自然语言控制台**：用对话描述任务，由 Ollama 选择工具并补齐参数。
- **生成**：22 套 ComfyUI 工作流，覆盖文生图、换背景、无缝纹理与法线/高度/粗糙度贴图、图生三维（Trellis2、Pixal3D）、图生视频与三段 24 秒成片、音乐生成。
- **模型处理**：Blender 无界面作业做导入、UV、减面和导出；已打开的 Blender 可通过实时桥改物体、材质和相机。
- **UE 执行**：编辑器插件提供 46 个工具，覆盖资产列举与导入、蓝图节点与连线、UMG、Input、GameplayTag、DataTable，以及场景 Actor 和截图。
- **资产库**：产物先进入暂存，校验格式和哈希后按版本入库，审核通过再导入 UE。
- **研发辅助**：工作流编辑、任务状态与重试、短剧分镜页面、资源监控、SQLite 备份。Web 控制台在 `http://127.0.0.1:8080`。

## 仓库提交状态

工程源码、ComfyUI 程序源码、工作流和文档已经在 [github.com/rexfo9354-stack/AIXForge](https://github.com/rexfo9354-stack/AIXForge.git) 的 `main` 分支。模型权重、资产库、数据库和超过 GitHub 单文件 100MB 限制的网格没有入库，仍留在本机，清单见 `GITHUB_TOO_LARGE.txt`。`.env` 也未提交。

> 把「自然语言 → 生成任务 → 资产入库 → Unreal 场景落地」串成一条在本机跑通的流水线。
> 单工作站（Windows + 单 GPU），不依赖云服务，UE 侧 46 个工具全部走编辑器 API 真正执行。

| 组件 | 端口 | 作用 |
| --- | --- | --- |
| AIXForge UE 插件 | `18765` | 执行层：蓝图 / Widget / Gameplay / 资产导入 |
| mcp_server Web 控制台 | `8080` | 通信层：API、任务编排、资产库、Studio 页面 |
| ComfyUI | `8188` | 生成层：图像 / 3D / 视频 / 音频工作流 |
| Ollama | `11434` | 理解层：自然语言规划与工具调用 |
| Blender Live 插件 | `9877` | DCC 层：操作已打开的 Blender 场景 |

---

## 端到端演示

目标：`生成一张铜纹理并导入 UE`。Agent 依次完成 ComfyUI 生成、资产登记、UE 贴图导入、材质创建、资产保存与截图；右侧 Unreal Editor 内容浏览器中出现 `AIUEBridge_00027` 铜纹理资产。

<a href="docs/assets/agent-copper-texture-to-ue.gif"><img src="docs/assets/agent-copper-texture-to-ue.gif" width="100%" alt="AIXForge：自然语言生成铜纹理并导入 Unreal Engine"></a>

<sub>左侧 AIXForge 控制台执行链路，右侧 Unreal Engine 5 内容浏览器落地结果。</sub>

---

## 界面总览

<a href="docs/assets/ui-overview.png"><img src="docs/assets/ui-overview.png" width="100%" alt="AIXForge Web 控制台界面总览：对话、资产中心、任务中心、工作流、监控"></a>

<sub>实际 Web 控制台界面（自上而下：AI 对话与工具执行、资产中心、任务中心、资产库与详情、项目浏览、ComfyUI 工作流编辑、任务详情、资源监控、运维与日志）。原图 2560×15574，点击查看大图。</sub>

---

## 目录

- [仓库提交状态](#仓库提交状态)
- [端到端演示](#端到端演示)
- [界面总览](#界面总览)
- [1. 项目定位](#1-项目定位)
- [2. 技术架构](#2-技术架构)
- [3. 运行步骤](#3-运行步骤)
- [4. 仓库目录结构](#4-仓库目录结构)
- [5. 未纳入版本管理的内容](#5-未纳入版本管理的内容)
- [6. 文档索引](#6-文档索引)

---

## 1. 项目定位

项目由三条能力链拼接而成，全部在**同一台机器**上以进程间 HTTP / WebSocket 协作：

```
规划：Ollama（function calling）  →  执行：UE Editor API
生成：ComfyUI（22 套工作流）      →  落地：资产库 → UE 资产
处理：Blender（headless / live）  →  产物：GLB / FBX / PNG / 视频 / 音频
```

设计边界（`docs/design/02_SYSTEM_ARCHITECTURE.md`）：

- **Agent 只做规划**：理解需求、追问缺失参数、产出 plan，不直接碰 GPU、文件系统或 UObject。
- **Adapter 只做执行**：ComfyUI / Unreal / Blender 各自封装协议，不反向调用 Agent。
- **资产负责交接**：ComfyUI 产物先落 `assets/staging`，校验后登记 `assets/library`，再由 UE 侧导入。
- **失败不猜**：副作用无法确认时进入 `UNKNOWN_OUTCOME` / `NEEDS_RECONCILIATION`，不静默重跑。

---

## 2. 技术架构

### 2.1 总体分层

```mermaid
flowchart TD
    U[浏览器 Web 控制台 / Studio / MCP / CLI] --> API[FastAPI :8080]
    API --> AG[Agent + Ollama :11434]
    AG --> PV[Plan 校验]
    API --> TS[Task Service]
    PV --> OR[生产编排 Orchestrator]
    TS --> DB[(SQLite)]
    OR --> SCH[本地调度器]
    SCH --> CA[ComfyUI Adapter]
    SCH --> UA[Unreal Adapter]
    SCH --> BA[Blender Adapter]
    CA --> C[ComfyUI :8188]
    UA --> UE[UE 编辑器 + 插件 :18765]
    BA --> B[Blender headless / Live :9877]
    C --> AM[资产管理]
    UE --> AM
    AM --> FS[(本地资产存储)]
```

| 层 | 实现 | 职责 |
| --- | --- | --- |
| 接入层 | `web_app.py` + `static/` | Web 控制台、Studio 页面、旧版 `/api/*` 与 `/api/v1/*` |
| 编排层 | `agent.py`、`tasks/`、`plans/` | 工具循环、任务状态机、依赖调度、重试、恢复、报告 |
| 适配层 | `adapters/{comfyui,unreal,blender}` | 协议封装、参数映射、进度跟踪、输出收集 |
| 资产层 | `assets/`、`workflows/` | staging → 校验 → 版本化入库 → 审核 → 导入 UE |
| 执行层 | `Plugins/AIXForge`（C++） | 46 个 UE Tool，主线程串行执行，`operation_id` 可轮询 |
| 支撑层 | `storage/`、`security/`、`observability/` | SQLite 迁移、路径白名单、鉴权、日志与资源监控 |
| 生成层 | `ComfyUI-master/` + `workflows/comfyui/` | 22 套工作流（JSON + JSON Schema），含自定义节点 |

### 2.2 UE 插件（执行层）

- **模块形态**：`Type: Editor`，只加载在编辑器内，不进打包产物；依赖 `HTTPServer`、`EnhancedInput`、`GameplayTags`。
- **HTTP 接口**：`GET /api/health`、`GET /api/tools`、`POST /api/tool/execute`、`GET /api/operation/{id}`。
- **线程模型**（`AIOperationQueue`）：HTTP 回调线程只做 JSON 解析与校验，投递到有界队列（上限 64 条），由 `FTSTicker` 在 Game Thread 每帧消费一条，跨线程只传可复制数据，不持有 `UObject*`。
- **工具注册**：`FAIToolRegistry` 单例 + `RegisterTool`，当前注册 **46 个 Tool**，分为资产（`list_assets` / `import_texture` / `import_model` / `save_asset`）、蓝图（创建 / 读取 / 节点 / 连线 / 备份恢复）、Widget、Gameplay（Input / Tag / DataTable）、场景（`spawn_level_actor`、`set_actor_material`、`capture_editor_screenshot`）等。
- **同步兼容**：旧客户端仍可用同步返回，最长等待 120 秒；超时后返回 `UNKNOWN_OUTCOME` 并给出 `operation_id`。
- **版本兼容**：`AIMCPBridge` 对 `FHttpRequestHandler` 做构造探测，兼容 UE 5.3–5.7。

### 2.3 Python 服务层（`AIXForge/mcp_server`）

- **入口**：`web_app.py`（`python web_app.py [--host --port --reload]`），默认 `127.0.0.1:8080`。
- **两套 API 并存**：
  - 旧接口：`/api/status`、`/api/chat`、`/api/tool/execute`、`/api/ollama/*`、`/api/project/*`、`/api/shell/run` 等，面向 Web 控制台。
  - v1 接口：`/api/v1/{tasks,assets,workflows,generate,health,config,ops,auth,cpp,comfyui,blender,drama,uvps,texture-sets}`，面向编排与 Studio。
- **Agent**：`agent.py` 实现 Ollama function-calling 循环（`MAX_TOOL_ROUNDS` 默认 8 轮），共暴露 **58 个工具**（46 UE + 11 后端 + 1 生产模板入口），并带「文本 JSON 兜底」以兼容不支持原生 tool_calls 的模型。
- **任务模型**（`tasks/`）：`Task / TaskStep / TaskEvent` 三张主表，状态机 `DRAFT → VALIDATING → QUEUED → RUNNING → SUCCEEDED`，异常态 `FAILED / CANCELLED / NEEDS_REVIEW / NEEDS_RECONCILIATION`。
- **调度与可靠性**：单 worker 持久化队列、按资源等级排队（`GPU_HEAVY / CPU_IO / NETWORK / UE_MAIN_THREAD / BLENDER / NONE`）、步骤级 `max_attempts`、`idempotency_key` 幂等、启动时 `recover()` 把残留 RUNNING 转人工核对、定时补偿与对账（`compensation.py` / `reconciliation.py`）。
- **资产模型**（`assets/`）：`staging/{task_id}` 落临时产物 → 尺寸/格式/路径校验 + SHA-256 → `library/{asset_id}/v{n}` 版本化 → 生命周期 `GENERATED_TEMP → VALIDATED → REGISTERED → IMPORTED_TO_UE → APPROVED`；支持审核、批量删除、预览、纹理套装、导入 UE。
- **工作流注册**（`workflows/`）：JSON 工作流 + JSON Schema 双文件，登记校验和、依赖模型、默认参数、参数→节点映射，支持批量提交。
- **存储**：SQLite + 12 个版本化迁移（`storage/migrations/0001…0012`），含任务、资产、账号、企业项目、纹理套装、剧集、UVPS 等表；备份模块用 SQLite 在线备份 API 打 zip。
- **安全**：局域网共享令牌 / 引导管理员账号 / RuoYi 企业 JWT 三种身份来源；运维接口强制 loopback；路径经 `ensure_within` 白名单校验；Shell 默认关闭且需命令白名单。
- **可观测**：结构化日志（`DATA_ROOT/logs/AIXForge.log`，10 MB × 5 轮转）、`request_id` 贯穿、`/api/v1/system/resources` 采集 CPU / 内存 / 磁盘 / `nvidia-smi`。

### 2.4 生成层（ComfyUI）

- `ComfyUI-master/` 为源码副本，`custom_nodes/` 内含 `AIXForge_editor`、`trellis2_multi_image`、`websocket_image_save`。
- `mcp_server/workflows/comfyui/` 提供 **22 套工作流**，覆盖：
  - 图像：`text2img_zimage`、`text2img_sdxl_realvis`、`text2img_base`、`flux1_dev`、`img2img_bg_replace(_multi)`
  - 纹理：`texture_seamless_v1`、`normal_map_v1`、`height_map_v1`、`roughness_map_v1`
  - 3D：`img23d_trellis2(_multi/_multi_v12_candidate)`、`img23d_pixal3d_mv_v1`
  - 视频：`text2vid_minimax_h3`、`img2vid_minimax_h3`、`minimax_h3_firstlast`、`minimax_h3_ref2vid`，以及 `video_chain24` 三段串联 24 秒成片（`chain_executor.py`）
  - 音频：`stable_audio3`、`ace_step15`
- 进度通过 ComfyUI `/prompt`、`/queue`、`/history/{prompt_id}` 与 WebSocket 跟踪；输出目录每 15 秒增量扫描入库。

### 2.5 DCC 层（Blender）

- **headless**：`BLENDER_PATH` 指向可执行文件，`run_blender_job` 支持 `import / uv / lod / optimize / preview / export`，带并发上限（`BLENDER_MAX_CONCURRENCY`）与显存下限检查。
- **live 桥**：`adapters/blender/dist/live_addon.zip` 安装到 Blender，插件监听 `127.0.0.1:9877`，支持 `create_object / transform_object / assign_material / set_camera / render_preview / save_blend / export_scene` 等结构化操作；任意 Python 执行默认禁用，需双端显式开启。

### 2.6 前端

- `static/index.html` 单页控制台：项目 / AI 模型 / 命令行 / 任务 / 批量 / 工作流 / 资产库 / 运维 / 监控 九个面板。
- `static/studio/` 提供资产中心、纹理套装、ComfyUI 面板，以及短剧平台 15 个页面（`/studio/drama/{script,characters,storyboard,image,video,audio,...}`）。
- `three-r186` 用于 GLB 预览，运行时按 `THREE_R186_DIR` 挂载静态目录（仓库不包含该副本，见第 5 节）。

### 2.7 端到端数据流

```
用户一句话
  → Agent 规划（补参数 / 选 workflow / 选模板）
  → Plan 校验（schema、路径、资源等级、审批）
  → 创建 Task + Steps（返回 task_id）
  → Scheduler 按资源等级出队 → Adapter 执行
      ├─ ComfyUI：参数映射 → 提交 → WebSocket 进度 → 产物落 staging
      ├─ Blender：子进程 / live 桥 → 模型文件
      └─ Unreal：/api/tool/execute → operation_id 轮询 → 资产落地
  → 校验（格式/尺寸/哈希）→ 登记资产库 → 审核
  → 导入 UE（import_texture / import_model）→ 场景 Actor 赋值
  → 任务报告 + 事件流（GET /api/v1/tasks/{id}/report）
```

### 2.8 关键设计取舍

| 设计 | 原因 |
| --- | --- |
| HTTP 线程不碰 UObject | UE 网络线程直接操作资产会崩；改为队列 + Game Thread 串行 |
| 任务异步化 + task_id | 生成动辄数十秒到数分钟，避免 HTTP 超时与前端假死 |
| 幂等键 + 对账 | 超时/断连后不重复产生副作用 |
| 资产先入库再导入 UE | ComfyUI 与 UE 解耦，可重放、可追溯、可审核 |
| 双份工具 schema | C++ 注册表与 Python `tools_schema.py` 各自服务运行端，需同步维护（当前均为 46） |
| 单机单 worker | 明确不做远程 Worker / 多 GPU 分布式，换来确定性与可调试性 |

---

## 3. 运行步骤

### 3.0 环境与硬件

| 项 | 要求 |
| --- | --- |
| 系统 | Windows 10/11 x64 |
| UE | 5.3+（仓库在 5.7.4 编译验证），需启用 `HTTP Server`、`EnhancedInput`、`GameplayTags` |
| 编译 | Visual Studio 2022 +「使用 C++ 的游戏开发」工作负载 |
| Python | 3.12（`pip install -r requirements.txt`） |
| 显卡 | 实测基线 RTX 4070 Ti SUPER 16 GB：1024² z-image 约 25 s、显存峰值约 15.7 GB |
| 磁盘 | 模型权重 + 资产库需求较大，建议预留 100 GB 以上 |

> 路径要求：UE 的 C++ 编译不能在含中文的目录下进行（`cl.exe` 按 GBK 解析 `.rsp`，会报 `C1083`）。若仓库路径含中文，请建立 ASCII 目录联接后再构建：
>
> ```bat
> mklink /J D:\AIXForgeBuild "D:\软件\AIXForge_SingleWorkstation\AIXForge"
> ```

### 3.1 获取代码

```bash
git clone https://github.com/rexfo9354-stack/AIXForge.git
cd AIXForge
```

仓库**不含**资产库、数据库、模型权重与 three.js 副本（见第 5 节）。全新机器首次运行会自行创建空的 `Saved/AIXForgeData` 与数据库。

### 3.2 启动 ComfyUI（生成能力）

```bash
# 本机已部署 ComfyUI 时直接用其 python 启动
cd ComfyUI-master
python main.py --listen 127.0.0.1 --port 8188 ^
    --output-directory ..\AIXForge\Saved\AIXForgeData\comfyui_output
```

- 权重放在 `ComfyUI-master/models/` 对应子目录；每套工作流需要哪些模型见 `mcp_server/workflows/comfyui/*.schema.json` 的 `x-comfyui.dependencies`。
- 验证：`curl http://127.0.0.1:8188/system_stats`。

### 3.3 启动 Ollama（自然语言，可选）

```bash
ollama serve
ollama pull qwen2.5:7b     # 或其它支持 function calling 的模型
```

仅使用 v1 API / 任务模板时可以不起 Ollama。

### 3.4 启动 Python 服务（编排 + Web 控制台）

```bash
cd AIXForge/mcp_server
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env      # 按需修改端口与路径
python web_app.py           # 默认 http://127.0.0.1:8080
```

首次启动会自动：建库 + 执行迁移、`tasks.recover()` 恢复上次状态、按 `SCHEDULER_ENABLED` 启动调度线程、启动 ComfyUI 输出扫描线程。

打开 <http://127.0.0.1:8080>，右侧「任务」面板可直接提交 4 个计划模板：

| 模板 | 用途 |
| --- | --- |
| `texture_to_ue_material_v1` | 生成纹理 → 入库 → 建材质 → 导入 UE |
| `blueprint_setup_v1` | 创建蓝图 + 组件 / 变量 / 函数 |
| `widget_setup_v1` | 创建 Widget 与控件树 |
| `gameplay_setup_v1` | InputAction / InputMapping / GameplayTag / DataTable |

### 3.5 编译并启动 UE 插件（执行能力）

**方式 A：使用自带测试工程**

1. 双击 `AIXForge/AIXForgeTest.uproject`，提示生成 VS 工程 / 编译插件时选择 Yes。
2. 或命令行构建（走 ASCII 路径）：

```bat
"%UE_5.7%\Engine\Build\BatchFiles\Build.bat" AIXForgeTestEditor Win64 Development ^
    -Project="D:\AIXForgeBuild\AIXForge\AIXForgeTest.uproject" -WaitMutex
```

**方式 B：装到已有工程**

```
AIXForge/Plugins/AIXForge  →  YourProject/Plugins/AIXForge
```

在工程 `.uproject` 中启用 `AIXForge`、`HTTPServer`、`EnhancedInput`、`GameplayTags` 后重新生成工程并编译。

启动后 Output Log 应出现：

```
LogAIXForge: AIXForge MCP server started on port 18765
LogAIXForge: AIXForge execution layer initialized
```

> 端口在 `Config/DefaultAIXForge.ini` 的 `MCPPort`，必须与 `mcp_server/.env` 的 `UE_BRIDGE_URL` 一致（本仓库为 `18765`；`8765` 常被输入法占用）。

### 3.6 启动 Blender 桥（可选）

- **headless**：在 `.env` 配置 `BLENDER_PATH`（留空则自动探测常见安装路径）。
- **live**：把 `mcp_server/adapters/blender/dist/live_addon.zip` 安装为 Blender 插件，设置访问令牌（与 `BLENDER_LIVE_TOKEN` 一致），插件监听 `127.0.0.1:9877`。

### 3.7 验证清单

```bash
# UE 插件
curl http://127.0.0.1:18765/api/health
curl http://127.0.0.1:18765/api/tools          # 期望 count = 46

# Python 服务
curl http://127.0.0.1:8080/api/status
curl http://127.0.0.1:8080/api/v1/health
curl http://127.0.0.1:8080/api/v1/health/comfyui

# 提交一个任务（异步，返回 task_id）
curl -X POST http://127.0.0.1:8080/api/v1/tasks ^
  -H "Content-Type: application/json" ^
  -d "{\"request_text\":\"生成一张石墙纹理并导入 UE\",\"workflow_id\":\"texture_seamless_v1\",\"parameters\":{\"prompt\":\"weathered stone wall\",\"width\":1024,\"height\":1024}}"
```

### 3.8 测试与备份

```bash
cd AIXForge/mcp_server
python -m pytest -q                 # 35 个测试文件、275 个用例

python -m storage.backup create     # 备份 SQLite + 资产 + 工作流
python -m storage.backup list
python -m storage.backup restore <zip>   # 需先停服务
```

### 3.9 常见问题

| 现象 | 处理 |
| --- | --- |
| UE 编译报 `C1083` | 路径含非 ASCII 字符，改用 ASCII 目录联接构建 |
| `/api/tools` 连不上 | 插件未加载 / 端口不一致 / 编辑器未启动（仅编辑器内可用） |
| 任务一直 `QUEUED` | 检查 `SCHEDULER_ENABLED`、调度器日志、队列是否打满 |
| `NEEDS_RECONCILIATION` | 副作用不确定：先核对 ComfyUI 历史与 UE 资产，再 `retry` 或取消 |
| `COMFYUI_UNREACHABLE` | ComfyUI 未启动或模型缺失，按工作流 `x-comfyui.dependencies` 补齐 |
| 显存 OOM | 降低 `width/height/steps`；16 GB 卡上 1024² 已接近上限 |
| 本地代理导致 GitHub/下载失败 | 临时关闭系统代理或为 `127.0.0.1` 加 `NO_PROXY` |

---

## 4. 仓库目录结构

```
AIXForge/
├── Plugins/AIXForge/            UE 插件（C++，46 个 Tool、HTTP 服务、主线程队列）
├── Source/                        测试工程模块与 Target 定义
├── Config/                        DefaultAIXForge.ini（端口 18765）
├── Content/                       示例蓝图与输入资产
├── docs/                          架构 / 审计 / 实现 / 运维 / 测试 / UVPS 文档
└── mcp_server/                    Python 编排层
    ├── web_app.py                 FastAPI 入口（8080）与旧版 API
    ├── agent.py                   Ollama function-calling 循环
    ├── api/v1/                    v1 路由（16 个模块）
    ├── tasks/                     状态机、调度器、补偿与对账
    ├── assets/                    staging / 版本 / 审核 / 纹理套装
    ├── adapters/comfyui/          workflow 注册、提交、进度、链式执行
    ├── adapters/unreal/           UE HTTP 客户端与执行器
    ├── adapters/blender/          headless 与 live 桥
    ├── workflows/comfyui/         22 套工作流 + JSON Schema
    ├── plans/                     4 个计划模板
    ├── storage/                   SQLite + 12 个迁移 + 备份
    ├── security/ observability/   鉴权、路径白名单、日志、资源监控
    ├── uvps/ drama/               剧本解析编排、短剧数据
    └── static/                    Web 控制台与 Studio 页面

ComfyUI-master/                    ComfyUI 源码与自定义节点
AIXForge_Studio/                 Studio 文档与 three.js 说明
kongwei_stills/                    验收静帧
```

---

## 5. 未纳入版本管理的内容

以下内容体积远超 GitHub 限制（单文件 100 MB / 建议仓库 <1 GB），只保留在本机：

| 路径 | 体积 | 说明 |
| --- | --- | --- |
| `AIXForge/Saved/` | ≈7.4 GB | 资产库 `.glb`、`AIXForge.db`、日志、ComfyUI 模型缓存 |
| `AIXForge_Studio/three.js-r186/`、`three.js-r186.zip` | ≈900 MB | three.js 上游副本，按需获取 |
| `ComfyUI-master/models/` | 数十 GB | `.safetensors` / `.ckpt` 等权重，清单见 `GITHUB_TOO_LARGE.txt` |
| `blender-5.2.5/`、`_backup/`、`_shots/`、`_edge_tmp*/` | — | 本机安装包与临时目录 |
| `mcp_server/.env` | — | 本机配置与令牌（模板见 `.env.example`） |

完整规则见根目录 `.gitignore`。仓库只保留源码、工作流、文档与少量验收截图。

---

## 6. 文档索引

| 文档 | 内容 |
| --- | --- |
| `AIXForge/README.md` | UE 插件主文档：Tool 明细、HTTP API、Cursor 代码生成 |
| `AIXForge/mcp_server/README.md` | Python 层：配置项、Web GUI、MCP、CLI |
| `AIXForge/PROJECT_ANALYSIS.md` | 早期代码级分析（工具数已增长，以 `/api/tools` 为准） |
| `AIXForge/docs/design/02_SYSTEM_ARCHITECTURE.md` | 系统分层与调用约束 |
| `AIXForge/docs/architecture/*` | 任务模型、资产模型、API 契约、ComfyUI、Unreal、Agent |
| `AIXForge/docs/implementation/*` | 各阶段实施记录（含 UE 5.7、img23d 实验） |
| `AIXForge/docs/operations/02_OPERATIONS.md` | 日志、备份、升级、回滚、资源基线 |
| `AIXForge/docs/audit/*` | API / 工具 / 线程安全基线 |
| `AIXForge/docs/uvps/*` | UVPS 剧本编排契约与校验 |
| `AIXForge/docs/testing/*` | 验收与基线测试说明 |
