# 总体系统架构

```mermaid
flowchart TD
 U[Web GUI / CLI / Cursor MCP] --> API[FastAPI]
 API --> AG[Agent / Ollama]
 AG --> PV[Plan Validator]
 API --> TS[Task Service]
 PV --> OR[Production Orchestrator]
 TS --> DB[(SQLite)]
 OR --> SCH[Local Scheduler]
 SCH --> CA[ComfyUI Adapter]
 SCH --> UA[AIUEBridge Client]
 CA --> C[ComfyUI Process]
 UA --> UE[UE Editor + Plugin]
 CA --> AM[Asset Manager]
 UE --> AM
 AM --> FS[(Local Asset Storage)]
 OR --> R[Task Report / Logs]
```

## 模块职责
- API：请求校验、兼容旧端点、短请求处理；长任务返回 task_id。
- Agent：理解需求、追问缺失参数、生成 plan；不直接控制 GPU/UE/文件系统。
- Plan Validator：schema、路径、工具白名单、资源等级、审批策略校验。
- Orchestrator：步骤依赖、执行状态、重试、取消、恢复、报告。
- Task Service/Scheduler：持久化队列，单机资源调度。
- ComfyUI Adapter：workflow 参数映射、提交、队列/历史跟踪、输出收集。
- AIUEBridge Client：UE 健康检查、工具调用、超时和 operation 状态。
- Asset Manager：staging、hash、元数据、版本和审核状态。

## 调用约束
Agent 不直接执行长流程。Orchestrator 通过 Adapter 调用 ComfyUI/UE。Adapter 不反向调用 Agent。UE 网络线程不得直接操作 UObject。ComfyUI 与 UE 通过资产存储交接。

## 推荐代码边界
`api/ agent/ planning/ orchestration/ tasks/ scheduler/ adapters/comfyui/ adapters/unreal/ assets/ workflows/ storage/ observability/ security/`
按现有仓库渐进落位，不为匹配目录示例而大规模搬迁。
