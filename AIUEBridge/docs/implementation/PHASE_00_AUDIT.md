# PHASE 00 — 现状审计（只读）

目标：确认真实代码结构和运行行为。严格禁止改业务代码、升级依赖、重写 Agent/MCP/UE 插件、删除/迁移文件或自动进入下一阶段。

审计：
1. 仓库目录树、入口和启动脚本。
2. FastAPI 路由、请求/响应、调用链。
3. Agent、SessionStore、Ollama function calling、工具循环和异常处理。
4. 实际 Tool 数量及 schema（用户描述为 28，须核实）。
5. MCP、Web GUI、CLI 对 API 的依赖。
6. ENABLE_SHELL 与 shell_runner 安全边界。
7. UE 插件 HTTP 线程模型、UObject 调度、并发、超时。
8. UE 版本、端点、端口、AutoStart、工具注册。
9. asset_factory recipes 和 Blueprint context 导出。
10. ComfyUI 版本、API、自定义节点、workflow 和模型。
11. Ollama 模型、端口、配置和调用方式。
12. 数据持久化、日志、测试、依赖和配置项。
13. 单机 GPU/RAM 资源竞争；不设计远程 Worker。

输出：`docs/audit/REPOSITORY_MAP.md`、`API_BASELINE.md`、`TOOL_BASELINE.md`、`UE_THREAD_SAFETY.md`、`DEPENDENCY_CONFIG.md`、`GAPS_RISKS.md`、`MIGRATION_PLAN.md`。

每项标注 CONFIRMED/NOT_FOUND/UNKNOWN，附文件路径、符号、行号或实测记录。结束后等待人工审核。
