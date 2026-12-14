# UE_THREAD_SAFETY — UE 插件线程模型与线程安全审计

- 审计日期：2026-11-03
- 范围：`Source/AIUEBridge/Private/AIMCPBridge.cpp`、`AIToolRegistry.cpp` 及各 Tool 实现
- 标记：**CONFIRMED** / **NOT_FOUND** / **UNKNOWN**

## 1. 结论

| 结论 | 状态 | 证据 |
|---|---|---|
| HTTP handler 解析请求后**直接**调用 `FAIToolRegistry::ExecuteTool` | CONFIRMED | `AIMCPBridge.cpp:125` |
| 调用链中**没有**任何主线程/Editor Tick 命令队列 | CONFIRMED | `AIMCPBridge.cpp:29-51,90-132` |
| 源码中**没有** `IsInGameThread`、`AsyncTask`、`ENQUEUE_RENDER_COMMAND`、`FTSTicker`、`Async(` | NOT_FOUND | 全目录检索无命中 |
| 源码中**没有**互斥锁/串行化，多个 HTTP 请求可并发进入 Tool | CONFIRMED | `AIToolRegistry` 为只读单例；无锁、无队列 |
| UE 5.3 `HTTPServer` 回调实际所在线程 | UNKNOWN | 未启动编辑器，未做运行时线程 ID 采样 |
| 网络线程直接操作 UObject / Editor API | CONFIRMED（代码事实）；线程属性 UNKNOWN | Tool 内部直接使用 `UEditorAssetLibrary`、`IAssetTools`、`UMGEditor` 等 |

**判定**：即使 `HTTPServer` 回调恰好落在 GameThread（需实测确认），当前也缺少显式保证、超时、取消和并发隔离；若回调在 HTTP 线程，则直接违反 `02-unreal-thread-safety.mdc` 与 PHASE 04。此问题应作为 P0 处理。

## 2. 证据链

### 2.1 路由绑定

`AIMCPBridge.cpp:29-51` 将三个路由绑定为 lambda：

```
FHttpRequestHandler([this](const FHttpServerRequest& Request, const FHttpResultCallback& OnComplete)
{
    return HandleExecuteTool(Request, OnComplete);
})
```

### 2.2 执行入口

`HandleExecuteTool`（`AIMCPBridge.cpp:90-132`）：

1. 在 HTTP 回调内同步反序列化 JSON；
2. 组装 `Params`；
3. 直接 `FAIToolRegistry::Get().ExecuteTool(ToolName, Params)`；
4. 在同一回调内构造响应并 `OnComplete`。

没有投递、没有排队、没有 `operation_id`。

### 2.3 Tool 内部 Editor API 使用

| 模块 | 代表文件:行 | 使用的 Editor/UObject API |
|---|---|---|
| Asset | `AIAssetTools.cpp:48-60` | `FAssetRegistryModule`、`IAssetRegistry::GetAssetsByPath` |
| Blueprint | `AIBlueprintTools.cpp:87`、`:1216` | `UnrealEd`、`AssetTools`、`KismetEditorUtilities`、`UBlueprint` |
| Schema | `AIBlueprintSchemaTools.cpp:318,447,527` | `AssetRegistry`、`UBlueprint`、package/asset 导出 |
| Widget | `AIWidgetTools.cpp:22` | `UWidgetBlueprint`、`UMGEditor`、WidgetTree |
| Gameplay | `AIGameplayTools.cpp:260,299,323` | `UInputAction`、`UInputMappingContext`、`UGameplayTagsManager`、`UDataTable` |

模块依赖：`UnrealEd`、`AssetTools`、`UMGEditor`、`BlueprintGraph`、`KismetCompiler`、`GameplayTags`（`AIUEBridge.Build.cs:21-42`）。

### 2.4 并发与状态

| 项 | 现状 | 风险 |
|---|---|---|
| `FAIToolRegistry::Get()` | 函数内 static 单例，注册后只读 | 读并发基本安全 |
| `bIsRunning` | 普通 `bool`，无原子/锁（`AIMCPBridge.h:22-23`） | 启停竞态，低 |
| 请求并发 | HTTPServer 可并行回调；无工具级串行化 | 两个 `create_blueprint`/`compile` 可同时改同一资产 → 数据竞争/崩溃 |
| 超时 | UE 侧无超时；仅 Python `UE_BRIDGE_TIMEOUT` | 客户端断开后 Editor 仍继续执行 |
| 取消 | 无接口 | 长操作无法安全取消 |
| 结果未知 | 无 `UNKNOWN_OUTCOME` 概念 | 无法满足 PHASE 02/05 恢复要求 |

## 3. 风险场景

1. **UObject 跨线程访问**：HTTP 线程读取/写入 `UBlueprint`、`UPackage`、`UWidgetTree`，可能触发断言、崩溃或静默损坏。
2. **同资产并发写**：AI Agent 一轮内并行发起多个 Tool（`agent.py:163-177` 顺序执行，但外部 HTTP/多客户端可并行）。
3. **响应超时误判**：Python 超时后重试，UE 仍在执行，造成重复创建/重复编译（幂等缺失）。
4. **编辑器关闭竞态**：`ShutdownModule` 停止监听时仍有请求在 Tool 内执行。
5. **HTTP 200 ≠ 成功**：当前失败返回 400，但一旦未来改为异步，必须用业务字段判定，不能依赖 HTTP 码。

## 4. 目标设计（PHASE 04 前置）

### 4.1 命令队列

```
HTTP 线程
  → 解析/校验 JSON（只做纯数据操作）
  → 生成 operation_id
  → 将 FCommand{OperationId, ToolName, ParamsJson, Promise/Future} 入队
  → 立即返回 202 或等待 Future（按兼容模式）
Game/Editor Thread
  → FTSTicker / Editor Tick 每帧取命令
  → ExecuteTool（仅主线程）
  → 写结果到线程安全槽（FCriticalSection 保护的 TMap）
HTTP 线程
  → 轮询结果 → OnComplete
```

### 4.2 约束

- 只跨线程传递 `FString`/`TSharedPtr<FJsonObject>` 等可复制数据；不跨线程持有裸 `UObject*`。
- 队列必须有界；满时返回 `RESOURCE_BUSY`，不无限堆积。
- 每个操作有 `operation_id`、`started_at`、`timeout_ms`、`status`。
- 新增 `GET /api/operation/{id}`（新端点，不改旧端点）。
- 旧 `POST /api/tool/execute` 保持同步语义：内部“投递 + 有界等待 + 超时返回”，响应字段 `success/message/data` 不变，追加 `operation_id/duration_ms/error_code`。
- 写操作按工具名或资产路径串行化（至少同一 `asset_path` 串行）。
- 关闭编辑器时拒绝新命令，等待/中止在途命令并记录。

### 4.3 验收测试

| 测试 | 期望 |
|---|---|
| 记录回调线程 ID 与 `IsInGameThread()` | 明确当前线程归属（审计 UNKNOWN 转 CONFIRMED） |
| 并发 10 个 `create_blueprint` 不同名 | 全部成功，无崩溃 |
| 并发 2 个 `compile_blueprint` 同一资产 | 串行化或明确 `RESOURCE_BUSY` |
| Tool 执行 90s，客户端 30s 超时 | UE 记录 `operation_id` 最终状态，不重复副作用 |
| 关闭编辑器时有在途请求 | 返回明确错误，不崩溃 |

## 5. 兼容性

- 不删除/重命名现有 3 个 HTTP 端点。
- 不改变 35 个工具的参数与响应顶层字段。
- 旧同步调用方可继续使用；异步/状态查询为新增能力。
- 不改变 `MCPPort` 配置键。

## 6. 待人工确认

1. UE 5.3 本机 `HTTPServer` 回调线程实测结果（需启动编辑器 + 临时日志）。
2. 是否接受“同步兼容 + 新增 operation 查询”的双模式，而非直接把旧接口改为 202。
3. 同一资产串行化的粒度（全局队列 vs 按 asset_path 分桶）。
