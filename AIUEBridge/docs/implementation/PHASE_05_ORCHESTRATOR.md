# PHASE 05 — 端到端生产编排

定义 versioned plan schema、Plan Validator、步骤依赖图、资源等级和审批策略。连接 ComfyUI → Asset Manager → UE；实现失败分支、有限重试、取消、人工审批、任务报告。Web/CLI/MCP 接入统一任务 API。

Agent 不执行长任务；不允许任意节点/命令注入；UE 失败不重新生成已成功纹理；资源冲突排队，不杀进程。

验收：README 首版闭环通过，并通过故障测试。
