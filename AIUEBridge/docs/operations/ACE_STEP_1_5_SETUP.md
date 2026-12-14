# ACE-Step 1.5 在 ComfyUI 上的配置（RTX 4070 Ti SUPER 16G）

> 适用机器：本机 `D:\软件\AIUEBridge_SingleWorkstation\AIUEBridge`
> 更新时间：2026-11-26
> ComfyUI 0.42.0（源码目录 `ComfyUI-master`，Python 用 `E:\comfyUI\ComfyUI\python\python.exe`）

## 0. 先分清两个地址

| 地址 | 是什么 | 启动方式 |
| --- | --- | --- |
| `http://127.0.0.1:8188/` | **ComfyUI 本体**（节点画布、模板、队列、`/prompt` API） | `E:\comfyUI\ComfyUI\python\python.exe main.py --port 8188 --disable-auto-launch`，工作目录 `ComfyUI-master` |
| `http://127.0.0.1:8080/` | **AIUEBridge 控制台**（FastAPI，不是 ComfyUI） | `C:\Users\Admin\AppData\Local\Programs\Python\Python312\python.exe web_app.py --host 127.0.0.1 --port 8080`，工作目录 `D:\AIUEBridge_Build\AIUEBridge\mcp_server` |

- 8080 通过 `/api/v1/comfyui/*` 反向代理 8188；它不是第二个 ComfyUI。
- 跑 ACE-Step 请直接开 **8188**。8080 目前没有“音乐生成”模式，只有图片/视频/3D。
- 两个服务已经在跑（8188 PID 21524，8080 PID 47120）。不要重复启动。

## 1. 本机现状（已核查）

- ComfyUI 0.42.0 已**原生**包含 ACE-Step 1.5 节点，不需要装自定义节点：
  - `CheckpointLoaderSimple` / `UNETLoader`
  - `DualCLIPLoader`（`type=ace`）
  - `TextEncodeAceStepAudio1.5`
  - `EmptyAceStep1.5LatentAudio`
  - `VAEDecodeAudio` / `SaveAudio` / `SaveAudioAdvanced`
- 官方 blueprint 已在：`ComfyUI-master\blueprints\Text to Audio (ACE-Step 1.5).json`（分离版，默认 4B LM）。
- **模型还没有下载**：`E:\comfyUI\ComfyUI\models` 下没有 `ace*` / `qwen_*_ace15`。
- 模板包版本是 `0.11.37`，低于要求的 `0.11.89`，所以模板库搜索可能看不到 ACE-Step 1.5；已把官方 JSON 放到用户工作流目录，见第 3 节。
- 显存/内存：GPU 17.17GB（16G 卡），系统内存实际 64GB。当前若还在跑 MiniMax H3 视频任务，会占住显存和单 worker 队列，ACE 任务会排队；先等它跑完或取消。

## 2. 模型怎么选、放哪里

模型目录以 `ComfyUI-master\extra_model_paths.yaml` 为准：

```text
base_path: E:/comfyUI/ComfyUI
checkpoints:      models/checkpoints/
diffusion_models: models/unet/ + models/diffusion_models/
text_encoders:    models/text_encoders/ + models/clip/
vae:              models/vae/
```

所以**不要**放到 `D:\...\ComfyUI-master\models`（那里只是兜底目录，当前基本是空的），要放到 **`E:\comfyUI\ComfyUI\models`**。

### 方案 A（推荐）：AIO 一体化

只下一个文件，约 9.3~10GB，内部已经包含 0.6B 文本编码器 + 1.7B 规划 LM + 2B Turbo DiT + VAE。

```text
E:\comfyUI\ComfyUI\models\checkpoints\ace_step_1.5_turbo_aio.safetensors
```

下载（ModelScope，本机实测约 5~6MB/s）：

```powershell
$base = "https://modelscope.cn/models/Comfy-Org/ace_step_1.5_ComfyUI_files/resolve/master"
curl.exe -L --retry 5 -C - `
  -o "E:\comfyUI\ComfyUI\models\checkpoints\ace_step_1.5_turbo_aio.safetensors" `
  "$base/checkpoints/ace_step_1.5_turbo_aio.safetensors"
```

HF 镜像备用：

```text
https://hf-mirror.com/Comfy-Org/ace_step_1.5_ComfyUI_files/resolve/main/checkpoints/ace_step_1.5_turbo_aio.safetensors
```

也可以直接用仓库里的脚本（支持断点续传）：

```powershell
powershell -ExecutionPolicy Bypass -File "D:\软件\AIUEBridge_SingleWorkstation\AIUEBridge\AIUEBridge\mcp_server\scripts\download_ace_step15.ps1" -Mode aio
```

### 方案 B：分离版（想换 LM / 想用 fp8 时）

| 文件 | 放到 | 约大小 |
| --- | --- | --- |
| `acestep_v1.5_turbo.safetensors` | `E:\comfyUI\ComfyUI\models\diffusion_models\` | 4.5~4.8GB |
| `qwen_0.6b_ace15.safetensors` | `E:\comfyUI\ComfyUI\models\text_encoders\` | 1.1~1.2GB |
| `qwen_1.7b_ace15.safetensors` | `E:\comfyUI\ComfyUI\models\text_encoders\` | 3.5~3.7GB |
| `ace_1.5_vae.safetensors` | `E:\comfyUI\ComfyUI\models\vae\` | 0.32GB |

```powershell
$base = "https://modelscope.cn/models/Comfy-Org/ace_step_1.5_ComfyUI_files/resolve/master"
curl.exe -L --retry 5 -C - -o "E:\comfyUI\ComfyUI\models\diffusion_models\acestep_v1.5_turbo.safetensors" "$base/split_files/diffusion_models/acestep_v1.5_turbo.safetensors"
curl.exe -L --retry 5 -C - -o "E:\comfyUI\ComfyUI\models\text_encoders\qwen_0.6b_ace15.safetensors" "$base/split_files/text_encoders/qwen_0.6b_ace15.safetensors"
curl.exe -L --retry 5 -C - -o "E:\comfyUI\ComfyUI\models\text_encoders\qwen_1.7b_ace15.safetensors" "$base/split_files/text_encoders/qwen_1.7b_ace15.safetensors"
curl.exe -L --retry 5 -C - -o "E:\comfyUI\ComfyUI\models\vae\ace_1.5_vae.safetensors" "$base/split_files/vae/ace_1.5_vae.safetensors"
```

或用脚本一次下完：

```powershell
powershell -ExecutionPolicy Bypass -File "D:\软件\AIUEBridge_SingleWorkstation\AIUEBridge\AIUEBridge\mcp_server\scripts\download_ace_step15.ps1" -Mode split
```

**16G 显存不要用 4B LM**（`qwen_4b_ace15`，约 7.8~8.4GB）。4B 适合 24G 以上；16G 用 1.7B，或直接 AIO。

### 不要做的事

- 不要下 `acestep_v1.5_xl_*`（9.3~10GB 的 DiT）当主流程；16G 属于边缘。
- 不要找“INT8 版 ACE-Step 1.5”。ComfyUI 官方仓库这套权重是 bf16，没有 INT8 开关；需要省显存时用 `UNETLoader` 的 `weight_dtype=fp8_e4m3fn`（分离版）或启动参数 `--fp8_e4m3fn-unet`。
- 不要用 `CLIPLoader` 单加载，ACE 1.5 必须用 `DualCLIPLoader` 且 `type=ace`。

## 3. 载入工作流

已经把官方模板和一份 30 秒测试版放到：

```text
ComfyUI-master\user\default\workflows\ACE-Step-1.5\
├─ ACE-Step 1.5 AIO 30s test.json   ← 第一次跑用这个（30 秒、纯 BGM、无歌词）
├─ ACE-Step 1.5 AIO (turbo).json    ← 官方 AIO 模板（120 秒、带示例歌词）
└─ ACE-Step 1.5 Split (1.7B LM).json
```

打开 `http://127.0.0.1:8188/`：

1. 左侧/顶部 **Workflow（工作流）→ Open（打开）**，进入 `ACE-Step-1.5` 文件夹，选对应模板。
2. 或者直接把 JSON 拖进画布。
3. 如果模型下拉框里看不到新文件：刷新页面；还不行就重启 8188（ComfyUI 启动时扫描模型目录）。
4. 模板库搜索不到 ACE 是正常的（模板包旧）。想修可以升级模板包后重启：
   ```powershell
   E:\comfyUI\ComfyUI\python\python.exe -m pip install -U comfyui-workflow-templates==0.11.89
   ```

## 4. 参数怎么填（重要：原方案里有几处是 ACE 独立版的说法）

| 参数 | 本机 ComfyUI 原生正确值 | 说明 |
| --- | --- | --- |
| DiT | Turbo（`acestep_v1.5_turbo` / AIO） | 2B DiT，16G 稳 |
| Steps | **8** | Turbo 官方就是 8；20~30 是 SFT/Base 的用法，Turbo 堆步数只会更慢 |
| KSampler CFG | **1.0** | Turbo 不需要高 CFG；3~5 会乱、也更吃显存 |
| Sampler / Scheduler | `euler` / `simple` | 官方模板默认 |
| ModelSamplingAuraFlow shift | `3` | 官方模板默认 |
| LM 规划器 | `qwen_1.7b_ace15` | 对应你看到的“1.7B LM”；AIO 已内置 |
| LM CFG（节点里的 `cfg_scale`） | **2.0** | 这是 `TextEncodeAceStepAudio1.5` 的 LM 参数，不是 KSampler 的 CFG |
| generate_audio_codes | `true` | 打开才有 LM 生成的音频语义码，歌词对齐更好；OOM 时设 `false` 就是“关 LM”兜底 |
| Duration | 先 30~60s，稳定后 120s | `EmptyAceStep1.5LatentAudio` 最大 1000s（约 16.7 分钟），不是 8 分钟 |
| Batch | 1 | 不要多 batch |
| BPM | 60~190 按风格 | 曼达流行 70~90；节点范围 10~300 |
| timesignature | `4` | 4/4 最常用 |
| language | `zh` / `en` | 中文歌词用 `zh`；英文更稳用 `en` |
| keyscale | 如 `E minor` / `C major` | 不确定就留模板值 |
| Seed | 固定一个 | 模板里 `PrimitiveNode` 同时接 TextEncode 和 KSampler，改一处即可 |
| 输出 | `SaveAudioAdvanced`（flac）或 `SaveAudio`（wav） | 输出在 `ComfyUI-master\output\audio\`；要 wav 就把 format 改成 wav，或用 `SaveAudio` |

### 原方案 → 本机实际 对照

| 原方案说法 | 本机实际 |
| --- | --- |
| “CPU offload 打开” | ComfyUI 没有这个勾选框。默认动态显存/自动 offload；不够时启动加 `--lowvram` 或 `--novram`，或 `--reserve-vram 1` |
| “量化：启用 INT8” | 没有 INT8 开关。官方权重 bf16；分离版可在 `UNETLoader` 选 `fp8_e4m3fn`，或启动加 `--fp8_e4m3fn-unet` |
| “LM 1.7B，失败换 0.6B” | 1.7B 对应 `qwen_1.7b_ace15`；0.6B 是基础文本编码器，不是可切换的规划 LM。真正的降级是 `generate_audio_codes=false`（关 LM） |
| “vLLM 后端优先，报错切 pt” | ComfyUI 不用 vLLM，LM 就是 PyTorch 跑在 CLIP 里；没有这个选项 |
| “CFG 3.0~5.0” | Turbo 的 KSampler CFG=1.0；LM 的 `cfg_scale`=2.0。3~5 是 SFT/Base 的用法 |
| “Steps 20~30” | Turbo 8 步 |
| “32G 内存” | 本机实际 64GB，足够兜底 |

## 5. 第一次跑：先验证链路

1. 打开 **`ACE-Step 1.5 AIO 30s test.json`**（已经设好 30 秒、纯 BGM、无歌词、固定 seed）。
2. 想手动改的话：`Song Duration` 改 **30**（TextEncode 的 duration 和 EmptyLatent 是同一个 Primitive，会一起变）。
3. `lyrics` 留空（纯 BGM），`tags` 用：
   ```text
   warm mandopop, soft female vocal, acoustic guitar, gentle piano, 80 BPM, clean mix, emotional, smooth chorus
   ```
4. Seed 固定，点 **Run**。
5. 看控制台/队列：8 步，30s 音频，正常几十秒内完成（取决于当前 GPU 是否被占）。
6. 成功后再加歌词、把 Duration 拉到 60/120。

歌词示例（中文用 `language=zh`）：

```text
[Verse]
晚风慢慢掠过路口
影子跟着我在游走
[Chorus]
我还在等候
那句温柔问候
```

## 6. 显存/内存兜底顺序

按顺序试，不要一上来全开：

1. 确认没有别的任务占 GPU（当前 8188 可能在跑 H3 视频；等它结束或取消）。
2. Duration 降到 30~60s，Batch=1。
3. `generate_audio_codes=false`（关 LM，只留 DiT；歌词对齐会变差）。
4. 分离版把 `UNETLoader` 的 `weight_dtype` 改成 `fp8_e4m3fn`。
5. 启动 8188 时加参数（二选一，先试 `--novram` 更狠）：
   ```powershell
   E:\comfyUI\ComfyUI\python\python.exe main.py --port 8188 --disable-auto-launch --novram --reserve-vram 1
   ```
   或只加 `--fp8_e4m3fn-unet`（会降一点质量）。
6. 仍然 OOM：换 1.7B（不要 4B），或只做纯 BGM（关 LM）。

## 7. 常见报错

| 现象 | 处理 |
| --- | --- |
| 下拉框没有 `ace_step_1.5_turbo_aio.safetensors` | 放错目录。必须在 `E:\comfyUI\ComfyUI\models\checkpoints\`；刷新/重启 8188 |
| `CLIPLoader` 报错 / 加载文本编码器失败 | 改用 `DualCLIPLoader`，`type=ace`，两个文件分别选 0.6B 和 1.7B |
| `qwen_1.7b_ace15` 加载失败 | 文件不完整；用 `curl -C -` 续传，核对大小约 3.5GB |
| 生成音频空白/很短 | 检查 lyrics 是否为空、language 是否匹配、`generate_audio_codes` 是否 true、tags 是否为空 |
| 歌词和唱法对不上 | 先确认 LM 正常（`generate_audio_codes=true`），再用 `[Verse] [Chorus]` 分段；中文用 `zh` |
| 显存 OOM | 见第 6 节；优先关 LM/缩时长，不要先堆量化 |
| 模板库搜不到 ACE | 模板包旧；用第 3 节已放好的 JSON，或升级 `comfyui-workflow-templates==0.11.89` |

## 8. 已接入：8080 控制台的「音乐生成」模式（2026-11-26 实现）

现在 8080 有 `ace_step15` 模式（asset_type=AUDIO），无需再手写 API 工作流：

| 位置 | 内容 |
| --- | --- |
| `mcp_server/workflows/comfyui/ace_step15.json` | API 格式工作流（AIO 模型 + 8 步 KSampler + SaveAudio→FLAC）。`duration`/`seed` 走 `{{token}}` 占位符，因为它们在图里出现两处（TextEncode + Latent/KSampler） |
| `mcp_server/workflows/comfyui/ace_step15.schema.json` | 参数定义 + `x-comfyui.mapping`（`prompt`→节点94的 `tags`）、`outputs`→节点106、依赖 `ace_step_1.5_turbo_aio.safetensors` |
| `mcp_server/api/v1/generate.py` | `GENERATION_MODES["ace_step15"]` + `GenerateRequest.mode` Literal |
| `static/index.html` | 生成页多一个「音乐生成」页签；创作框模式/模型下拉加「音乐生成 / ACE-Step 1.5」 |
| `static/generation-ui.js` | 模式标签、歌词多行输入、宽高字段按 schema 隐藏、结果卡片用 `<audio>` 播放 |
| `static/composer-ui.js` | `music` ↔ `ace_step15` ↔ `aceStep` 三处映射 |

可用参数（其余走模板默认值）：

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `prompt`（必填） | — | 风格/配器标签，映射到 TextEncode 的 `tags`，英文最稳 |
| `lyrics` | `""` | 留空 = 纯 BGM；段落标签 `[Verse] [Chorus]` |
| `duration` | 30 | 秒，5~1000，同时写入 TextEncode 与 EmptyLatent |
| `seed` | 31 | 同时写入 TextEncode 与 KSampler |
| `steps` / `cfg` | 8 / 1.0 | Turbo 默认，一般不动 |
| `cfg_scale` / `temperature` | 2.0 / 0.85 | 规划 LM 参数 |
| `bpm` / `language` / `keyscale` / `timesignature` | 80 / `en` / `C major` / `4` | 中文歌词把 `language` 设为 `zh` |

提交与结果：

```bash
# 模式是否可用
curl http://127.0.0.1:8080/api/v1/generate/modes

# 生成（参数不填则用上表默认值）
curl -X POST http://127.0.0.1:8080/api/v1/generate -H "Content-Type: application/json" \
  -d '{"mode":"ace_step15","parameters":{"prompt":"warm mandopop, acoustic guitar, 80 BPM","lyrics":"","duration":30,"seed":31}}'

# 轮询任务
curl http://127.0.0.1:8080/api/v1/tasks/<task_id>
```

页面用法：打开 `http://127.0.0.1:8080/` → 生成页 → 「音乐生成」页签 → 提示词写风格标签 → 开始生成；产物为 FLAC，自动登记资产库（AUDIO 类型），卡片上可直接试听。

也可以继续用第 5 节的 8188 直连方式（改参数更灵活），两条链路用的是同一份模型。

## 9. 实测记录（2026-11-26，本机 4070 Ti SUPER 16G）

AIO 模型已下载完成：`E:\comfyUI\ComfyUI\models\checkpoints\ace_step_1.5_turbo_aio.safetensors`（9.34 GB，ModelScope 镜像，约 19~28MB/s）。

| 测试 | 工作流 | 结果 | 用时 | 输出 |
| --- | --- | --- | --- | --- |
| 纯 BGM 30s | `D:\UE_Temp\opencode\ace\ace_step15_30s_api.json` | success（prompt_id `a77d2b71`） | 约 7.3s（含首次加载模型） | `output\audio\ACE15_test_00001.flac` |
| 中文歌词 30s | `D:\UE_Temp\opencode\ace\ace_step15_30s_lyrics_api.json` | success（prompt_id `b3339e9c`） | 约 2.8s（模型已缓存） | `output\audio\ACE15_lyrics_zh_00001.flac` |

- 两个文件均为 48kHz / 立体声 / 30.000s FLAC；音量 mean -17.2dB / -19.1dB，peak 0.0dB / -2.0dB（非静音、未爆音）。
- 显存：模型常驻后 used 约 10.6GB / 16GB，剩余 5.3GB，16G 卡无需任何量化或 offload 参数。
- 队列单 worker：提交前先查 `GET /queue`，避免和 H3 视频任务互相阻塞。
- 提交方式：`python D:\UE_Temp\opencode\ace\ace_step15_run_test.py <workflow.json> <timeout秒>`。

### 8080 控制台链路（同日实测）

- 任务 `T-DBD513151C`：`mode=ace_step15`，`duration=20` → SUCCEEDED。
- ComfyUI 用时 29.1s（含模型从磁盘加载），输出 `ACE15_00001.flac`（833 KB，FLAC），`prompt_id=3bcb8fd1`。
- 资产 `A-BFA18A4173` 已登记为 **AUDIO** 类型，审核状态 PENDING_REVIEW。
- 回归：`pytest tests`（workflows / comfyui adapter / health 子集 25 passed；全量见 CI）。
