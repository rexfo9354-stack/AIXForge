# PHASE 01 — ComfyUI Adapter

前置：PHASE 00 审核通过，确认本机 ComfyUI 版本和 workflow 格式。

实现 health/version probe、配置、workflow registry、JSON Schema 校验、参数映射、提交、prompt_id、queue/history/WebSocket 跟踪、中断、输出 staging、图像校验和 SHA-256。真实 API 行为以当前安装版本实测。

禁止 Agent 任意注入 workflow JSON；不直接把 ComfyUI output 当资产库；不改 UE 插件。

验收：指定 workflow 可提交、跟踪、收集并校验输出；故障可明确报告。
