# Stable Audio 3 Small-Music 在 ComfyUI 上的配置（RTX 4070 Ti SUPER 16G）

> 适用机器：`D:\软件\AIUEBridge_SingleWorkstation\AIUEBridge`
> 更新时间：2026-11-26
> ComfyUI 0.42.0（源码目录 `ComfyUI-master`，Python 用 `E:\comfyUI\ComfyUI\python\python.exe`）
> 本机实测：GPU 16GB、系统内存 64GB（用户口述 32GB，实际识别 65325 MB）

## 0. 两个地址

| 地址 | 是什么 | 启动方式 |
| --- | --- | --- |
| `http://127.0.0.1:8188/` | ComfyUI 本体（画布、队列、`/prompt` API） | `E:\comfyUI\ComfyUI\python\python.exe main.py --port 8188 --disable-auto-launch`，工作目录 `ComfyUI-master` |
| `http://127.0.0.1:8080/` | AIUEBridge 控制台（FastAPI） | `C:\Users\Admin\AppData\Local\Programs\Python\Python312\python.exe web_app.py --host 127.0.0.1 --port 8080`，工作目录 `D:\AIUEBridge_Build\AIUEBridge\mcp_server` |

8188 是单 worker；提交前查 `GET http://127.0.0.1:8188/queue`，避免和 H3 视频任务阻塞。

## 1. 模型文件（明确版本）

仓库：`Comfy-Org/stable-audio-3`，**只下 Small-Music，不要下 Small-SFX**（SFX 主要生成音效）。

| 文件 | 放置目录 | 大小 | SHA256 |
| --- | --- | --- | --- |
| `stable_audio_3_small_music.safetensors` | `E:\comfyUI\ComfyUI\models\checkpoints\` | 2270384940 B (2165.2 MB) | `da85866b11b01d0694d990785f6abbd79c8064df1b0e6f8aea52935e0ef84b64` |
| `t5gemma_b_b_ul2.safetensors` | `E:\comfyUI\ComfyUI\models\text_encoders\` | 1187264003 B (1132.3 MB) | `1e1eba25be8872edb0d3c6335c6658fd6388e7b14b60da6e454e404cfcd8150e` |

两个文件都已下载并校验通过。ComfyUI 已识别：

- `CheckpointLoaderSimple.ckpt_name` → `stable_audio_3_small_music.safetensors`
- `CLIPLoader.clip_name` → `t5gemma_b_b_ul2.safetensors`（`type=stable_audio`）

下载源优先 **ModelScope**（本机实测约 8.6 MB/s）；`hf-mirror.com` 实测约 0.1 MB/s，不建议。两个源 SHA256 一致，可用 `.part` + `curl -C -` 混续：

```powershell
$base = "https://www.modelscope.cn/models/Comfy-Org/stable-audio-3/resolve/master"
curl.exe -L -C - --retry 5 -o "E:\comfyUI\ComfyUI\models\checkpoints\stable_audio_3_small_music.safetensors.part" "$base/checkpoints/stable_audio_3_small_music.safetensors"
curl.exe -L -C - --retry 5 -o "E:\comfyUI\ComfyUI\models\text_encoders\t5gemma_b_b_ul2.safetensors.part" "$base/text_encoders/t5gemma_b_b_ul2.safetensors"
```

## 2. 工作流

ComfyUI 原生节点，无需第三方自定义节点。ComfyUI 0.42.0 已支持 `StableAudio3` / `T5_GEMMA`。从官方 `audio_stable_audio_3_medium_base.json` 简化（去掉 Qwen reprompt 子图），核心节点：

```text
CheckpointLoaderSimple(stable_audio_3_small_music.safetensors)
├─ MODEL ───────────────────────────────┐
├─ VAE ─────────────────────────────────┤
CLIPLoader(t5gemma_b_b_ul2.safetensors, type=stable_audio)
└─ CLIP → CLIPTextEncode(positive) / CLIPTextEncode(negative)
EmptyLatentAudio(seconds=30, batch_size=1)
→ KSampler(steps=50, cfg=7, sampler_name=lcm, scheduler=simple, denoise=1)
→ VAEDecodeAudio → SaveAudio(filename_prefix=audio/StableAudio3)
```

- Small-Music 最长 **120 秒**，8120 侧 schema 限制 `duration ≤ 120`。
- 官方采样参数：50 步、CFG 7、`lcm`、`simple`、denoise 1。
- 产物为 **FLAC，44.1 kHz 立体声**（和 ACE 的 48 kHz 不同，属模型原生采样率）。
- 官方模板包只有 medium 版，没有 small_music 模板，所以用上面的 API 工作流。

测试工作流：`D:\UE_Temp\opencode\sa3\sa3_small_music_30s_api.json`（8188 直连 30 秒）。

## 3. 接入 8080

新增独立模式：

| mode | label | workflow_id | asset_type |
| --- | --- | --- | --- |
| `stable_audio3` | Stable Audio 3 音乐 | `stable_audio3` | `AUDIO` |

涉及文件：

- `AIUEBridge/mcp_server/api/v1/generate.py` — `GENERATION_MODES` / `GenerateRequest.mode`
- `AIUEBridge/mcp_server/workflows/comfyui/stable_audio3.json`、`stable_audio3.schema.json`
- `AIUEBridge/mcp_server/static/index.html` — 生成页签 + 创作框模式/模型项
- `AIUEBridge/mcp_server/static/generation-ui.js` — hint / placeholder / `GEN_TO_COMPOSE` / `CHAT_MODE_LABELS`
- `AIUEBridge/mcp_server/static/composer-ui.js` — `sa3 ↔ stable_audio3 ↔ stableAudio3` 映射

工作流注册（PowerShell 5.1 无 `Invoke-RestMethod -Form`，用 `curl.exe -F`）：

```powershell
$base = "D:\软件\AIUEBridge_SingleWorkstation\AIUEBridge\AIUEBridge\mcp_server\workflows\comfyui"
curl.exe -s -X POST "http://127.0.0.1:8080/api/v1/workflows" `
  -F "workflow_file=@$base\stable_audio3.json;type=application/json" `
  -F "schema_file=@$base\stable_audio3.schema.json;type=application/json" `
  -F "workflow_id=stable_audio3" -F "name=Stable Audio 3 Small-Music" -F "resource_class=GPU_HEAVY"
```

`GET /api/v1/generate/modes` 应返回 `stable_audio3` 且 `available=true`。该模式仅接受 `prompt / duration / seed / steps / cfg`；ACE 的 `lyrics`、`language` 会被 schema 拒绝。

## 4. 实测结果（2026-11-26）

| 项目 | 结果 |
| --- | --- |
| 模型 SHA256 | 两个文件都与官方一致 |
| 8188 直连 30s | `prompt_id=8261f131…`，success；输出 `SA3_small_music_test_00001.flac`，44.1 kHz / 2ch / 30.093 s / 3.67 MB；生成耗时约 5.4 s |
| 8080 API | `T-FB7F26944B` SUCCEEDED，资产 `A-B245698ED5`（AUDIO，FLAC，v1 校验通过） |
| 8080 UI | 生成页签「Stable Audio 3」、创作框「Stable Audio 3 音乐」/ 模型「Stable Audio 3」均正常；UI 生成 `T-798C46B98E` SUCCEEDED → `A-81D16614E4` |
| 音频预览 | `GET /api/v1/assets/{id}/preview` → 200 `audio/flac` |
| 回归测试 | `pytest mcp_server/tests` 209 passed；`node --check` 两个 JS 均通过 |

生成后显存占用约 3 GB（ComfyUI 异步权重卸载后），峰值需留足 16 GB 卡余量。
