# GAPS_RISKS — 差距、风险与验收阻塞项

- 审计日期：2026-11-03
- 对照基线：`docs/requirements/*`、`docs/design/*`、`docs/architecture/*`、`.cursor/rules/*`
- 标记：**CONFIRMED** / **NOT_FOUND** / **UNKNOWN**

## 1. 总览

| 指标 | 实测 |
|---|---|
| 现有 UE 工具 | 35 |
| 现有 HTTP 端点（UE） | 3 |
| 现有 Web 路由 | 21 + 静态挂载 |
| 现有 MCP 工具 | 35（与 UE 同步） |
| 任务/步骤/事件表 | 0（NOT_FOUND） |
| Workflow Registry | 0（NOT_FOUND） |
| 资产/版本表 | 0（NOT_FOUND） |
| ComfyUI 代码 | 0（NOT_FOUND） |
| 测试文件 | 0（NOT_FOUND） |
| 数据库迁移 | 0（NOT_FOUND） |

## 2. 功能需求差距

| 需求 | 目标 | 现状 | 状态 |
|---|---|---|---|
| FR-001 | 保留 Web/CLI/MCP，统一业务服务 | 三种入口各自直连 `UEBridgeClient`，无统一服务层 | 部分 |
| FR-002 | 会话与生产任务分离 | 只有内存会话，无任务实体 | NOT_FOUND |
| FR-003 | 现有 API/工具/CLI 基线不破坏 | 已建立基线（35 工具、21 路由）；文档数字错误 | 已建立 |
| FR-010 | Agent 输出版本化结构化 plan | Agent 直接 function calling，无 plan schema | NOT_FOUND |
| FR-011 | workflow ID/version/schema/资源等级 | 无 Registry | NOT_FOUND |
| FR-012 | 仅允许登记 workflow，提交前校验 | 无 ComfyUI 调用 | NOT_FOUND |
| FR-013 | 保存 prompt_id 并跟踪 | 无 | NOT_FOUND |
| FR-014 | 输出存在/格式/尺寸/hash 校验 | 无 | NOT_FOUND |
| FR-020 | task_id 持久化输入/plan/steps/事件 | 无 DB，会话内存 | NOT_FOUND |
| FR-021 | 查询任务详情/事件/报告/产物 | 无 | NOT_FOUND |
| FR-022 | 有限重试与取消 | 无 | NOT_FOUND |
| FR-023 | 重启恢复，未知副作用人工核对 | 无持久化，重启即丢 | NOT_FOUND |
| FR-030 | 资产登记/版本/SHA-256/审核 | 无 | NOT_FOUND |
| FR-031 | 默认新版本不覆盖 | 无资产层；UE 工具已有“资产已存在”检查但无版本概念 | 部分 |
| FR-032 | 审核状态流转 | 无 | NOT_FOUND |
| FR-040 | 探测 UE/插件版本/项目身份/工具清单 | 仅 health + tools；无项目身份/版本 | 部分 |
| FR-041 | 导入 staging 资产到 Content | 无纹理导入工具 | NOT_FOUND |
| FR-042 | 受控材质模板 + 纹理参数 | 无材质工具 | NOT_FOUND |
| FR-043 | 保存、截图、回传对象路径 | 无保存/截图工具 | NOT_FOUND |
| FR-044 | UObject 操作投递正确线程 | HTTP 回调直接执行，无队列 | NOT_FOUND |

## 3. 非功能需求差距

| 需求 | 现状 | 状态 |
|---|---|---|
| 长任务与 HTTP 生命周期解耦 | `/api/chat` 同步阻塞；无 task_id | NOT_FOUND |
| Task/Step/Event 持久化 | 无 DB | NOT_FOUND |
| 外部调用连接/读取/总超时 | `httpx.Timeout` 仅总超时；Ollama pull 例外无 read 超时 | 部分 |
| 失败分类明确 | 只有 `success/message` | NOT_FOUND |
| GPU_HEAVY 并发 1、有界队列 | 无 Scheduler | NOT_FOUND |
| API handler 不执行长操作 | `/api/chat` 内部同步执行全部工具 | 违反 |
| 路径规范化限制根目录 | UE 仅 `/Game` 归一化；Python 项目根可配置但为空 | 部分 |
| `ENABLE_SHELL=false` 默认 | 已修复：默认 false 且需配置 `SHELL_ALLOW_COMMANDS` 白名单（2026-11-04） | 已建立 |
| CORS 精确配置 | 硬编码两个 origin，methods/headers `*` | 部分 |
| 日志含 request/task/step id | 无结构化日志 | NOT_FOUND |
| 数据库迁移版本化 | 无 DB | NOT_FOUND |
| 健康状态分组 | `/api/status` 仅 UE+Ollama；无 ComfyUI/DB/存储 | 部分 |

## 4. 风险登记册

### P0（阻塞首版闭环，必须优先处理）

| ID | 风险 | 证据 | 影响 | 缓解 | 阶段 |
|---|---|---|---|---|---|
| R-01 | UE 网络线程直接操作 UObject/Editor API | `AIMCPBridge.cpp:125`；无主线程调度 | 崩溃、资产损坏、不可复现故障 | 命令队列 + GameThread 执行 + operation_id | 04 前置 |
| R-02 | Shell 默认开启且任意命令拼接 | `config.py:84`、`shell_runner.py:22-32`、`.env:24` | 本机任意命令执行；LAN 暴露即远程命令执行 | 已关闭（2026-11-04）：默认 `ENABLE_SHELL=false`（不再按 localhost 自动开启）；新增 `SHELL_ALLOW_COMMANDS` 白名单（按可执行名归一化匹配，空=全拒）；参数校验禁止 `& | ; < > \`` 与换行等拼接/重定向字符；`.env` 已置 false；测试 `tests/test_shell_security.py`（14 用例）。计划任务的高风险步骤审批由编排层承担 | 00.5 |
| R-03 | 长任务在 async handler 内同步执行 | `web_app.py:490-507`、`agent.py:45-70` | 事件循环阻塞，Web 并发失效 | 提交任务返回 task_id，Worker/Scheduler 执行 | 02/05 |
| R-04 | 无持久化，重启丢失会话与执行状态 | `SessionStore` 内存；无 DB | 无法恢复、无法审计 | SQLite Task/Step/Event + 迁移 | 02 |
| R-05 | 无幂等与未知结果处理 | 无 idempotency_key/UNKNOWN_OUTCOME | 超时重试造成重复创建/覆盖 | 幂等键 + 状态机 + 人工核对 | 02 |
| R-06 | 缺根 `.uproject`，源码双副本且副本过期 | 全仓无 `.uproject`；`Plugins/...uplugin.disabled` | 无法按 README 启动；可能改错副本 | 已关闭：补 `AIUEBridgeTest.uproject` 与两个 Target.cs；按方案 A 将 `.uplugin` 与源码移入 `Plugins/AIUEBridge/`；旧过期副本已删除 | 00.5 |

### P1（首版功能缺失）

| ID | 风险/差距 | 证据 | 影响 | 阶段 |
|---|---|---|---|---|
| R-07 | 无 ComfyUI Adapter | 无代码；8188 未监听 | 无法生成纹理 | 01 |
| R-08 | 无 Workflow Registry/schema | 无代码 | 无法约束参数/节点注入 | 01 |
| R-09 | 无资产登记/版本/SHA-256 | 无代码 | 无法追溯、无法去重、可能覆盖 | 03 |
| R-10 | 无 UE 纹理导入/材质/保存/截图 | 35 工具中无相关工具 | 首版闭环断在 UE 侧 | 04 |
| R-11 | 无 Plan Validator/Orchestrator | 无代码 | 无法编排、失败分支/审批缺失 | 05 |
| R-12 | 无 `/api/v1/tasks` 等接口 | 无代码 | Web/CLI/MCP 无法异步化 | 02/05 |
| R-13 | UE 路径未限制项目/Content 根 | `AIUEBridgeHelpers.cpp:89-105` 只补 `/Game` | 可操作任意包路径 | 04 |
| R-14 | `restore_blueprint_graph` 直接覆盖包文件 | `AIBlueprintTools.cpp`（restore 实现） | 资产丢失 | 04/07（审批） |

### P2（一致性、可观测、工程质量）

| ID | 风险/差距 | 证据 | 影响 | 阶段 |
|---|---|---|---|---|
| R-15 | 文档工具数 28/21 vs 实际 35 | `README.md:7`、`mcp_server/README.md:16` | 误导集成方 | 00 后文档修正 |
| R-16 | 端口 8765 vs 18765 | `README.md`、INI、`.env` | 连接失败 | 00 后统一 |
| R-17 | CORS 硬编码 | `web_app.py:304-313` | 换端口/局域网失效 | 00.5 |
| R-18 | 无 request_id/结构化日志 | 全局无 | 排障困难 | 02/07 |
| R-19 | 无测试 | NOT_FOUND | 回归无保障 | 每阶段补 |
| R-20 | 无 git 基线 | `git status` 失败 | 无回滚锚点 | 00.5 |
| R-21 | README 引用不存在的文档 | `README.md:497-499` | 链接失效 | 00 后文档修正 |
| R-22 | 无错误码/operation_id/risk_level 元数据 | `TOOL_BASELINE.md:4` | 无法分类失败/审批 | 04 |
| R-23 | 配置无 schema 校验 | `config.py:54-90` | 非法配置启动失败 | 02 |
| R-24 | 无 ComfyUI 安装 | 8188 未监听 | PHASE 01 无法真实联调 | 01 前确认 |

## 5. 验收阻塞项（相对 `docs/testing/01_ACCEPTANCE.md`）

| 验收项 | 是否满足 | 原因 |
|---|---|---|
| Agent 生成计划并校验 | 否 | 无 plan schema/validator |
| 创建 task_id 并快速返回 | 否 | 无任务系统 |
| ComfyUI 提交并记录 prompt_id | 否 | 无 Adapter |
| 任务状态/事件可查询 | 否 | 无 DB/API |
| 输出可解码、尺寸、hash | 否 | 无校验 |
| 资产登记/版本 | 否 | 无资产层 |
| UE 导入成功返回对象路径 | 否 | 无导入工具 |
| 材质引用纹理并保存 | 否 | 无材质工具 |
| 截图与报告 | 否 | 无截图/报告 |
| 重复请求不覆盖 | 部分 | UE 侧有“已存在”检查，无版本/幂等 |
| 故障测试 | 否 | 无测试框架 |

## 6. 待人工决策

| ID | 问题 | 建议 |
|---|---|---|
| D-01 | 端口基线取 8765 还是 18765 | 以实际 INI/`.env` 的 **18765** 为基线，修正文档；如需改回 8765 需批准 |
| D-02 | 是否从 `.uproject.bak` 恢复根 `.uproject` | 建议恢复（属于构建修复，需批准） |
| D-03 | `Plugins/AIUEBridge` 旧副本如何处理 | 建议先标记只读/归档，确认唯一源码目录后再删除（需批准） |
| D-04 | 旧 `/api/tool/execute` 是否改异步 | 建议保持同步兼容，新增 operation 查询 |
| D-05 | ComfyUI 安装与版本 | PHASE 01 前提供路径；未安装则先 mock 测试 |
| D-06 | Shell 保留范围 | 建议默认关闭；如需保留，改为命令白名单 + 管理员开关 |

## 7. 2026-11-09 复核结论

本轮按「功能需求 → 非功能需求 → 风险项」逐条复核，结论如下。原章节保留不动，作为审计历史。

### 7.1 风险项状态

| ID | 结论 | 依据 |
|---|---|---|
| R-01 | 已关闭 | HTTP 线程与 Editor 主线程解耦，operation_id + 命令队列 + GameThread Pump |
| R-02 | 已关闭 | ENABLE_SHELL=false 默认、命令白名单、拼接字符拦截 |
| R-03 | 已关闭 | v1 任务提交异步返回；对话侧生产请求经 run_production_template 转任务（2026-11-09） |
| R-04 | 已关闭 | SQLite tasks/task_steps/task_events 持久化，迁移版本化 |
| R-05 | 已关闭 | 幂等键 + UNKNOWN_OUTCOME / NEEDS_RECONCILIATION |
| R-06 | 已关闭 | 错误码体系统一，前端按 error_code 展示 |
| R-07 | 已关闭 | ComfyUI Adapter + Workflow Registry，已登记 3 个工作流 |
| R-08 | 已关闭 | 输出格式/尺寸/SHA-256 校验 |
| R-09 | 已关闭 | 资产逻辑名 + 版本表，同名默认新版本 |
| R-10 | 已关闭 | import_texture / create_material_from_texture / save_asset / capture_editor_screenshot |
| R-11 | 已关闭 | 计划模板 4 个 + 计划校验器 + 版本号 |
| R-12 | 已关闭 | 批次计划展开 + 批量任务面板 |
| R-13 | 已关闭 | UE ValidateContentPackagePath 限制 /Game 写入；Python ensure_within 限制本地路径 |
| R-14 | 部分关闭 | 高风险计划需审批、资产删除需 confirm=true；资产恢复仍直接覆盖 |
| R-15 | 已关闭 | README 已改为 41 个 Tool、端口 18765、引擎 5.3+/5.7 |
| R-16 | 已关闭 | tests/ 128 个用例全部通过，含兼容性用例 |
| R-17 | 已关闭 | CORS 来源/方法/头可配置且收窄（2026-11-09） |
| R-18 | 已关闭 | 日志格式含 req/task/step 字段，调度器与 Web 中间件自动注入 |
| R-19 | 已关闭 | 128 passed；新增对话任务化、认证、CORS、审核、磁盘满用例 |
| R-20 | 已关闭 | Git 基线存在，PHASE 07 打 v1.0.0；本轮补 v1.1.0 |
| R-21 | 已关闭 | README 失效文档链接已修正，文档索引补入 PHASE 08–13 |
| R-22 | 已关闭 | 事件/报告中保留 operation_id、error_code、risk_level |
| R-23 | 部分关闭 | 配置仍以环境变量解析为主，无集中 schema 校验 |
| R-24 | 已关闭 | ComfyUI 已联调：21 个成功任务、6 个资产 |

### 7.2 需求达成

| 维度 | 结论 |
|---|---|
| 功能需求 20 条 | 20 条全部达成（FR-002/FR-010 由对话任务化与追问闭环；FR-032 已补 SUPERSEDED） |
| 非功能需求 20 条 | 18 条达成，2 条部分：LAN 认证有令牌开关但无账号体系；配置无集中 schema 校验 |
| 验收 10 项 | 10 项满足（#1 计划由模板/Agent 产出并经校验；#10 采用版本 + 覆盖确认） |
| 故障验收 7 项 | 7 项均有用例，含磁盘不足 507 |

### 7.3 仍需人工处理

1. ~~T-CAEA6376C6：create_datatable 超时导致 NEEDS_RECONCILIATION~~（2026-11-09 已在 UE 5.3 中核对：`DT_BridgeV2` 不存在，确认原步骤未生效；重跑该步骤后任务全 10 步成功，`/Game/Generated/Data/DT_BridgeV2` 与 `IA_BridgeV2`/`IMC_*` 均已创建）。
2. ~~4 个 PENDING_REVIEW 纹理资产需人工审核~~（2026-11-09 已按用户决定归档为 APPROVED）。
3. 资产恢复路径的覆盖保护（R-14 剩余部分）。
4. 配置集中校验（R-23）。
