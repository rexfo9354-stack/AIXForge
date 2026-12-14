# ComfyUI 集成

## Adapter 职责
健康探测、workflow 加载和版本管理、schema 校验、参数映射、提交、队列/历史/WebSocket 跟踪、中断、输出收集、文件验证和 hash。

## 常见接口
`POST /prompt`、`GET /queue`、`GET /history/{prompt_id}`、`POST /interrupt`、`GET /ws`。必须以本机 ComfyUI 版本实测请求体、响应、WebSocket 事件、鉴权和自定义节点差异。

## Workflow Registry
每个 workflow 记录 ID/version、JSON checksum、输入 JSON Schema、参数到节点映射、输出节点、资源等级、最大分辨率/批次、模型/自定义节点依赖、启用状态和测试状态。

## 输出验证
检查文件存在、非零、可解码、格式/尺寸/通道合规、路径在 staging 内、SHA-256 成功。纹理专项质量（无缝、法线、roughness）作为可选插件规则，不能混同通用图像验证。

## 故障
提交超时但不知是否入队时先核对 queue/history；无法确认则标记未知。依赖缺失明确报错。输出缺失不登记资产。默认不自动重启 ComfyUI。
