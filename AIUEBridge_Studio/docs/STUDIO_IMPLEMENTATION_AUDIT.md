# AIUEBridge Studio 仓库审查与第一阶段实现计划

审查日期：2026-11-23  
范围：`D:\AIUEBridge_Build\AIUEBridge`、`D:\AIUEBridge_Build\ComfyUI-master`、`mcp_server`、`Plugins\AIUEBridge`  
本轮结论：只审查并锁定第一阶段计划。不改现有模块，不新增业务代码。

Studio 目录目前只有任务书。可运行系统在 AIUEBridge 仓库。第一阶段代码应加在现有 FastAPI（`mcp_server`）上，不另起服务。

## 1. 目录与运行拓扑

```
D:\AIUEBridge_Build\
├── AIUEBridge\                  UE 5.3 工程 + FastAPI + 插件
│   ├── mcp_server\              Python 3.12，FastAPI :8080
│   ├── Plugins\AIUEBridge\      实际生效的 Editor 插件，HTTP :18765
│   ├── Source\AIUEBridgeTest\   游戏模块，不是插件源码
│   ├── docs\                    已有架构与阶段文档
│   └── Saved\AIUEBridgeData\    默认 SQLite、资产库、工作流副本
├── ComfyUI-master\              ComfyUI 0.42.0，默认 127.0.0.1:8188
└── AIUEBridge_Studio\           本任务工作区，尚无应用代码
```

已核对的进程边界：

| 组件 | 地址 | 入口 |
|---|---|---|
| FastAPI / 现有控制台 | `127.0.0.1:8080` | `mcp_server/web_app.py` |
| UE 插件 | `127.0.0.1:18765` | `Plugins/AIUEBridge`，`Config` 中 `MCPPort=18765` |
| ComfyUI | `127.0.0.1:8188` | `ComfyUI-master/main.py`，`--listen` 默认 `127.0.0.1`，`--port` 默认 `8188` |
| Ollama | `127.0.0.1:11434` | `mcp_server/.env.example` |
| SQLite | `{DATA_ROOT}/database/aiuebridge.db` | `storage/db.py`，WAL，按迁移文件顺序执行 |

`README.md` 和 `PROJECT_ANALYSIS.md` 有过时描述（工具数量、`Source/AIUEBridge`、端口 8765）。以当前源码为准：插件源码在 `Plugins/AIUEBridge/Source/AIUEBridge`，工具注册在 `AIToolRegistry.cpp`，共 44 个工具。

## 2. FastAPI 路由组织

`web_app.py` 保留旧控制台路由（`/api/chat`、`/api/tool/execute`、`/api/status` 等），并挂载 `mcp_server/static`。`API_V1_ENABLED=true` 时 `api/v1/__init__.py` 的 `install_v1()` 再挂上 `/api/v1`。v1 初始化失败时旧 GUI 继续可用。

`api/v1/router.py` 聚合：

| 模块 | 前缀内路径 | 现状 |
|---|---|---|
| `tasks.py` | `/tasks` | 创建、列表、详情、事件、报告、取消、重试 |
| `assets.py` | `/assets` | 列表、导入、详情、预览、版本、对比、标签、审核、软删除、UE 导入 |
| `workflows.py` | `/workflows`、`/batches` | 列表、登记、schema、校验、默认工作流、受限批量 |
| `health.py` / `ops_routes.py` / `auth_routes.py` / `config_routes.py` / `cpp_routes.py` | 健康、备份、账号、配置、C++ 构建 | 保持不动 |

统一响应在 `api/v1/http_utils.py` 的 `ok()`。错误码在 `observability/errors.py`。

身份在 `security/access.py`：

- 本机回环访问 `/api/*` 直接放行。
- 非本机必须有 `WEB_AUTH_TOKEN` 或登录会话。
- 角色：`admin` 全放行，`operator` 可写但不能 DELETE，`viewer` 只读，`enterprise` 只能读本项目任务和资产。
- 企业项目范围来自 JWT，落在 `tasks.enterprise_project_code`。资产本身没有项目列，通过 `task_id` 回查。

这与验收项「未登录不能通过代理访问 ComfyUI」不是同一道门。现有回环放行不能套用到 ComfyUI 代理上。代理要单独校验会话，不能只靠 iframe。

## 3. 数据库与迁移

迁移目录：`mcp_server/storage/migrations/`。`Database.migrate()` 用 `schema_migrations` 记录版本，单文件在一个事务里逐条执行。约定是只增不改，禁止删库。

| 版本 | 内容 |
|---|---|
| `0001_init.sql` | `tasks`、`task_steps`、`task_events`、`assets`、`asset_versions`、`workflows` |
| `0002_phase06_expansion.sql` | `workflows` 追加依赖/测试/批量列；`asset_tags`；`task_batches` |
| `0003_accounts.sql` | `users`、`auth_sessions` |
| `0004_enterprise_project.sql` | `tasks.enterprise_project_code` |

已有表已经覆盖任务书里这些名字的能力，第一阶段不新建同义表：

| 任务书建议 | 现有实现 | 决定 |
|---|---|---|
| `aiue_assets` | `assets` | 扩展查询，不改名、不复制 |
| `aiue_asset_versions` | `asset_versions` | 沿用。版本文件、SHA-256、尺寸、格式已在此 |
| `aiue_asset_files` | `asset_versions.stored_path` | 一版本一文件，不拆文件表 |
| `aiue_asset_tags` | `asset_tags` | 沿用 |
| `aiue_asset_ue_bindings` | `assets.ue_object_path` | 第一阶段只读现有列。多绑定留到第三批 |
| `aiue_workflows` | `workflows` | 沿用当前行。草稿/不可变版本是第二批的新表 |

迁移风险：

- 新迁移必须是 `0005_*.sql` 起，只 `CREATE TABLE` 或 `ALTER TABLE ADD COLUMN`。
- 不要改 `0001`–`0004`，已部署库不会重放。
- `assets` 有 `UNIQUE(logical_name, asset_type)`。同名同类型走新版本，不能改成允许多行，否则现有登记和去重测试会断。
- `workflows` 一行只代表当前版本。`register()` 会 `UPDATE` 该行并把版本号加一，旧文件留在磁盘 `workflows/comfyui/{id}/vN/`，但 API 查不到旧版本。第二批要加版本表，不能把现有 `register()` 改成原地覆盖语义，也不能让生产任务读到草稿。
- 资产没有 `project_id`。项目筛选应连接 `tasks.enterprise_project_code`。不要在第一阶段引入第二套项目主数据。

## 4. 已有能力：可以复用

### 4.1 资产管理

`assets/service.py` + `assets/validator.py` + `assets/hashing.py` + `assets/executor.py`。

已有：

- 登记、按 SHA-256 去重、同名不同内容自动加版本。
- PNG / JPEG / EXR 头校验、宽高、大小上限。不依赖 Pillow。
- 库路径：`{DATA_ROOT}/assets/library/{asset_id}/v{n}/`。生成物先在 staging，再归档。
- 审核状态：`PENDING_REVIEW`、`APPROVED`、`REJECTED`、`SUPERSEDED`。
- 派生阶段：`REGISTERED`、`IMPORTED_TO_UE`、`APPROVED`、`VALIDATED`。
- 标签全量替换，标签正则 `^[a-z0-9][a-z0-9_-]{0,31}$`，每资产最多 20 个。
- 列表过滤：审核状态、任务、类型、标签、名称 `LIKE`、`limit/offset`。企业令牌下按项目过滤。
- 预览：`GET /api/v1/assets/{id}/preview`，PNG/JPEG/WEBP/GIF/BMP。EXR 明确 415。
- 软删除要 `confirm=true`。
- UE 导入：未 `APPROVED` 返回 409。调用 `import_texture`。

来源记录不完整。`AssetRegisterExecutor` 写入版本 metadata 的只有 `prompt_id`、`workflow_id`、`source_step_id`。适配器其实还返回 `version`、`checksum`、`parameters_applied`，没有写入资产。Seed、模型、prompt 正文、分辨率之外的工作流版本、生成时间需要在登记时补进 metadata，不新造资产主表。

### 4.2 ComfyUI Adapter

`adapters/comfyui/`：`client.py`、`registry.py`、`adapter.py`、`executor.py`、`validator.py`、`outputs.py`。

已有：

- `POST /prompt`、`GET /queue`、`GET /history/{prompt_id}`、`POST /interrupt`、`GET /view`、`GET /system_stats`、`GET /object_info`。
- 跟踪超时记 `UNKNOWN_EXECUTION_OUTCOME`，不把未知状态自动重跑。
- 工作流从 `workflows` 表加载，校验文件 SHA-256，按 `schema.x-comfyui.mapping` 写节点输入。
- 模型依赖缺失返回 `DEPENDENCY_UNAVAILABLE`。自定义节点缺失交给 ComfyUI 提交错误。
- 输出校验后写入 staging，不直接进资产库。

调度：`tasks/scheduler.py` 单线程 worker，注释写明等价于 `GPU_HEAVY=1`。一步接一步执行，队列有上限。正式生成必须继续走这个调度器。官方前端里的 Queue 按钮如果直连 ComfyUI，会绕过互斥，第二批代理必须拦截 `POST /prompt`。

### 4.3 工作流注册

`workflows/service.py` 加 6 个模板：

- `text2img_base`
- `text2img_zimage`
- `texture_seamless_v1`
- `normal_map_v1`
- `roughness_map_v1`
- `height_map_v1`

每个模板有 `*.schema.json`。`x-comfyui` 含 mapping、outputs、limits、dependencies。启动时仅在工作流表为空时登记，避免覆盖已有默认项。

已有 API：`GET/POST /api/v1/workflows`、`GET /workflows/{id}`、`GET/POST /workflows/{id}/validate`、`GET /workflows/{id}/schema`。没有草稿、测试执行、发布、版本列表、按版本运行。当前 `validate` 是 JSON/Schema 静态校验，不是一次 ComfyUI 试跑。

状态机 `DRAFT → VALIDATING → TESTED → PUBLISHED → DEPRECATED` 不存在。现有行只有 `enabled` 和递增的 `version`。这是第二批，不放进第一阶段。

### 4.4 任务状态机

`tasks/state_machine.py` 是唯一合法迁移入口。

任务：`DRAFT → VALIDATING → QUEUED → RUNNING → SUCCEEDED`，另有 `FAILED`、`CANCELLED`、`NEEDS_REVIEW`、`NEEDS_RECONCILIATION`。

步骤：`PENDING`、`READY`、`RUNNING`、`SUCCEEDED`、`FAILED`、`RETRY_WAIT`、`CANCEL_REQUESTED`、`CANCELLED`、`SKIPPED`、`UNKNOWN_OUTCOME`。

垂直切片在 `plans/builder.py` 的 `texture_to_ue_material_v1`：

`workflow` → `asset_register` → `ue_import_texture` → `ue_create_material` → `ue_save_asset` → `ue_capture_screenshot`

重启恢复已实现：不能把所有 `RUNNING` 重置后重跑。第一阶段只读这些任务和步骤，用来在资产详情里显示来源任务。

### 4.5 UE 插件

`AISafeProductionTools` 已注册：

- `get_project_info`
- `import_texture`（`file_path` / `package_path` / `asset_name`，默认不覆盖，只允许 `/Game/`）
- `create_material_from_texture`（只接 BaseColor，Roughness=0.8、Metallic=0 常量）
- `add_material_texture_sample`（BaseColor、Metallic、Specular、Roughness、Normal、EmissiveColor、AmbientOcclusion）
- `set_material_texture_parameter`
- `save_asset`
- `capture_editor_screenshot`（写到 `Saved/AIUEBridge/Screenshots`）

Python 侧参数翻译在 `adapters/unreal/client.py`：`source_path→file_path`，`content_path→package_path`，截图 `name→filename`。

HTTP 200 不代表 UE 成功。未知结果走 `GET /api/operation/{id}`。第一阶段不改 C++。多通道材质自动创建属于第三批，现有 `add_material_texture_sample` 够以后使用。

### 4.6 现有前端

没有 React、Vue、路由或组件库。`mcp_server/static/index.html` 是一块三栏页面，脚本是普通 JS：

- `app.js`、`tasks-ui.js`、`batch-ui.js`、`asset-library-ui.js`、`ops-ui.js`、`monitor-ui.js`
- `assets-ui.js` 是聊天里的 UE 蓝图卡片，不是生成资产库

资产库面板已能按审核状态和名称检索、打开详情、看预览、通过或驳回。没有：

- `/studio/assets` 这类路由
- 项目、类型、标签的完整筛选条
- 网格/列表切换
- 缩略图网格
- 分页控件（API 已有 limit/offset，界面一次拉一页但没有翻页）
- Preview / Versions / Generation / UE Integration / History 分页
- Texture Set
- PBR 预览

第一阶段新增独立页面，不改 `index.html` 的现有面板，避免控制台回归。

## 5. 尚未存在、需要新增的能力

| 能力 | 阶段 | 做法 |
|---|---|---|
| Studio 资产浏览器与详情 | 第一批 | 新页面 + 只读复用现有资产 API，缺的筛选用新查询函数 |
| 来源字段补全 | 第一批 | 登记时把已有适配器结果写入 `asset_versions.metadata_json`，不改表名 |
| Texture Set | 第一批 | 新表，不把贴图集合并进 `assets` |
| PBR Preview | 第一批 | 浏览器 Three.js，不占 ComfyUI 进程 |
| 任务结果 / UE 路径关联展示 | 第一批 | 读 `task_id`、`ue_object_path`、任务事件 |
| 官方前端嵌入、代理、WebSocket | 第二批 | 固定 `comfyui-frontend-package==1.55.18`，不 fork |
| 草稿、校验试跑、不可变发布 | 第二批 | 新版本表。生产任务只能引用 `PUBLISHED` |
| 审批、依赖清单、贴图质量、多通道 UE 材质、完整血缘 | 第三批 | 单独做，不塞进第一批 |

## 6. 官方 ComfyUI 前端如何接入

本地事实：

- ComfyUI 核心 `comfyui_version.py` 为 `0.42.0`。
- `requirements.txt` 固定 `comfyui-frontend-package==1.55.18`，另有 `comfyui-workflow-templates==0.11.89`、`comfyui-embedded-docs==0.5.14`。
- 官方前端由这套 ComfyUI 进程在站点根路径提供，不是仓库里的一份前端源码。
- 默认只监听 `127.0.0.1:8188`。保持这个绑定，不改成 `0.0.0.0`。

接入约束：

1. 不复制第二套 ComfyUI，不 fork `Comfy-Org/ComfyUI_frontend`，不在 Studio 里画节点。
2. 前端版本先锁定已经写在本机 requirements 里的 `1.55.18`。未在本机打开过画布、上传和 WebSocket 之前，不升级版本。
3. 不假设前端能挂在任意子路径。`1.55.18` 的页面、`/api`、`/ws`、上传和预览要先用本机实例探一遍，再决定嵌入方式。
4. 推荐形态：本机反向代理以站点根路径呈现现有 8188，例如只绑定 `127.0.0.1` 的另一个端口。Studio 编辑页用 iframe 指向代理，不把 `8188` 写给浏览器。
5. 代理校验 Studio 登录态和角色。`viewer` 不能保存或发布。回环放行不适用于这条代理。
6. 代理可转发静态资源、节点信息、上传、预览和 `/ws`。`POST /prompt` 与 `POST /interrupt` 不直接转发，否则用户在官方画布点运行会绕过单 worker GPU 队列。试跑必须进现有调度器，并只允许已保存草稿或已发布版本。正式生产只接受已发布版本 ID。
7. 草稿存在 FastAPI 的新版本表里。ComfyUI 的 userdata 只作为画布会话，不当作发布源。

第二批开始前的探测清单（只读，不改 ComfyUI）：

- 打开 `http://127.0.0.1:8188/`，确认前端包版本与画布可加载。
- 记录静态资源是根路径还是带前缀。
- 用现有工作流 JSON 加载到画布，确认 API prompt 与现有 `x-comfyui.mapping` 的 API 格式差异。现有模板是 API prompt 形态，官方画布默认是 graph 形态，两边都要存。
- 验证 `/ws` 握手和 `/upload/image`。
- 确认代理拦截 `/prompt` 后，画布仍能添加节点和连线。运行按钮改为调用 FastAPI 测试接口。

## 7. 第一阶段实现计划

目标对应验收 A、B 的前半，以及 E 的只读关联。不实现工作流编辑器、发布和生产任务改道。

### 7.1 数据

新迁移 `mcp_server/storage/migrations/0005_studio_texture_sets.sql`：

- `texture_sets`：id、name、project_code（可空，对应现有 enterprise project code）、resolution_w、resolution_h、texture_format、uv_tiling_x、uv_tiling_y、workflow_id、workflow_version（整数，指向当时的 workflows.version）、task_id、created_at、updated_at。
- `texture_set_channels`：texture_set_id、channel、asset_id、asset_version_id。通道限定 BaseColor、Normal、Roughness、Metallic、AO、Height、Opacity、Emissive。每套每通道一行。
- `texture_set_previews`：texture_set_id 主键，保存模型、单通道、UV、normal strength、roughness、metallic、height scale、灯光、背景、质量、是否暂停。这是预览配置，不是第二份贴图。

不修改 `assets` 的列语义。来源补全写进现有 `metadata_json`：prompt、seed、model、workflow_id、workflow_version、task_id、sha256、format、width、height、generated_at、ue_object_path。缺的字段留空，不伪造。

`asset_register` 在现有 executor 里多抄适配器已经返回的 `version`、`checksum`、`parameters_applied`。这是登记补字段，不改变去重和版本号规则。

### 7.2 接口

全部挂在现有 `/api/v1`，不改已有路径的请求和响应。

新增：

- `GET /api/v1/studio/assets`：在现有列表上增加显式 `project_code` 查询（内部仍 join tasks）。返回当前版本的宽高、sha256、审核状态、缩略图 URL。
- `GET /api/v1/studio/assets/{id}`：现有详情加上任务摘要和 metadata 里的来源字段。页面五个 Tab 用这一份数据，不拆五个必须新写的业务接口。
- `GET/POST /api/v1/texture-sets`
- `GET/PATCH /api/v1/texture-sets/{id}`
- `PUT /api/v1/texture-sets/{id}/channels/{channel}`
- `POST /api/v1/texture-sets/{id}/check`
- `PUT /api/v1/texture-sets/{id}/preview`

完整性检查返回结构化结果，不因为缺通道而删数据：

- 必需通道默认 BaseColor、Normal、Roughness。Metallic 缺失记警告，不记失败。AO、Height、Opacity、Emissive 可选。
- 已绑定通道的宽高必须一致。
- 文件必须存在于资产库根目录内。
- 用现有 `validate_asset_bytes` 再解码一次。
- SHA-256 必须与 `asset_versions.sha256` 一致。
- Normal：PNG/JPEG 能解码，且不是单通道纯色占位。不在第一阶段做完整法线向量分布检测，该项标为「基础检查」，深度质量检测留到第三批。

UE 导入继续调用现有 `POST /api/v1/assets/{id}/ue-import`。详情页只显示绑定路径和任务步骤结果。未审核资产仍然不能导入。

### 7.3 页面

由现有 FastAPI 提供，静态文件放在 `mcp_server/static/studio/`，不引入构建链：

- `GET /studio/assets`
- `GET /studio/assets/{asset_id}`
- `GET /studio/texture-sets/{texture_set_id}`

页面能力：

- 项目、类型、标签、搜索、网格/列表、缩略图、分页、审核/版本状态。
- 详情 Tab：Preview、Versions、Generation、UE Integration、History。History 读 `task_events`。
- Texture Set 编辑通道、运行检查、打开 PBR。
- PBR 使用 vendored Three.js（不依赖外网 CDN）和 `MeshStandardMaterial`。模型：Sphere、Plane、Cube、Cylinder。
- BaseColor 使用 sRGB。Normal、Roughness、Metallic、AO 使用非颜色空间。Height 只驱动预览位移或凹凸，不送进 ComfyUI。
- UE 法线是 DirectX，绿色通道朝向与 Three.js/glTF 相反。预览里翻转 Normal 的 G 通道，并在界面标明。
- 单通道、组合、UV Tiling、Normal Strength、Roughness、Metallic、Height Scale、模型旋转、灯光预设、背景、低分辨率、暂停 `requestAnimationFrame`。这些都在浏览器 GPU 上，不向 ComfyUI 提交任务。

### 7.4 明确不做

- 不重构 `AssetService` 的登记事务。
- 不改 `index.html` 控制台。
- 不改任务状态机、调度器 worker 数量、ComfyUI 启动参数。
- 不杀 UE 或 ComfyUI 进程。
- 不实现节点画布、工作流发布、第二套执行引擎。
- 不把 Texture Set 存成 `assets.asset_type`。
- 不自动重跑 `UNKNOWN_OUTCOME`。

### 7.5 新文件

```
mcp_server/storage/migrations/0005_studio_texture_sets.sql
mcp_server/assets/texture_sets.py
mcp_server/api/v1/studio_assets.py
mcp_server/api/v1/texture_sets.py
mcp_server/api/v1/studio_pages.py
mcp_server/static/studio/assets.html
mcp_server/static/studio/asset.html
mcp_server/static/studio/texture-set.html
mcp_server/static/studio/studio.css
mcp_server/static/studio/studio.js
mcp_server/static/studio/pbr-preview.js
mcp_server/static/vendor/three.min.js
mcp_server/tests/test_studio_assets.py
mcp_server/tests/test_texture_sets.py
```

小改、保持原行为：

- `api/v1/router.py`：挂上新路由。
- `assets/executor.py`：多写入已返回的来源字段。
- `api/v1/services.py`：构造 Texture Set 服务。

### 7.6 测试与运行

在 `mcp_server` 用现有 pytest（Python 3.12）：

```
python -m pytest tests/test_assets.py tests/test_studio_assets.py tests/test_texture_sets.py tests/test_workflows.py tests/test_tasks.py
```

第一阶段新增用例：

- 列表筛选、分页、缩略图 URL 不读出库外路径。
- 同名资产仍只增加版本，不新建重复主记录。
- Texture Set 通道绑定必须指向真实 asset version。
- 分辨率不一致、文件缺失、SHA-256 不符时检查失败。
- 预览配置可保存再读出。
- 未审核资产的 UE 导入接口仍是 409。
- 现有 `test_assets.py`、`test_tasks.py`、`test_workflows.py` 全绿。

手工路径：

1. 用现有任务模板跑一次纹理生成，或用 `POST /api/v1/assets/import` 放入四张贴图。
2. 打开 `http://127.0.0.1:8080/studio/assets`，看到缩略图和来源。
3. 打开详情，核对版本、SHA-256、workflow、task。
4. 创建 Texture Set，绑定 BaseColor、Normal、Roughness、Metallic，改 UV 并保存。
5. 暂停预览后，ComfyUI 队列仍只由 FastAPI 调度器占用。

PBR 和页面交互需要浏览器点选验证。本机若没有已登录的 ComfyUI 生成结果，用导入接口造数据，并在阶段说明里写明没有跑通真实 GPU 生成。

## 8. 第二、三批只记录边界

第二批才做：固定 1.55.18 的代理与 WebSocket、`/studio/workflows`、草稿、试跑、不可变发布、`POST /api/v1/workflow-versions/{version_id}/run`。发布后的行禁止 UPDATE 内容列；修改必须新建草稿版本。现有 `POST /api/v1/workflows` 保留，供当前模板登记，不当成画布发布。

第三批才做：审批、依赖台账、法线/粗糙度质量插件、按 Texture Set 自动创建多通道材质、完整血缘图。UE 侧已有 `add_material_texture_sample`，第三批优先编排现有工具，不先改插件。

## 9. 本轮变更

| 文件 | 动作 |
|---|---|
| `AIUEBridge_Studio/docs/STUDIO_IMPLEMENTATION_AUDIT.md` | 新增本审查与第一阶段计划 |
| 业务代码、数据库、ComfyUI、UE 插件 | 未修改 |

未完成：资产浏览器、Texture Set、PBR、官方前端代理、工作流版本。确认本计划后从第 7 节的迁移和只读页面开始编码。

## 10. 追加基线：图生3D Trellis2 多视图批量生产与质检

第 9 节记录的是上一轮审查状态。当前已确认真实跑通的图生3D工作流为 `img23d_trellis2_multi`（59 节点、91 条引用、13 个模板变量、输出节点 322），冻结版本 v11，且原始 JSON / schema SHA-256 与 `workflows/img23d_trellis2_multi.lock.json` 一致。

后续实施必须以 `AIUEBridge/docs/implementation/PHASE_14_IMG23D_TRELLIS2_MULTI.md` 为具体依据：保留现有 Pixal3D → Trellis2 → Remesh/Decimate/Unwrap → 烘焙/材质应用 → Save3DAdvanced 链路；背景移除、多图拆分和三视角条件按原节点保留；显式补洞、Weld、UV 重叠/拉伸检测、质量评分、GLB/FBX 变体导出作为外围任务步骤接入，不覆盖原始工作流。

批量入口继续使用 `POST /api/v1/batches`，质检配置作为任务级 / 步骤级字段传入，禁止塞进工作流 `parameters`（schema `additionalProperties=false`）。QA 失败进入 `NEEDS_REVIEW`，不自动重试、不自动导入 UE。

本轮只更新文档；`img23d_trellis2_multi.json`、schema、ComfyUI、UE 插件和业务代码均未修改。
