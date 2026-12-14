# AIXForge

AI + Unreal Engine 本地工作站工程集合：AIUEBridge 编辑器插件、MCP Server、ComfyUI 生成栈与
AIUEBridge Studio 前端，用于在本机完成「资产生成 → 入库 → UE 场景落地」的完整链路。

## 目录结构

| 路径 | 说明 |
| --- | --- |
| `AIUEBridge/` | UE 编辑器插件本体 + 41 个 HTTP Tool，默认端口 `18765`；Web GUI 端口 `8080` |
| `AIUEBridge/mcp_server/` | MCP Server 与 Web 应用（资产库、任务、Provider 适配） |
| `ComfyUI-master/` | ComfyUI 源码（工作流与本机适配补丁），模型权重不入库 |
| `AIUEBridge_Studio/` | Studio 前端文档与 three.js 相关说明 |
| `kongwei_stills/` | 验收用的静帧截图 |
| `AIUEBridge/docs/` | 架构、风险台账与验收记录 |
| `GITHUB_TOO_LARGE.txt` | 超限大文件清单 |

## 未纳入版本管理的内容

以下内容体积远超 GitHub 限制（单文件 100 MB / 仓库建议 1 GB），只保留在本机：

- `AIUEBridge/Saved/`：资产库 `.glb`、`aiuebridge.db`、日志、ComfyUI 模型缓存（约 7.4 GB）
- `AIUEBridge_Studio/three.js-r186/` 与 `three.js-r186.zip`（约 900 MB，可按需从 three.js 上游获取）
- `ComfyUI-master/models/` 下的 `.safetensors` / `.ckpt` 等权重（清单见 `GITHUB_TOO_LARGE.txt`）
- `blender-5.2.5/`、`_backup/`、`_shots/`、`_edge_tmp*/` 等本机安装包与临时目录

完整忽略规则见根目录 `.gitignore`。

## 快速开始

1. 安装 UE 5.3+（已在 5.7 实测），把 `AIUEBridge/` 插件放入工程的 `Plugins/` 目录。
2. 启动编辑器，插件默认监听 `18765`；Web GUI 访问 `http://127.0.0.1:8080`。
3. 如需 AI 生成能力，先在本机部署 ComfyUI 并放置模型权重，再启动 `AIUEBridge/mcp_server/`。
4. 详细步骤见 `AIUEBridge/README.md` 与 `AIUEBridge/mcp_server/README.md`。
