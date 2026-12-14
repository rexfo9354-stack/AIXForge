# PHASE 04 — UE 安全生产工具

前置：审计线程模型。将 HTTP 接收与 Editor 执行分离，建立主线程/Editor Tick 命令队列；必要时提供 operation_id/status。实现项目身份和 Content 路径校验、纹理导入、受控材质模板、参数赋值、保存、截图和结构化结果。

禁止网络线程直接操作 UObject；默认不覆盖/删除；不以 HTTP 200 代表成功；保护现有工具注册和接口。

验收：真实 UE 项目导入测试纹理、创建材质、保存并回传对象路径/截图；UE 未启动时明确报错。

## 实施记录（2026-11-03）

### 构建

- 工程布局改为标准插件形态：`AIUEBridge.uplugin` 与 `Source/AIUEBridge` 位于 `Plugins/AIUEBridge/`，根目录 `Source/` 只保留测试模块与两个 Target.cs。
- 工程路径含中文（`D:\软件\...`）时 MSVC 必失败：UBT 写 UTF-8 的 `.rsp`，cl.exe 按 ACP 936 解析 → `c1xx: fatal error C1083`。统一改用 ASCII 目录联接 `D:\AIUEBridgeBuild` 作为编译入口，`Build.bat AIUEBridgeTestEditor Win64 Development -Project="D:\AIUEBridgeBuild\AIUEBridgeTest.uproject"` 通过（11 action / 41.7s）。

### 真机验证（UE 5.3.2 编辑器内）

| 项 | 结果 |
|---|---|
| `GET /api/health` | `status=ok`、端口 18765、`queue_accepting=true` |
| `GET /api/tools` | 41 个工具（35 legacy + 6 PHASE 04 工具），元数据 risk/approval 正常 |
| `POST /api/tool/execute`（`get_project_info`） | `success=true`，返回 `data`/`operation_id`/`duration_ms` |
| `POST /api/tool/execute`（`list_assets`） | `success=true`，`/Game` 下返回 9 个资产 |

### 修复的缺陷

1. **队列 operation_id 丢失**：`Enqueue` 中 `Pending.Enqueue(MoveTemp(Command))` 之后 `return Command.OperationId`，返回的是被搬空的空串，导致每次请求都误报 `429 RESOURCE_BUSY`（命令实际已入队且计数 +1，最终把队列顶满）。改为入队前先复制 operation_id 再返回。
2. **GameThread 自锁**：UE 的 HttpServer 模块在 GameThread 回调请求处理器（日志实测 `IsInGameThread=1`），此时 `WaitForCompletion` 会阻塞 GameThread，使 FTSTicker 无法消费队列 → 必然 120s 超时。新增 `FAIOperationQueue::PumpOnGameThread()`，在同步等待前就地按序执行待处理命令。

以上两点均只修内部实现，`/api/tool/execute` 的 `success/message/data` 顶层结构与既有工具语义未变。
