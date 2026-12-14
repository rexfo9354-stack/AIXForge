# PHASE 02 — 持久化任务系统

确认是否已有数据库；选择 SQLite 起步并提供 schema migration。实现 Task/Step/Event、集中状态机、创建/查询/事件/报告、单进程有界 Scheduler、超时、有限重试、取消、幂等键和重启恢复。Web/CLI/MCP 返回 task_id。

禁止在 HTTP handler 执行长任务；禁止把 RUNNING 全部重置为 PENDING；首版不强制 Redis。

验收：重启后任务和事件保留；确定已完成步骤不重复；未知副作用进入人工核对。
