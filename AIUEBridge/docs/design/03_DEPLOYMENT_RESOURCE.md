# 单工作站部署与资源调度

## 运行组件
Windows 主工作站运行 UE Editor、AIUEBridge 插件、ComfyUI、Ollama、FastAPI/MCP/Web GUI、任务数据库和资产目录。无远程 Worker。

## GPU 规则
RTX 4070 Ti SUPER 16GB 由 UE 与 ComfyUI 共享。首版 GPU_HEAVY 任务全局并发 1；UE 高质量渲染与重型 ComfyUI 推理默认互斥。资源忙时排队，不自动杀进程。文件 hash、格式校验等 CPU/IO 工作可有限并行。

资源类别：`GPU_HEAVY`、`GPU_NORMAL`、`UE_EDITOR`、`CPU_IO`。由 Scheduler 统一执行互斥/并发策略。

## 内存
32GB 可启动原型，但多组件同时运行可能紧张。先采集真实工作流峰值，再决定是否升级 64GB，不把升级设为开发前置条件。

## 目录建议
```text
AIUEBridgeData/
  database/
  workflows/comfyui/
  tasks/{task_id}/{inputs,outputs,logs}/
  assets/{staging,library,approved,rejected}/
  cache/ logs/ backups/
```
UE `Content/` 仍是 UE 项目资产权威位置；平台保存来源、hash、版本和 UE 对象路径映射。

## 启动与健康
启动前检查配置/数据库；分别探测 Ollama、ComfyUI、UE 插件；最后启动 API 和 Scheduler。支持只探测和单组件重启。health 分别报告 available/unavailable/degraded/not_configured，不能因 UE 未启动就让纯图像生成不可用。
