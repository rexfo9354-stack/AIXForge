# Agent 与生产编排

## 边界
Agent 理解目标、追问、选择已注册 workflow、生成结构化 plan。Orchestrator 校验 plan、建 Task/Steps、调度 Adapter、管理依赖/重试/取消/恢复并生成报告。

Agent 不直接拼 Shell、不直接管理 GPU、不直接操作 UObject、不绕过审批、不将工具调用成功等同于整单成功。

## Plan schema
包含 plan_version、goal、workflow_id/version、steps、dependencies、resource_class、inputs、expected_outputs、approval_requirements、estimated_risk。通过 Pydantic/JSON Schema 校验。

## Agent 防护
保留现有 Ollama function calling 循环（审计后），增加轮数/token/时间预算、工具白名单、schema 校验、重复调用保护和失败分类。MAX_TOOL_ROUNDS 等现值以代码审计为准。

## 垂直切片
用户提出“生成石质地面纹理并导入 UE 创建材质”：选择 workflow → 校验参数/路径 → 建 Task → ComfyUI → 验证输出 → 资产登记 → UE 导入 → 创建材质 → 保存截图 → 报告。某步失败不重复之前成功步骤。
