# 运维、日志、备份与恢复

## 日志
结构化字段：timestamp、level、component、request_id、task_id、step_id、operation_id、event、duration_ms、error_code。不得记录密钥和完整环境变量。

## 报告
包含目标、plan 摘要、workflow/version、每步状态/耗时/重试、ComfyUI prompt_id、输出路径/hash、Asset ID/version、UE 项目/对象路径、截图、警告和失败原因。

## 健康
分别探测 API、Ollama、ComfyUI、UE 插件、数据库、存储。探测有短超时；UE 未启动不应影响纯图像任务。

## 备份
备份 SQLite、workflow/schema、资产元数据、正式资产、任务报告和必要日志。UE 项目另用版本控制/备份；平台备份不能替代 UE 项目备份。

## 恢复演练
验证 DB 可恢复、资产 hash 一致、workflow 依赖可追溯、重启后任务状态合理、未完成步骤不重复副作用。日志轮转不能删除资产或数据库。

---

# 实操手册（PHASE 07 落地）

## 安装

1. 环境：Windows + Python 3.12 + UE 5.3 + ComfyUI（嵌入式 python）+ Ollama。
2. `mcp_server/` 下 `pip install -r requirements.txt`，复制 `.env.example` 为 `.env` 按需修改。
3. UE 侧编译 AIUEBridge 插件并启用；ComfyUI 按 `workflows/comfyui/*.schema.json` 的 `x-comfyui.dependencies` 准备模型。
4. 首次启动自动建库（`{DATA_ROOT}/database/aiuebridge.db`）并执行迁移（`storage/migrations/*.sql`）。

## 启动

```powershell
# 1) ComfyUI（输出目录指向数据区）
E:\comfyUI\python_embeded\python.exe E:\comfyUI\ComfyUI\main.py --output-directory <DATA_ROOT>\comfyui_output
# 2) MCP Web Server（默认 127.0.0.1:8080）
cd mcp_server; python web_app.py
# 3) UE 编辑器（加载插件，插件 HTTP 默认 127.0.0.1:8765）
```

启动自检：服务启动时自动 `tasks.recover()` —— 上次退出时 RUNNING 的任务/步骤转 `NEEDS_RECONCILIATION`/`UNKNOWN_OUTCOME`，禁止静默重置重跑。

## 日志

- 文件：`{DATA_ROOT}/logs/aiuebridge.log`，按大小轮转（默认 10MB × 5 份）。
- 配置键（`.env`）：`LOG_DIR`、`LOG_LEVEL`（默认 INFO）、`LOG_MAX_BYTES`、`LOG_BACKUP_COUNT`。
- 初始化幂等（`logging_setup.setup_logging`），控制台与文件双输出。

## 备份与恢复

```powershell
cd mcp_server
python -m storage.backup create            # 创建备份
python -m storage.backup list              # 列出备份
python -m storage.backup restore <zip路径>  # 恢复（先停止服务）
```

- 产物：`{BACKUP_DIR}/aiuebridge_backup_YYYYMMDD_HHMMSS.zip`，含 `database/`、`assets/`、`workflows/` 与 `manifest.json`（schema 版本、文件数、创建时间）。
- DB 用 SQLite 在线 backup API 复制，WAL 下一致。
- 恢复前自动对当前状态做安全备份；恢复后校验 DB 可打开才落盘。
- 保留策略：`BACKUP_KEEP`（默认 7 份），超出自动删最旧。
- 不备份 `comfyui_output/`（临时输出区，登记资产已入库 `assets/library`）。

## 升级

1. 备份：`python -m storage.backup create`。
2. 停服务 → 更新代码 → 启动（迁移自动按版本号增量执行，幂等）。
3. 迁移只前进不回滚；问题版本用「备份 + 新修正迁移」处理。

## 回滚

1. 停服务。
2. `python -m storage.backup restore <升级前的zip>`。
3. 换回旧代码版本，启动并确认 `/api/v1/health` 正常。

## 排障

| 现象 | 排查 |
| --- | --- |
| 任务卡 QUEUED | 查 `aiuebridge.log` 调度器段；确认 `SCHEDULER_ENABLED=true`；健康检查各组件 |
| NEEDS_RECONCILIATION | 副作用是否发生无法确认（如超时/断连）。人工核对 ComfyUI 历史/UE 资产后，`POST /tasks/{id}/retry` 或取消 |
| ComfyUI 故障 | `/api/v1/health/comfyui` 返回 503 COMFYUI_UNREACHABLE；查 ComfyUI 进程与模型依赖 |
| 显存 OOM | 参考资源基线（下节）；降低 width/height 或 steps |
| DB 损坏 | `python -m storage.backup restore` 回最近备份 |

## 资源基线（PHASE 07 实测，RTX 4070 Ti SUPER 16GB）

| 工作流 | 参数 | 时长 | GPU 显存峰值 | GPU 利用率峰值 | ComfyUI RAM 峰值 |
| --- | --- | --- | --- | --- | --- |
| text2img_zimage | 1024×1024, 9 步, cfg=1.0 | 25s | 15686/16376 MiB（96%） | 100% | 8996 MB |

- 模型常驻基线：显存 12503 MiB、RAM 4017 MB；单次 1024² 任务增量约 +3.2 GiB 显存 / +5.0 GB RAM。
- 余量约 690 MiB：1024×1024 已是该卡安全上限附近，更大分辨率有 OOM 风险。
