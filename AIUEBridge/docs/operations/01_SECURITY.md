# 安全设计

## 风险
本地网页诱发请求、端口误暴露、任意 Shell、路径穿越、恶意图像、LLM 越权参数、资产误覆盖、日志泄密。

## 默认配置
`ENABLE_SHELL=false`；API/UE/ComfyUI/Ollama 默认仅 localhost；LAN 暴露需认证、防火墙和访问控制；CORS 仅允许 GUI origin；限制请求体、尺寸、批量数和执行时长；secret 不入库、不打日志。

## Shell
优先取消 Agent 通用 Shell。若必须保留，只能管理员入口、命令白名单、参数逐项校验、固定 cwd、禁止 shell=True/字符串拼接、审计记录并对高风险命令确认。

## 路径
规范化绝对路径，最终路径必须在允许根目录内；防 UNC、`..`、设备路径和符号链接逃逸；用户文件名不直接作为存储名。

## 审批
低风险查询；中风险创建新资产；高风险覆盖、删除、批量修改、执行脚本。高风险须展示目标和影响并等待明确批准。

## 实测结论（PHASE 07）

- CORS：非白名单 Origin 的预检请求被拒（`Disallowed CORS origin`）；白名单仅含 GUI 自身 origin（`http://{WEB_HOST}:{WEB_PORT}` 与 `http://127.0.0.1:8080`），fail-closed。
- 绑定：`WEB_HOST` 默认 `127.0.0.1`，LAN 默认不可达；改为 `0.0.0.0` 时 CORS 白名单不覆盖 LAN 来源（跨域天然被拒），但 LAN 直连仍可达 —— 开 LAN 必须自行加防火墙与反向代理认证，平台无内置认证。
- Shell：`ENABLE_SHELL=false` 时 `POST /api/shell/run` 返回 403（PHASE 06 真机验证）；开启时仍受命令白名单约束。
- 路径：资产/项目读写经 `ensure_within` 限制在允许根目录内，越权请求被拒（PHASE 06 真机验证）。
