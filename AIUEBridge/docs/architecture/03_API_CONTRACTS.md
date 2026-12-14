# API 契约建议

本文件是目标设计，必须先与现有路由对照。旧 `/api/*` 保持兼容；新任务接口建议 `/api/v1/tasks`。

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/api/v1/tasks` | 创建任务 |
| GET | `/api/v1/tasks/{id}` | 查询任务 |
| GET | `/api/v1/tasks/{id}/events` | 查询事件 |
| GET | `/api/v1/tasks/{id}/report` | 报告 |
| POST | `/api/v1/tasks/{id}/cancel` | 请求取消 |
| POST | `/api/v1/tasks/{id}/retry` | 受控重试 |
| GET | `/api/v1/workflows` | 工作流列表 |
| GET | `/api/v1/assets` | 资产检索 |
| GET | `/api/v1/assets/{id}` | 资产详情 |

创建任务请求示意：
```json
{
  "request_text": "生成石质地面纹理并导入 UE 创建材质",
  "workflow_id": "texture_ground_v1",
  "parameters": {"width": 1024, "height": 1024},
  "ue_target": {"content_path": "/Game/Generated/Materials"},
  "approval": {"allow_create": true, "allow_overwrite": false}
}
```
响应：`task_id`、`status`、`request_id`、`status_url`。

统一错误字段：`error_code`、`message`、`request_id`、可选 `details`。错误码包括 VALIDATION_ERROR、WORKFLOW_NOT_FOUND、DEPENDENCY_UNAVAILABLE、RESOURCE_BUSY、UE_EDITOR_UNAVAILABLE、OUTPUT_VALIDATION_FAILED、ASSET_CONFLICT、PATH_NOT_ALLOWED、OPERATION_REQUIRES_APPROVAL、UNKNOWN_EXECUTION_OUTCOME。

MCP 长任务工具应快速返回 task_id；不要把整条生产链做成同步工具调用。
