# AIUEBridge + ComfyUI 单工作站设计与开发文档

版本 2.0。目标：在一台 Windows 工作站上构建可追踪、可恢复的 AI 游戏内容生产平台。硬件基线：RTX 4070 Ti SUPER 16GB、32GB RAM（建议评估 64GB）。明确不包含 RTX 1050 笔记本、远程 Worker、分布式推理或多 GPU。

## 文档索引
- design/01_PRODUCT_SCOPE.md：产品定位、范围、原则
- design/02_SYSTEM_ARCHITECTURE.md：总体架构
- design/03_DEPLOYMENT_RESOURCE.md：部署与资源调度
- requirements/01_FUNCTIONAL.md：功能需求
- requirements/02_NONFUNCTIONAL.md：非功能需求
- architecture/01_TASK_MODEL.md：任务状态机、恢复、幂等
- architecture/02_ASSET_MODEL.md：数据与资产版本
- architecture/03_API_CONTRACTS.md：API 契约
- architecture/04_COMFYUI.md：ComfyUI 集成
- architecture/05_UNREAL.md：UE/AIUEBridge 集成
- architecture/06_AGENT_ORCHESTRATION.md：Agent 与编排
- operations/01_SECURITY.md：安全设计
- operations/02_OPERATIONS.md：日志、备份、恢复
- testing/01_ACCEPTANCE.md：测试与验收
- implementation/PHASE_00_AUDIT.md 至 PHASE_07_HARDENING.md：Cursor 开发阶段
- implementation/PHASE_08_13_PLATFORM.md：PHASE 08–13 平台化增强（生产闭环、资产导入、监控、任务 UI、对话桥接、UE 5.7）
- cursor/rules/*.mdc：Cursor 项目规则

## 重要说明
本版依据当前会话中已知架构信息制定。用户提供的另一 ChatGPT 会话链接内容目前不可读取，因此该会话独有的要求尚未合并。文档中的现状均须在 PHASE 00 审计核实，不能把设计目标当成已实现事实。

## 执行顺序
1. 将本目录内容复制到项目根目录 `docs/`，将 `cursor/rules/` 复制到 `.cursor/rules/`。
2. 只执行 PHASE 00，生成审计报告。
3. 人工审核审计结果，更新设计基线。
4. 每次只执行一个阶段；测试、验收后再进入下一阶段。

## 首版闭环
自然语言 → Agent 结构化计划 → 持久化任务 → ComfyUI 生成 → 文件校验与资产归档 → UE 导入 → 创建材质 → 保存 → 截图 → 任务报告。
