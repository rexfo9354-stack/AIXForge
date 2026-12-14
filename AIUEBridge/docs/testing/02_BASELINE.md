# 验收基线（2026-11-09）

数据来源：本机 `Saved/AIUEBridgeData/database/aiuebridge.db` 实测 + 进程内 API 压测（TestClient，30 次/路由）。
主机：单工作站，Windows，UE 5.7 编辑器未启动（外部依赖探测为"不可用"状态）。

## 1. 任务耗时（终态任务，n=21）

| 指标 | 数值 |
|---|---|
| 最短 | 1.3 s |
| 中位数（p50） | 3.8 s |
| 平均 | 65.2 s |
| p95 | 339.1 s |
| 最长 | 392.3 s |

按工作流拆分（`updated_at - created_at`，含排队与 UE 往返）：

| workflow_id | 任务数 | 平均耗时 |
|---|---|---|
| text2img_zimage | 6 | 40.3 s |
| texture_seamless_v1 | 2 | 370.7 s |
| （无工作流：蓝图/Widget/Gameplay 类） | 13 | 41.2 s |

单步骤平均耗时（Top 5，按耗时降序）：

| 工具 | 步骤数 | 平均耗时 |
|---|---|---|
| add_widget_node | 4 | 95.0 s |
| （ue_save_asset 等无 tool 字段步骤） | 53 | 18.3 s |
| create_blueprint | 4 | 0.46 s |
| add_component | 4 | 0.40 s |
| create_widget | 4 | 0.35 s |

> `add_widget_node` 明显偏慢，是后续优化首选目标。

## 2. API 延迟基线

| 路由 | 平均 | p50 | p95 | 最大 |
|---|---|---|---|---|
| GET /api/config | 0.86 ms | 0.78 ms | 1.22 ms | 1.73 ms |
| GET /api/v1/tasks | 4.15 ms | 3.90 ms | 5.64 ms | 6.93 ms |
| GET /api/v1/assets | 3.90 ms | 3.68 ms | 4.75 ms | 5.39 ms |
| GET /api/v1/workflows | 4.33 ms | 3.82 ms | 6.76 ms | 7.45 ms |
| POST /api/v1/tasks | 15.42 ms | 13.78 ms | 15.07 ms | 33.03 ms |
| GET /api/v1/health | 1811.8 ms | 1811.0 ms | 1834.6 ms | 1854.1 ms |

说明：

- 上述为进程内调用，不含真实网络往返；`POST /api/v1/tasks` 包含 `SQLite` 事务与计划落库。
- `/health` 偏慢是因为需要探测 UE / Ollama / ComfyUI 三个外部服务。已改为并行探测 + 1.5 s 探测超时；外部服务离线时仍受连接超时下限影响（约 1.8 s）。生产环境建议把 `/health` 从高频轮询列表中移除，或使用 `/api/v1/health/comfyui` 等单项探针。

## 3. 成功率

| 口径 | 数值 |
|---|---|
| 终态任务成功率 | 22 / 22（2026-11-09 重跑 T-CAEA6376C6 后全部终态任务成功，属循环口径，不作 SLA） |
| 历史含故障样本 | 21 成功 / 11 失败（故障注入与联调阶段，已于 2026-11-09 清理并留备份） |
| 资产审核 | 6 个资产：全部已通过（2026-11-09 收尾归档） |

> 100% 分母为清理后剩余样本；历史失败样本已在 2026-11-09 清理并留有备份，结论不应当作长期 SLA，只作为当前基线。

## 4. 资源峰值

历史验收记录中的观测值：VRAM 峰值 **15 686 / 16 376 MiB**、系统内存峰值 **8 996 MB**（ComfyUI 出图为瓶颈）。
2026-11-09 复测环境：UE 5.3 编辑器、ComfyUI 0.31.0、Ollama 均已启动；纹理生成任务可跑通，GPU 峰值未逐帧采样。

## 5. ComfyUI 运行环境（实测）

| 项 | 值 |
|---|---|
| 实际使用版本 | `0.31.0`，位于 `E:\comfyUI\ComfyUI` |
| Python 环境 | `E:\comfyUI\ComfyUI\python\python.exe`（3.11，torch 2.13.0+cu130） |
| 启动命令 | `python main.py --listen 127.0.0.1 --port 8188 --output-directory D:\AIUEBridge_Build\AIUEBridge\Saved\ComfyUI_output` |
| 输出目录 | `D:\AIUEBridge_Build\AIUEBridge\Saved\ComfyUI_output`（`E:\comfyUI\ComfyUI\output` 当前 ACL 拒绝写入；若 SaveImage 报 `PermissionError`，改用 `--output-directory D:\UE_Temp\aiue_comfy_out` 可复核出图） |
| 可用模型 | z-image 三件套：`z_image_turbo_bf16.safetensors`（UNETLoader）、`qwen_3_4b.safetensors`（CLIPLoader，type=lumina2）、`ae.sft`（VAELoader）；**无 SDXL checkpoint**，故 `texture_seamless_v1` / `normal_map_v1` / `text2img_base` 已全部改用 z-image 节点图 |
| z-image 实测（2026-11-09 18:2x，直连 `/prompt`） | `texture_seamless_v1` 62.7 s（首次加载模型）、`normal_map_v1` 24.1 s、`text2img_base` 8.1 s，三个工作流均 `status=success` 并产出 PNG |
| 受控节点 | 936 个 |

2026-11-23 起，`http://127.0.0.1:8188` 由 `D:\AIUEBridge_Build\ComfyUI-master`（0.42.0）提供。解释器仍是 `E:\comfyUI\ComfyUIgit\venv042\Scripts\python.exe`（Python 3.11.11，torch 2.13.0+cu130）。模型不复制，经该目录的 `extra_model_paths.yaml` 读取 `E:\comfyUI\ComfyUI\models`。输出目录是 `D:\AIUEBridge_Build\AIUEBridge\Saved\ComfyUI_output`。同日任务 `T-A32D8A22AF` 用 `texture_seamless_v1` 出了 512×512 贴图并导入 UE。`comfyui-workflow-templates` 安装版本是 0.11.37，0.42 建议 0.11.89；Python 没有切到 3.12。旧目录 `E:\comfyUI\ComfyUI`（0.31.0）不再占用 8188。

### 端到端复测结果（T-720FEA1F62，2026-11-09 16:41）

| 步骤 | 结果 | 耗时 |
|---|---|---|
| workflow（text2img_zimage，768×768，9 步） | SUCCEEDED | 约 3 s（模型已常驻） |
| asset_register | SUCCEEDED | < 1 s |
| ue_import_texture | SUCCEEDED | < 1 s |
| ue_create_material | SUCCEEDED | 1 s |
| ue_save_asset | SUCCEEDED | < 1 s |
| ue_capture_screenshot | SUCCEEDED | 1 s |
| 任务总耗时 | SUCCEEDED | 约 18 s |

产物：`/Game/Generated/Textures/AIUEBridge_00002_`、`/Game/Generated/Materials/M_AIUEBridge_00002_`，资产 `A-A330760DF0`（768×768，887 718 B）。

### 环境问题修复

本机系统代理（注册表级）会把 `127.0.0.1` 请求也转发到代理，导致 UE/ComfyUI/Ollama 探测返回 502。已将本地适配器与健康检查的 `httpx` 客户端统一设为 `trust_env=False`。

## 6. 未覆盖项
| 项 | 原因 | 建议 |
|---|---|---|
| 验收 10 项覆盖 | 已完整复测纹理链路（#2–#9），蓝图/Widget/Gameplay 与 #10 幂等未在本轮重跑 | 背景服务稳定后再跑一轮全量 |
| 并发压测 | 单 GPU 串行，设计上并发=1 | 补充 20 任务排队场景的队列等待时延 |
| 恢复正确率 | 只有 1 个 `NEEDS_RECONCILIATION` 样本（已重跑成功） | 故障注入 5 次后统计人工核对结论 |
