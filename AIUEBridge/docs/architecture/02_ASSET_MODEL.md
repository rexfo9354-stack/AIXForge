# 数据与资产版本模型

## 核心表
- Task：id、session_id、request_text、plan_json、status、时间、错误。
- TaskStep：id、task_id、step_type、依赖、input/output、状态、尝试、幂等键、资源等级、超时。
- TaskEvent：task_id、step_id、event_type、level、message、details、created_at。
- Workflow：id、name、version、workflow_file、schema、resource_class、checksum、enabled。
- Asset：id、logical_name、asset_type、current_version_id、UE object path、review_status。
- AssetVersion：id、asset_id、version、task_id、source/stored file、sha256、size、format、dimensions、metadata。

## 存储布局
`tasks/{task_id}/inputs|outputs|logs/`；`assets/staging/{task_id}/`；`assets/library/{asset_id}/v{version}/`；`workflows/comfyui/`；`database/`；`backups/`。

## 流转
`GENERATED_TEMP → VALIDATED → REGISTERED → IMPORTED_TO_UE → APPROVED`。失败资产保留供诊断，不自动清理。

## 版本规则
默认新版本；SHA-256 做完整性/重复检测；同名不同 hash 是不同版本。记录模型、workflow/version、关键参数、seed、prompt_id、task_id 和 UE 目标路径。SQLite 起步，迁移脚本不可删除数据库。

## 支持格式

- 贴图：`PNG / JPEG / EXR`
- 3D：`GLB`
- 视频：`MP4 / WEBM / MOV / MKV`
- 音频：`MP3 / WAV / FLAC / OGG / M4A / AAC`

3D、视频与音频没有可解析的宽高，`width/height` 记为 0；预览统一走 `GET /api/v1/assets/{id}/preview` 返回原始文件。Studio 资产中心按 `asset_type` 过滤，并从格式推导 `preview_url`（图片）、`model_url`（GLB）、`video_url`（视频）和 `audio_url`（音频）。
