# MIGRATION_PLAN — 渐进式迁移与阶段实施计划

- 审计日期：2026-11-03
- 依据：`docs/implementation/PHASE_00~07`、`docs/architecture/*`、`.cursor/rules/01-compatibility.mdc`
- 原则：**只增不改、旧契约冻结、Adapter 隔离、每阶段可回滚、人工审批后才进入下一阶段**

## 1. 兼容性冻结基线

以下内容在任意阶段都不得删除/重命名（详见 `API_BASELINE.md`、`TOOL_BASELINE.md`）：

1. UE 3 个端点：`GET /api/health`、`GET /api/tools`、`POST /api/tool/execute`。
2. UE 35 个工具名与现有必填参数；响应顶层 `success/message/data`。
3. Web 21 个路由，特别是 `/api/chat`、`/api/chat/reset`、`/api/tool/execute`、`/api/status`。
4. MCP 35 个工具的 `name/description/inputSchema`。
5. CLI `--model`、`--ollama-url`。
6. 配置键：`UE_BRIDGE_URL`、`UE_BRIDGE_TIMEOUT`、`OLLAMA_*`、`WEB_*`、`MAX_TOOL_ROUNDS`、`ENABLE_SHELL`、`SHELL_*`、`PROJECT_*`。

新增能力一律使用：
- 新端点：`/api/v1/...`
- 新字段：只能追加（可选）
- 新工具：不得改变旧 35 个工具的行为

## 2. 目标代码边界（不搬迁现有文件）

按 `docs/design/02_SYSTEM_ARCHITECTURE.md:36` 的推荐边界，在 `mcp_server/` 内**新增**包，保留现有扁平模块：

```
mcp_server/
  config.py, agent.py, web_app.py, server.py, nl_chat.py, ...   # 保持不变
  api/                 # 新增：v1 路由（tasks/workflows/assets）
  tasks/               # 新增：模型、集中状态机、TaskService、Scheduler、报告
  storage/             # 新增：SQLite 连接、迁移、仓储
  adapters/
    comfyui/           # 新增：健康、registry、提交、跟踪、输出校验
    unreal/            # 新增：UE 客户端、operation 状态
  assets/              # 新增：Asset/AssetVersion、staging、hash、审核
  orchestration/       # 新增：Plan schema、Validator、Orchestrator
  workflows/
    comfyui/           # 新增：workflow JSON 与 schema
  observability/       # 新增：结构化日志、request/task/step id
  security/            # 新增：路径根校验、审批策略、shell 白名单
```

**不迁移**：`agent.py`、`web_app.py`、`tools_schema.py`、`ue_bridge_client.py`、`project_scanner.py`、`shell_runner.py`、`static/`、`recipes/`。

## 3. 数据目录（新增，位于仓库外或 `Saved/` 下）

`docs/design/03_DEPLOYMENT_RESOURCE.md:14-21` 建议：

```
AIUEBridgeData/
  database/            # SQLite + 迁移版本
  workflows/comfyui/   # workflow JSON + schema
  tasks/{task_id}/{inputs,outputs,logs}/
  assets/{staging,library,approved,rejected}/
  cache/ logs/ backups/
```

建议根目录：`Saved/AIUEBridgeData/`（已存在 `Saved/`，且被 UE 忽略），避免污染源码。

## 4. 需要人工批准的决策

| ID | 决策 | 建议默认 | 影响 |
|---|---|---|---|
| D-01 | 端口基线 | **18765**（与 INI/`.env` 一致），修正 README | 兼容性 |
| D-02 | 恢复根 `.uproject` | 从 `_StandaloneTargets/AIUEBridgeTest.uproject.bak` 复制回根目录 | 构建/启动 |
| D-03 | 旧插件副本 `Plugins/AIUEBridge` | 先保持禁用；确认唯一源码后归档/删除 | 防误改 |
| D-04 | 旧 `/api/tool/execute` 异步化 | 保持同步；新增 `/api/operation/{id}` | 兼容 |
| D-05 | ComfyUI 安装/版本 | PHASE 01 前提供 | 实测 |
| D-06 | Shell | 默认 `ENABLE_SHELL=false`；如需保留改白名单 | 安全 |
| D-07 | 测试框架 | `pytest` + `pytest-asyncio` + `httpx` MockTransport | 回归 |

## 5. 阶段计划

### PHASE 00.5 — P0 安全/构建前置修复（建议插入）

> PHASE 00 审计本身不改业务代码；以下修复需用户明确批准后执行。

| 任务 | 文件范围 | 验收 | 回滚 |
|---|---|---|---|
| 恢复根 `.uproject` | 根目录新增 `AIUEBridgeTest.uproject`（内容来自 `.bak`） | UE 可识别项目；不改变 Target | 删除新增文件 |
| 初始化 git 基线 | `.gitignore` + 首次提交 | `git status` 可用 | 不适用 |
| Shell 默认关闭 | `config.py` 默认值、`.env.example`，不改 `web_app.py` 路由 | 未显式启用时 `/api/shell/run` 返回 403 | 改回默认值 |
| 端口/文档统一 | `README.md`、`mcp_server/README.md` 改 18765 | 文档与 INI/`.env` 一致 | 还原文档 |
| CORS 收敛 | `web_app.py:304-313` 仅允许当前 host/port | 换端口后仍可访问当前 origin | 还原代码 |

**风险**：恢复 `.uproject` 可能触发重新生成工程/编译；需先备份 `Intermediate/`、`Binaries/`。

### PHASE 01 — ComfyUI Adapter

| 项 | 内容 |
|---|---|
| 新增文件 | `adapters/comfyui/client.py`、`registry.py`、`validator.py`、`outputs.py`、`workflows/comfyui/*.json`、`workflows/comfyui/*.schema.json` |
| 配置 | `COMFYUI_URL`、`COMFYUI_TIMEOUT`、`COMFYUI_WS_TIMEOUT` |
| 契约 | `GET /api/v1/workflows`；内部 `submit/poll/history/interrupt` |
| 测试 | 用 `httpx.MockTransport` 覆盖提交、排队、完成、失败、超时未知；真实联调在 ComfyUI 安装后 |
| 禁止 | Agent 注入任意 workflow JSON；把 output 当资产库；修改 UE 插件 |
| 验收 | 指定 workflow 提交→prompt_id→跟踪→staging→校验→SHA-256；故障明确报告 |
| 回滚 | 删除新增包与配置键；旧 Web/CLI 不受影响 |

### PHASE 02 — 持久化任务系统

| 项 | 内容 |
|---|---|
| 新增文件 | `tasks/models.py`、`state_machine.py`、`service.py`、`scheduler.py`、`reports.py`；`storage/db.py`、`migrations/0001_init.sql` |
| 表 | `tasks`、`task_steps`、`task_events`、`schema_migrations` |
| 状态 | Task：DRAFT/VALIDATING/QUEUED/RUNNING/SUCCEEDED/FAILED/CANCELLED/NEEDS_REVIEW/NEEDS_RECONCILIATION；Step：PENDING/READY/RUNNING/SUCCEEDED/FAILED/RETRY_WAIT/CANCEL_REQUESTED/CANCELLED/SKIPPED/UNKNOWN_OUTCOME |
| API | `POST/GET /api/v1/tasks`、`/events`、`/report`、`/cancel`、`/retry` |
| 并发 | 单进程有界队列；GPU_HEAVY=1；CPU_IO 有限并发 |
| 禁止 | HTTP handler 执行长任务；RUNNING 全量重置为 PENDING |
| 验收 | 重启保留任务/事件；已完成步骤不重复；未知副作用 `UNKNOWN_OUTCOME` |
| 回滚 | 关闭新路由；保留 DB 文件；旧入口不变 |

### PHASE 03 — 资产管理

| 项 | 内容 |
|---|---|
| 新增文件 | `assets/models.py`、`service.py`、`validator.py`、`hashing.py` |
| 表 | `assets`、`asset_versions`（SHA-256、size、format、dimensions、source、task_id、review_status） |
| 规则 | 默认新版本；同名不同 hash 视为不同版本；重复 hash 可识别；不移动/删除 UE Content |
| API | `GET /api/v1/assets`、`GET /api/v1/assets/{id}` |
| 验收 | 版本/去重/来源/审核状态可追溯；未审核不标 approved |
| 回滚 | 停用新路由；资产文件保留在 staging/library |

### PHASE 04 — UE 安全生产工具

| 项 | 内容 |
|---|---|
| 新增（Python） | `adapters/unreal/client.py`（operation 轮询/超时） |
| 新增（UE） | 主线程命令队列、`GET /api/operation/{id}`、纹理导入、材质模板、保存、截图 |
| 保留 | 35 个旧工具与 3 个旧端点；旧工具内部改为经队列执行 |
| 安全 | 项目身份/Content 根校验；默认不覆盖/删除；批量上限；`risk_level`/`requires_editor`/`approval` |
| 测试 | 真实 UE 导入纹理→建材质→保存→截图；UE 未启动明确报错；并发/超时/未知结果 |
| 回滚 | 关闭新工具；保留旧同步路径；队列可旁路（仅调试） |

### PHASE 05 — 端到端编排

| 项 | 内容 |
|---|---|
| 新增 | `orchestration/plan_schema.py`、`validator.py`、`orchestrator.py`、`approval.py` |
| 链路 | Agent plan → Validator → Task/Steps → Scheduler → ComfyUI → Asset → UE → Report |
| API | Web/CLI/MCP 统一调用 `/api/v1/tasks`；MCP 长任务快速返回 task_id |
| 禁止 | Agent 执行长任务；任意节点/命令注入；UE 失败重跑已成功纹理 |
| 验收 | README 首版闭环 + 故障测试（ComfyUI 停、UE 停、API 重启、路径越权、磁盘不足） |
| 回滚 | 停用编排路由；旧 `/api/chat` 仍可单独调用工具 |

### PHASE 06 — 工作流扩展

新增 texture/image recipes、批量上限、资产标签/检索/审核、任务 UI、蓝图/Widget/Gameplay 任务化封装。每个 workflow 必须有 schema、资源等级、依赖、测试输入、预期输出。仍为单工作站。

### PHASE 07 — 稳定性与发布

峰值 GPU/RAM 实测、故障注入、恢复/幂等/未知结果复测、日志轮转、备份恢复演练、Shell 关闭、CORS/LAN/认证检查、安装/升级/回滚手册。发布门槛：无 P0/P1、关键测试通过、备份恢复成功、无数据丢失/重复副作用、人工批准。

## 6. 数据库迁移策略

- SQLite 文件：`AIUEBridgeData/database/aiuebridge.db`。
- 迁移目录：`mcp_server/storage/migrations/`，文件名 `0001_init.sql`、`0002_...sql`。
- 启动时读取 `schema_migrations`，按版本顺序执行，事务包裹。
- **禁止**删除数据库或破坏性 down migration；回滚以文件备份 + 新迁移修正。
- 备份：`backups/*.db`，恢复演练在 PHASE 07 做。
- 连接使用 `sqlite3` 标准库；写操作短事务；长任务不在事务内。

## 7. 回滚总则

| 场景 | 回滚方式 |
|---|---|
| 新增 Python 包 | 删除包 + 移除路由/配置注册 |
| 新增 API | 关闭路由开关；旧路由未改 |
| UE 插件改动 | 保留旧端点与旧工具；新队列可配置旁路；回退 DLL/源码 |
| DB 迁移 | 恢复备份 DB；用新迁移修正，不删表 |
| 配置变更 | `.env`/INI 备份后还原 |
| 文档修正 | 保留原值记录，便于回退 |

## 8. 开放问题

1. UE 5.3 HTTPServer 回调线程实测结果（决定 PHASE 04 兼容模式）。
2. ComfyUI 安装路径、版本、自定义节点、模型清单（PHASE 01 前置）。
3. 资源根目录选 `Saved/AIUEBridgeData` 还是仓库外独立目录。
4. 是否允许引入 `websockets`、`Pillow`、`pytest`。
5. 是否将 `Plugins/AIUEBridge` 旧副本归档（建议归档而非删除）。
