# PHASE 07 — 稳定性与发布

测量代表性 workflow 的 GPU/RAM 峰值；测试 ComfyUI/UE/Ollama/API 故障；测试恢复、幂等、未知结果；完善日志轮转、报告、备份恢复；关闭或严格限制 Shell；检查 localhost/LAN/CORS/认证/防火墙；完善安装、启动、升级、回滚和排障手册。

发布门槛：无 P0/P1；关键测试通过；备份恢复成功；无已知数据丢失/重复副作用；文档和迁移脚本齐备；人工批准。

## 完成记录（2026-11-04）

| 项 | 状态 | 证据 |
| --- | --- | --- |
| GPU/RAM 峰值测量 | ✅ | text2img_zimage 1024²/9 步：显存峰值 15686/16376 MiB、利用率 100%、RAM 峰值 8996 MB；余量 ~690 MiB，1024² 接近安全上限 |
| 故障注入 | ✅ | 自动化：ComfyUI/UE/Ollama 不可达显式降级（test_health + test_hardening）；真机：ComfyUI 停机重试/恢复（PHASE 06 验收） |
| 恢复/幂等/未知结果 | ✅ | recover 区分 UNKNOWN_OUTCOME/NEEDS_RECONCILIATION；幂等创建；未知结果禁盲目重试（test_tasks / test_orchestrator 覆盖） |
| 日志轮转 | ✅ | `logging_setup.py`：RotatingFileHandler 10MB×5，控制台+文件双输出，幂等初始化；配置键 LOG_DIR/LOG_LEVEL/LOG_MAX_BYTES/LOG_BACKUP_COUNT |
| 备份恢复 | ✅ | `storage/backup.py`：zip（DB 在线一致性 + assets + workflows + manifest），恢复前自动安全备份，keep=7 清理；CLI `python -m storage.backup create/list/restore`；真机 create/list 通过，restore 自动化往返验证 |
| Shell 限制 | ✅ | PHASE 06 已完成：默认关闭 + 白名单，403 实测 |
| 安全面 | ✅ | CORS 非白名单 Origin 预检被拒（fail-closed 实测）；默认 127.0.0.1 绑定；路径 ensure_within；无内置认证，LAN 需自带防火墙/反代 |
| 运维手册 | ✅ | `docs/operations/02_OPERATIONS.md` 增补实操：安装/启动/升级/回滚/排障/资源基线；`01_SECURITY.md` 增补实测结论 |

## 发布门槛核对

- [x] 无 P0/P1：PHASE 06 修复 3 个真 bug 后无已知阻塞项
- [x] 关键测试通过：98/98（89 旧 + 9 新加固）
- [x] 备份恢复成功：真机 create/list + 自动化 restore 往返
- [x] 无已知数据丢失/重复副作用：状态机 + 幂等键 + UNKNOWN_OUTCOME 兜底
- [x] 文档和迁移脚本齐备：migrations v1/v2 幂等，operations 手册落地
- [x] 人工批准：已于 2026-11-04 批准发布
