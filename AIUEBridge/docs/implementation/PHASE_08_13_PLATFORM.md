# PHASE 08–13 — 生产闭环与平台化

把 v1.0.0（`320465f`）之后的 Web 控制台从「单任务能跑通」推进到「日常可用」：补齐批量与资产审核面板、资产一键导入 UE、系统资源监控、任务模板表单化与报告、对话桥接与计划模板参数化、Gameplay 资产落盘，以及 UE 5.7 兼容。仍为单工作站，不引入远程 Worker、多 GPU 或分布式调度。

> 阶段编号说明：区间内 12 个提交显式标注了 PHASE 08 / 09 / 10 / 12 / 13A–13D；提交信息中未出现 PHASE 11 标注，任务面板模板提交入口（`40738e7`）等提交未带阶段号。

---

## 实施记录

### 1. 生产闭环面板与运维增强（PHASE 08）

右侧栏主标签由 6 个扩展到 8 个（本阶段新增批量、资产库，并增强运维；第 9 个「监控」见第 3 节）；`static/index.html` 统一挂载，脚本以 IIFE 暴露 `window.BatchUI / AssetLibraryUI / OpsUI`。

| 面板 | 文件 | 能力 |
|---|---|---|
| 批量 | `static/batch-ui.js` | 选择工作流（显示各自 `max_batch` 上限并同步到数量输入框）、JSON 参数、受限批量提交；批次列表展示状态徽标与 `succeeded/total` 进度，详情含逐条 `task_id`、seed、错误码 |
| 资产库 | `static/asset-library-ui.js` | 按审核状态过滤 + 名称检索（`limit=50`），详情含类型/来源/生命周期/标签/版本列表；待审核资产可「通过 / 驳回」（驳回可填原因），`reviewer` 固定为 `web-console` |
| 运维增强 | `static/ops-ui.js` | 新增备份「删除」按钮（不可恢复提示）；日志查看支持切换 `aiuebridge.log` 及 `.1`–`.5` 轮转文件 |

后端 `api/v1/ops_routes.py`（`9bbf0c3` 建立，本阶段补 DELETE）：

| 端点 | 语义 |
|---|---|
| `GET /api/v1/backups` | 列出备份（返回 `backup_dir`、前缀/后缀） |
| `POST /api/v1/backups` | 创建备份，仅 loopback；`keep=config.backup_keep` |
| `POST /api/v1/backups/{name}/restore` | 恢复，仅 loopback；恢复前自动安全备份，返回 `restart_required=true` |
| `DELETE /api/v1/backups/{name}` | 删除备份，仅 loopback |
| `GET /api/v1/logs/tail` | 读取日志末尾，`lines` 上限 1000，按 64KB 块倒读 |

安全约束：备份名白名单 `^aiuebridge_backup_\d{8}_\d{6}\.zip$`、日志名白名单 `^aiuebridge\.log(\.\d+)?$`，并做父目录比对防路径穿越（越界返回 `400 INVALID_BACKUP_NAME / INVALID_LOG_FILE`）；写操作统一经 `require_loopback`（非本机 `403 ADMIN_REQUIRED`）。

### 2. 资产一键导入 UE（PHASE 09）

- `POST /api/v1/assets/{id}/ue-import` 由「503 占位」改为真实调用 `services.ue.execute_tool("import_texture", params)`（`mcp_server/api/v1/assets.py`）。
- 守卫链：资产必须 `APPROVED`（否则 `409 ASSET_NOT_APPROVED`）→ 适配器已初始化（否则 `503 NOT_CONFIGURED`）→ 当前版本有 `stored_path`（否则 `409 ASSET_VERSION_MISSING`）→ UE 必须回传 `object_path` 或 `asset_path`（否则 `409 UNKNOWN_EXECUTION_OUTCOME`）。
- 参数：`source_path`（当前版本落盘路径）、`content_path`（`body.target` 或默认 `/Game/Generated/Textures`）、`asset_name=logical_name`，`overwrite=true` 时透传。
- 成功后经 `AssetService.set_ue_object_path` 回写 `ue_object_path` 并返回资产详情。
- `V1Services` 新增 `ue` 字段（`api/v1/services.py`），让路由可直接复用已初始化的 `UnrealBridgeClient`，UE 不可达时按既有 `Unreal*` AppError 映射（如 `503 DEPENDENCY_UNAVAILABLE`）。
- 资产库面板为 `APPROVED` 资产显示「导入 UE / 重新导入 UE」按钮，可填目标路径或使用默认值。

### 3. 资源监控（PHASE 10）

- 新增 `observability/resources.py`：`collect_resources(data_root)` 汇总 CPU（`psutil.cpu_percent(interval=0.1)` + 逻辑核心数）、内存、数据目录所在盘的使用率，并附带 GPU 快照；`collect_gpu()` 调用 `nvidia-smi --query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu`（5 秒超时）。
- 只读采集，任何失败都不抛异常：`nvidia-smi` 缺失/返回非 0/输出不足 5 列时返回 `None`，端点给出 `gpu=null, gpu_available=false`；磁盘采集异常时 `total_gb/free_gb/used_percent` 置 `null`。
- `GET /api/v1/system/resources`（ops 域）返回 `cpu_percent / cpu_count / memory{total_mb,used_mb,used_percent} / disk{path,total_gb,free_gb,used_percent} / gpu / gpu_available`。
- 前端新增「监控」标签页（`static/monitor-ui.js`）：5 秒轮询、可手动刷新，GPU 缺失时显示降级提示。

### 4. 资产预览与聊天会话历史（PHASE 12C / 12D）

资产预览：

- `AssetService.preview_file(asset_id)` 只放行图片格式 `PNG / JPG / JPEG / WEBP / GIF / BMP`（映射对应 `image/*`），其余返回 `415 PREVIEW_NOT_SUPPORTED`；缺当前版本 `404 ASSET_VERSION_NOT_FOUND`，文件缺失 `404 ASSET_FILE_MISSING`；路径经 `ensure_within(library_root, ...)` 校验。
- `GET /api/v1/assets/{asset_id}/preview` 以 `FileResponse` 直接返回二进制，资产库详情内联渲染（仅 `TEXTURE` 类型，加载失败显示「预览不可用」）。

会话历史：

- 新增 `mcp_server/chat_history.py`：独立 SQLite（`{data_root}/chat_history.db`），表 `chat_messages(id, session_id, role, content, created_at)` + `(session_id, id)` 索引；写入加线程锁。
- `ChatHistoryStore.sessions(limit=20)` 返回每会话消息数、更新时间与首条消息前 60 字预览；`history(session_id, limit=200)` 按 id 升序返回消息。
- `web_app.py` 在 `/api/chat` 成功返回后记录 user/assistant 两条消息，写库异常只记 warning、不影响聊天主流程；新增 `GET /api/chat/sessions`（limit 上限 100）与 `GET /api/chat/history`（limit 上限 500）。
- 前端 `static/app.js` 增加历史会话下拉：focus 时拉取会话列表，切换即清空消息区并回放该会话。

### 5. 任务 UI：模板提交、表单化、步骤操作与报告

| 子项 | 提交 | 内容 |
|---|---|---|
| 模板提交入口 | `40738e7` | 任务面板新增计划模板下拉（`texture_to_ue_material_v1 / blueprint_setup_v1 / widget_setup_v1 / gameplay_setup_v1`）与 JSON 参数框；非法 JSON 或非对象时前端明确报错 |
| PHASE 13A 表单化 | `1845fb7` | `tasks-ui.js` 内置 `FORM_SCHEMAS`，按模板动态渲染标量字段、可增删的行编辑列表（组件/变量/控件节点/Tag/DataTable/InputAction/InputMapping）与「完成后保存」勾选框；JSON 仍保留在「高级参数」折叠面板，提交时与表单合并（`Object.assign`，表单同名字段优先） |
| PHASE 12B 步骤操作 | `df2d2be` | 任务详情对 `FAILED / UNKNOWN_OUTCOME` 步骤渲染「重试步骤 N」按钮，调用 `POST /api/v1/tasks/{task_id}/steps/{step_id}/retry`；同时展示最近 50 条任务事件流 |
| PHASE 13C 任务报告 | `36184d2` | 「生成报告」按钮调用 `GET /api/v1/tasks/{task_id}/report`，展示状态、成功/失败步骤数、总耗时、事件数、每步耗时，以及产物资产列表（`TEXTURE` 类型内联 `/preview` 预览，加载失败自动移除图片） |

参数合并规则：13A 提交时先解析高级 JSON，再把表单采集结果覆盖上去；行编辑中 `bindings` 文本按 `动作=按键`（`;` 或换行分隔）解析为对象数组。

### 6. 对话桥接与计划模板参数化（PHASE 12A / 13B）

- `static/app.js` 新增 `detectTaskIntent(text)`：命中「蓝图 + 创建/新建/搭建/添加」→ `blueprint_setup_v1`；命中「widget/界面/UI + 创建/新建/搭建」→ `widget_setup_v1`；名称取 `BP_xxx / WBP_xxx` 或「名为 xxx」，路径取匹配到的 `/Game...`。
- 助手气泡追加「创建编排任务」按钮，调用 `POST /api/v1/tasks` 透传 `request_text / plan_template / parameters / session_id`，成功后自动切到任务面板并刷新。
- PHASE 13B 扩展 `detectGameplayIntent(text, path)`：关键词覆盖 GameplayTag / 数据表 / DataTable / 输入动作 / InputAction / 输入映射 / InputMapping / 映射上下文 / 按键绑定，并要求出现创建类动词；按正则收集 `tags / datatables / input_actions / input_mappings`（含 `DT_ / IA_ / IMC_` 命名约定与 `A.B` 形式的 Tag），从 `动作=按键` 句式提取 `bindings` 挂到首个 mapping，输出 `gameplay_setup_v1` 并把路径填入 `tag_path`。
- `plans/builder.py` 的 `gameplay_setup_v1` 支持 `tags / datatables / input_actions / input_mappings` 四类参数：每类子项 ≤ `MAX_TEMPLATE_ITEMS=12`；任一缺失 `name` 返回 `400 VALIDATION_ERROR`；四类全空同样报错；InputMapping 的 `bindings` 必须引用同批次声明的 InputAction。蓝图/Widget/Gameplay 三个模板在 `allow_overwrite=true` 时风险升级为 `high` 并需人工审批，否则 `medium`。

### 7. Gameplay 资产落盘与 ue_tool 路径继承（PHASE 13D 及修复）

- 计划层（`384f884`）：`gameplay_setup_v1` 为每个 DataTable / InputAction / InputMapping / Mapping 绑定追加 `ue_save_asset` 步骤，避免产物只留在编辑器内存；`save=false`（或 `0`）可关闭。保存步骤的幂等键按资产序号区分。
- 执行器（`78eb086`）：通用 `ue_tool` 的 `asset_path` 继承增加 `path` 回退，修复 `create_widget` 等工具返回 `path` 导致后续 `add_widget_node` 缺 `asset_path`；`384f884` 又为 `save_asset` 的继承链补上 `mapping_context_path`，使 `add_input_mapping` 之后能定位待保存的 Mapping Context。
- 插件层（`AIGameplayTools.cpp`）：`create_gameplay_tag` 不再使用运行期 `AddNativeGameplayTag`（该接口仅允许启动期调用），改为编辑器内操作 `UGameplayTagsSettings::GameplayTagList`，经 `TryUpdateDefaultConfigFile` + `GConfig->Flush` 写入 `Config/DefaultGameplayTags.ini`，文件校验缺失时按 `+GameplayTagList=(Tag="...",DevComment="...")` 追加，最后 `EditorRefreshGameplayTagTree()` 刷新标签树；Tag 已存在时直接返回成功；非编辑器构建仍走 `AddNativeGameplayTag`。
- 提交记录的验证结论：UE 5.7 真机 Gameplay 任务 10/10 步骤成功，`.uasset` 与 Tag 均落盘（`384f884`）。

### 8. UE 5.7 兼容（`ec4f015`）

| 改动 | 文件 | 说明 |
|---|---|---|
| 请求处理器构造探测 | `Plugins/AIUEBridge/Source/AIUEBridge/Private/AIMCPBridge.cpp` | UE 5.5 起 `FHttpRequestHandler` 由 `TFunction` 改为 `TDelegate`（只能 `CreateLambda`）。新增 `MakeHttpHandler` 重载探测：优先 `CreateLambda`，否则用直接构造，同时兼容 5.3/5.4 与 5.7；5 条路由全部改用它 |
| 构建设置自适应 | `Source/AIUEBridgeTest.Target.cs`、`Source/AIUEBridgeTestEditor.Target.cs` | `BuildSettingsVersion.V4` / `EngineIncludeOrderVersion.Unreal5_3` 改为 `Latest`，满足 UE 5.4+ 共享引擎产物的一致性校验 |
| 插件元数据 | `Plugins/AIUEBridge/AIUEBridge.uplugin` | 移除写死的 `"EngineVersion": "5.3.0"`，避免非 5.3 引擎判定插件不兼容 |

提交记录的验证结论：UE 5.3 与 UE 5.7.4 均编译通过；5.7 编辑器内蓝图 / Widget / Gameplay 三模板任务全部成功。

### 9. 规模汇总（代码核实）

| 项 | 数值 | 依据 |
|---|---|---|
| 区间内提交 | 12 个（`9bbf0c3` … `384f884`） | `git log 320465f..HEAD` |
| 本区间新增 API 端点 | 9 个（v1 域 7 个 + 聊天 2 个） | 见上各节 |
| 当前 `/api` 路由总数 | 65（其中 `/api/v1` 44） | `web_app.create_app()` 路由枚举 |
| 右侧主标签页 | 9 个（项目 / AI 模型 / 命令行 / 任务 / 批量 / 工作流 / 资产库 / 运维 / 监控） | `static/index.html` |
| 计划模板 | 4 个 | `plans/builder.py: PLAN_TEMPLATES` |
| UE 插件注册工具 | 41 个（区间内未增减） | `AIToolRegistry.cpp`、`git grep -c` 对比 `320465f` 与 `HEAD` |

## 测试

| 测试文件 | 用例数 | 覆盖点 |
|---|---|---|
| `mcp_server/tests/test_ops.py` | 13 | 备份创建/列表/恢复/删除、loopback 守卫、备份名与日志名穿越、日志 tail 行数上限、资源端点结构与 GPU 降级 |
| `mcp_server/tests/test_assets.py` | 8 | 上传/审核/版本、来源追溯与任务报告、`ue-import` 成功（含 target/overwrite）与 UE 离线、预览成功与 404/415 |
| `mcp_server/tests/test_chat_history.py` | 2 | 会话往返落库、按会话隔离 |
| `mcp_server/tests/test_expansion.py` | 9 | 模板链确定性（含 Gameplay 保存步骤）、缺参报错、任务落库、面板静态资源 |
| `mcp_server/tests/test_tasks.py` | 7 | 任务生命周期与报告字段断言（`assets / duration_seconds / generated_at`）、步骤重试、恢复语义 |

全量 `pytest`：**117 passed**（本次核验运行 `mcp_server` 全量用例）。
