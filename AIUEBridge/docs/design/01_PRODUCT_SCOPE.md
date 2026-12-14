# 产品定位与范围

## 定位
面向 Unreal Engine 游戏开发的本地 AI 内容生产工作台。LLM 理解需求并提出结构化计划；确定性服务负责验证、调度、执行和记录。

## P0 首版
- 保留 Web GUI、CLI、Cursor/MCP、现有 Agent 和工具兼容性。
- ComfyUI workflow 注册、提交、状态跟踪、结果收集。
- Task/Step 持久化、状态机、取消、有限重试、恢复。
- 生成文件校验、SHA-256、资产登记与版本管理。
- UE 纹理导入、受控材质创建、保存、截图。
- GPU 互斥/排队、日志、任务报告和组件健康检查。

## P1 稳定后
更多 recipe、批量生产、资产检索/审核、蓝图/Widget/Gameplay 工作流任务化、资源监控。

## 非目标
不实现 RTX1050 节点、远程 Worker、分布式调度、多 GPU、Kubernetes、首版微服务拆分；不允许 Agent 任意 Shell；不默认覆盖或删除资产。

## 原则
1. 单工作站部署；2. 模块化单体；3. Agent 只规划；4. Adapter 隔离外部系统；
5. 现有 API/MCP/CLI/UE 工具向后兼容；6. 长任务持久化；7. 默认安全；
8. 先打通垂直闭环，再扩展功能。

## 技术基线
FastAPI/Python 3.12、Ollama、ComfyUI HTTP/WebSocket、UE Editor C++ 插件、SQLite 起步、本地文件存储。PostgreSQL/Redis 仅在实测需要时评估。
