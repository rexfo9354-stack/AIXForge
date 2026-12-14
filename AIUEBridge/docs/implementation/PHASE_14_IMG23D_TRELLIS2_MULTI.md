# Phase 14 — 图生3D Trellis2 多视图工作流基线、批量生产与质检接入

> 状态：实施说明 / OpenCode 执行依据  
> 日期：2026-11-28  
> 工作区：`D:\AIUEBridge_Build` 是 junction，指向 `D:\软件\AIUEBridge_SingleWorkstation\AIUEBridge`。  
> 本阶段原则：**以真实跑通的工作流为唯一基线；不覆盖、不删除、不重连原始工作流 JSON。**

---

## 1. 不可变基线

### 1.1 基线文件

| 项 | 值 |
|---|---|
| 工作流 ID | `img23d_trellis2_multi` |
| 工作流名称 | 图生3D Trellis2 多视图 |
| 资源等级 | `GPU_HEAVY` |
| 仓库工作流 | `mcp_server/workflows/comfyui/img23d_trellis2_multi.json` |
| 仓库 schema | `mcp_server/workflows/comfyui/img23d_trellis2_multi.schema.json` |
| 冻结基线 | `mcp_server/workflows/img23d_trellis2_multi.lock.json` |
| 冻结版本 | `locked_version = 11` |
| 冻结状态 | `FROZEN` |
| 生成模式 | `img23d`，定义于 `api/v1/generate.py :: GENERATION_MODES["img23d"]` |
| 资产类型 | `MODEL` |
| 输出节点 | `322` (`Save3DAdvanced`) |
| 基线产物 | GLB（lock 文件记为 `3d / GLB`） |

已实测校验：

| 文件 | SHA-256 |
|---|---|
| `img23d_trellis2_multi.json` | `475b0933f47e0f2bf3d5ccbde7ce224b66b82ff3802b4e330080a0bfd7cfced7` |
| `img23d_trellis2_multi.schema.json` | `62999ec8269a7a72a11ddc471dd58450759ab7a8cddbefca98a40d5f5484ae6a` |

两个哈希与 `img23d_trellis2_multi.lock.json` 中的 `hashes` / `db_checksum` / `db_schema_hash` 一致。

### 1.2 硬约束

1. **禁止修改原始工作流文件**。任何增强都只能发生在以下位置之一：
   - 新增任务步骤（推荐）；
   - 新增 Blender / QA 适配器操作；
   - 在工作流目录注册一个新 ID / 新版本副本，原文件保持只读；
   - 新增外围导出、质检、报告代码。
2. **禁止把节点 331 接回节点 91**。lock 文件 `key_fixes_frozen` 明确记录 v10 修复：`Trellis2ShapeStage(91)` 的 `positive/negative` 必须来自 `Pixal3DConditioning(400)`；接回 `Pixal3DMultiViewConditioning(331)` 会导致 `trellis2_proj_feats is missing`。
3. **禁止将 QA 参数塞进 workflow parameters**。schema 为 `additionalProperties: false`，`ComfyWorkflowRegistry.build_prompt()` 对未映射参数会报 `MAPPING_INVALID`。QA 配置必须作为任务级字段或步骤级 `input` 传递。
4. **禁止把 `POST /api/v1/comfyui/prompt` 当作正式生产入口**。当前它是直连代理，绕过 Scheduler。批量与正式生成只走 `/api/v1/batches`、`/api/v1/tasks` 或 `/api/v1/generate`。
5. 原始 JSON 顶层 `id`、`name`、`resource_class` 是登记元数据，不是 ComfyUI 节点；节点总数为 **59**。

### 1.3 图完整性

- 工作流节点数：59。
- 节点引用边数：91。
- 91 条引用全部可在同一文件中找到对应节点，无悬空引用。
- schema 接受 14 个参数，其中 **13 个是 `{{token}}` 模板变量**，第 14 个 `images` 由 `x-comfyui.multi_image` 特殊展开。

---

## 2. 当前工作流已具备的能力

| 能力 | 节点 | 作用 | 判断 |
|---|---|---|---|
| 参考图加载 | `122` | `LoadImage`，`{{image}}` | 保留，是第一张参考图入口 |
| 多图聚合 | `326` | `BatchImagesNode`，当前仅 `images.image0=[122,0]` | 保留，是 `images` 批量注入点 |
| 背景移除 | `193` → `192` | `birefnet.safetensors` + `RemoveBackground` | 保留，由 `remove_background` 控制 |
| 主体裁剪 / 三视角拆分 | `248` → `303` → `312` → `302` → `327/328/329` | mask 选择、裁图、拆 front/left/back | 保留，是当前多视图条件来源 |
| 单图条件 | `400` | `Pixal3DConditioning` | 保留，且是当前结构采样/形状阶段的唯一有效条件源 |
| 多视图条件 | `331` | `Pixal3DMultiViewConditioning` | 原样保留但当前无下游；禁止接回 `91` |
| 结构潜变量与 VAE | `87`、`3`、`119`、`117` | `EmptyTrellis2LatentStructure`、结构采样、结构解码 | 保留 |
| Shape / Upsample / Texture | `91`、`18`、`23`、`92`、`94`、`98`、`12`、`93` | Trellis2 三阶段生成与解码 | 保留，是核心生成链 |
| Mesh 信息读取 | `202` | `GetMeshInfo(mesh=[92,0])` | 保留；仅作为 `241` 输入，不等同于质检报告 |
| 重网格化 | `241` | `RemeshMesh`，含 `sign_mode.fill=20`、`drop_small_components=0.01` | 保留；不是独立 Fill Holes / Weld 节点 |
| 面数简化 | `186` | `DecimateMesh` | 保留 |
| 法线平滑 | `238`、`260` | `MeshSmoothNormals` | 保留；不等于几何修复 |
| UV 展开 | `196` | `UnwrapMesh`，`weld_distance=0.0002` | 保留；不是 UV 质检 |
| UV 预览 | `261` → `262` | `RenderUVAtlas` + `PreviewImage` | 保留；仅可视化 |
| 体素颜色烘焙 | `147` | `BakeTextureFromVoxel` | 保留 |
| AO 烘焙 | `233` → `235` | `BakeAmbientOcclusion` | 保留 |
| 法线烘焙 | `224` → `226` | `BakeNormalMapFromMesh` | 保留 |
| 材质应用 | `210` | `ApplyTextureToMesh`，BaseColor/Metallic/Roughness/AO/Normal | 保留 |
| 未纹理模型输出 | `252` → `282` → `323` | `PaintMesh` → `MeshToFile3D` → `Preview3DAdvanced` | 保留，作为中间预览分支 |
| 最终模型输出 | `260` → `285` → `322` | `MeshToFile3D` → `Save3DAdvanced` | 保留，`322` 是正式输出节点 |
| 3D 预览 | `246`、`323` | `Preview3DAdvanced` | 保留，仅调试 |

---

## 3. 参数注入与批量映射

### 3.1 注入机制

依据 `mcp_server/adapters/comfyui/registry.py`：

- `ComfyWorkflowRegistry.build_prompt()` 先执行 schema 校验。
- 普通参数走 `_replace_token()`：只有当工作流中的值**完全等于** `{{token}}` 时才替换。
- `images` 是特例：读取 `x-comfyui.multi_image`：
  - `param = "images"`
  - `batch_node = "326"`
  - `input_prefix = "images.image"`
  - `first_node = "122"`
  - 第 1 张替换节点 `122.image`；第 2..N 张动态创建 `LoadImage` 节点（起始 ID `900001`）并写入节点 `326` 的 `images.imageN`。
  - 仅 1 张时不改动模板，保持单图链路一致。
- 如果参数未被 token 命中，也没有 mapping，则返回 `MAPPING_INVALID`。

### 3.2 13 个模板变量落点

| 参数 | schema 约束 / 默认 | 实际注入节点与输入 |
|---|---|---|
| `seed` | int 0..4294967292，默认 42 | `3.seed`、`18.seed`、`23.seed`、`12.seed` |
| `ss_steps` | int 1..50，默认 12 | `3.steps` |
| `ss_cfg` | number 0..20，默认 7.5 | `3.cfg` |
| `slat_steps` | int 1..50，默认 20 | `18.steps` |
| `texture_steps` | int 1..50，默认 12 | `12.steps` |
| `sampler_name` | euler / heun / heunpp2 / dpmpp_2m / uni_pc，默认 euler | `3.sampler_name`、`18.sampler_name`、`23.sampler_name`、`12.sampler_name` |
| `target_resolution` | int 1024..2048，默认 1024 | `94.target_resolution` |
| `remesh_resolution` | int 256..4096，默认 1332 | `241.resolution` |
| `target_face_count` | int 1000..5000000，默认 1537900 | `186.target_face_count` |
| `texture_size` | int 512..8192，默认 4096 | `288.value` → `196.resolution`、`147.texture_size` |
| `image` | string，必填 | `122.image` |
| `filename_prefix` | string，默认 `3d/ComfyUI` | `322.filename_prefix` |
| `remove_background` | bool，默认 true | `248.switch` |
| `images` | string[] 1..6，非模板 token | `326` 多图聚合，见 3.1 |

注意：节点 `23.steps` 固定为 12、`23.scheduler` 固定为 `simple`；lock 文件 v11 明确这是为了保持原耗时，不能擅自参数化。

### 3.3 批量生产入口

现有批量能力：

- 请求端点：`POST /api/v1/batches`（`api/v1/workflows.py:113`）。
- 服务：`mcp_server/workflows/batch.py :: BatchService.create()`。
- 限制：每批任务数同时受 `workflows.max_batch` 与 `workflows.validator.MAX_BATCH_SIZE` 限制。
- seed 处理：`BatchService.create()` 对整数 `seed` 自动执行 `seed + index`。
- 幂等键：`f"{batch_id}:{index}"`。
- 状态聚合：`CREATED / QUEUED / RUNNING / NEEDS_REVIEW / PARTIAL_FAILED / SUCCEEDED`。
- 执行仍由单 worker `Scheduler` 串行推进，批量不等于并发。

现有生成入口：

- `POST /api/v1/generate`，`mode="img23d"`。
- `generate.py:251-273` 建立两步链：
  1. `workflow`，`resource_class=GPU_HEAVY`，`timeout_seconds=1800`，`max_attempts=1`；
  2. `asset_register`，`resource_class=CPU_IO`，`depends_on=[0]`，`max_attempts=2`。

建议批量请求形态：

```json
POST /api/v1/batches
{
  "workflow_id": "img23d_trellis2_multi",
  "count": 4,
  "parameters": {
    "image": "image (8).png",
    "images": ["image (8).png", "left.png", "back.png"],
    "seed": 42,
    "ss_steps": 12,
    "ss_cfg": 7.5,
    "slat_steps": 20,
    "texture_steps": 12,
    "sampler_name": "euler",
    "target_resolution": 1024,
    "remesh_resolution": 1332,
    "target_face_count": 1537900,
    "texture_size": 4096,
    "remove_background": true,
    "filename_prefix": "3d/ComfyUI"
  },
  "session_id": "batch-001",
  "auto_approve": false,
  "approval": {
    "allow_create": true,
    "allow_overwrite": false
  }
}
```

约束：`images` 是单任务内最多 6 张参考图；`count` 是任务条数。二者不要混用。

---

## 4. 59 个节点的真实清单与保留决定

> 输入列中的 `[id,n]` 表示引用节点 `id` 的第 `n` 个输出。  
> “去向”列只列节点引用边，不列纯 UI 预览消费。

| ID | class_type | 关键输入 | 去向 | 阶段 | 决定 |
|---|---|---|---|---|---|
| 3 | KSampler | model=[108,0], seed=`{{seed}}`, steps=`{{ss_steps}}`, cfg=`{{ss_cfg}}`, sampler=`{{sampler_name}}`, positive=[400,0], negative=[400,1], latent=[87,0] | 119.samples | 结构采样 | 原样保留 |
| 12 | KSampler | model=[40,0], seed=`{{seed}}`, steps=`{{texture_steps}}`, cfg=1, positive/negative/latent=[98,0/1/2] | 93.samples | 纹理采样 | 原样保留 |
| 15 | CLIPVisionLoader | clip_name=`dino_v3_L_naf_fp32.safetensors` | 331、400 | 条件模型 | 原样保留 |
| 18 | KSampler | model=[126,0], steps=`{{slat_steps}}`, cfg=7.5, positive/negative/latent=[91,0/1/2] | 94.shape_latent | 形状采样 | 原样保留 |
| 23 | KSampler | model=[126,0], steps=12, cfg=7.5, sampler=`{{sampler_name}}`, scheduler=simple, positive/negative/latent=[94,0/1/2] | 92.samples、98.shape_latent | 二次形状采样 | 原样保留；步数与 scheduler 不参数化 |
| 40 | UNETLoader | `pixal3d_int8_convrot.safetensors` | 12、279、199 | 模型 | 原样保留 |
| 87 | EmptyTrellis2LatentStructure | batch_size=1 | 3.latent_image | 潜变量 | 原样保留 |
| 91 | Trellis2ShapeStage | positive=[400,0], negative=[400,1], voxel=[119,0] | 18、94 | 形状阶段 | 原样保留；禁止改接 331 |
| 92 | VaeDecodeShapeTrellis | samples=[23,0], vae=[117,0] | 93.shape_subdivides、202.mesh、147.reference_mesh | 形状解码 | 原样保留 |
| 93 | VaeDecodeTextureTrellis | samples=[12,0], vae=[118,0], shape_subdivides=[92,1] | 147.voxel_colors、252.voxel_colors | 纹理解码 | 原样保留 |
| 94 | Trellis2UpsampleStage | positive/negative=[91,0/1], shape_latent=[18,0], vae=[117,0], target_resolution=`{{target_resolution}}` | 98、23 | 上采样 | 原样保留 |
| 98 | Trellis2TextureStage | positive/negative=[94,0/1], shape_latent=[23,0] | 12 | 纹理阶段 | 原样保留 |
| 108 | ModelSamplingSD3 | model=[125,0], shift=5 | 3.model | 采样配置 | 原样保留 |
| 117 | VAELoader | `trellis_2_shape_vae_bf16.safetensors` | 119、94、92 | 模型 | 原样保留 |
| 118 | VAELoader | `trellis_2_texture_vae_bf16.safetensors` | 93 | 模型 | 原样保留 |
| 119 | VaeDecodeStructureTrellis2 | samples=[3,0], vae=[117,0], resolution="32" | 91.voxel | 结构解码 | 原样保留 |
| 122 | LoadImage | image=`{{image}}` | 326.images.image0、248.on_false | 输入 | 原样保留；第一张图入口 |
| 125 | RescaleCFG | model=[199,0], multiplier=0.7 | 108.model | 采样配置 | 原样保留 |
| 126 | RescaleCFG | model=[279,0], multiplier=0.5 | 18、23 | 采样配置 | 原样保留 |
| 147 | BakeTextureFromVoxel | mesh=[196,0], voxel_colors=[93,0], texture_size=[288,0], reference_mesh=[92,0] | 164/207/208 预览 | 纹理烘焙 | 原样保留 |
| 164 | PreviewImage | images=[147,0] | 210.base_color | 贴图分支 | 原样保留；虽名为 Preview，实际作为 BaseColor |
| 186 | DecimateMesh | mesh=[241,0], target_face_count=`{{target_face_count}}`, placement=midpoint | 238.mesh | 网格优化 | 原样保留 |
| 192 | RemoveBackground | model=[193,0], image=[326,0] | 248.on_true | 输入预处理 | 原样保留 |
| 193 | LoadBackgroundRemovalModel | `birefnet.safetensors` | 192 | 输入预处理 | 原样保留 |
| 196 | UnwrapMesh | mesh=[238,0], segmenter=pec, resolution=[288,0], padding=1, weld_distance=0.0002 | 261、210、147、233、224 | UV/低模 | 原样保留；weld_distance 不是显式 Weld QA |
| 199 | CFGOverride | model=[40,0], cfg=1, start=0.667, end=1 | 125.model | 采样配置 | 原样保留 |
| 202 | GetMeshInfo | mesh=[92,0] | 241.mesh | 网格信息 | 原样保留；信息未输出为质检报告 |
| 207 | PreviewImage | images=[147,1] | 210.metallic | 贴图分支 | 原样保留；作为 Metallic |
| 208 | PreviewImage | images=[147,2] | 210.roughness | 贴图分支 | 原样保留；作为 Roughness |
| 210 | ApplyTextureToMesh | mesh=[196,0], base_color=[164,0], metallic=[207,0], roughness=[208,0], occlusion=[235,0], normal=[226,0] | 260.mesh | 材质应用 | 原样保留 |
| 224 | BakeNormalMapFromMesh | low_poly=[196,0], high_poly=[241,0], resolution=2048, cage=0.05, ignore_backfaces=true | 226.images | 法线烘焙 | 原样保留 |
| 226 | PreviewImage | images=[224,0] | 210.normal_map | 贴图分支 | 原样保留；作为 Normal |
| 233 | BakeAmbientOcclusion | low_poly=[196,0], high_poly=[241,0], resolution=1024, samples=64, max_distance=0.71, strength=1, bias=0.01 | 235.images | AO 烘焙 | 原样保留 |
| 235 | PreviewImage | images=[233,0] | 210.occlusion | 贴图分支 | 原样保留；作为 AO |
| 238 | MeshSmoothNormals | mesh=[186,0], crease_angle=180 | 252.mesh、196.mesh | 法线 | 原样保留 |
| 241 | RemeshMesh | mesh=[202,0], resolution=`{{remesh_resolution}}`, sign_mode=solid, fill=20, qef=false, smooth_iters=20, drop_small_components=0.01 | 233.high_poly、224.high_poly、186.mesh | 重网格 | 原样保留；不是独立补洞/焊接 |
| 246 | Preview3DAdvanced | model_3d=[285,0], 1024×1024 | 无 | 预览 | 原样保留，仅调试 |
| 248 | ComfySwitchNode | switch=`{{remove_background}}`, on_false=[122,1], on_true=[192,0] | 303.mask | 流程开关 | 原样保留 |
| 252 | PaintMesh | mesh=[238,0], voxel_colors=[93,0] | 282.mesh | 中间模型 | 原样保留 |
| 260 | MeshSmoothNormals | mesh=[210,0], crease_angle=180 | 285.mesh | 法线 | 原样保留 |
| 261 | RenderUVAtlas | mesh=[196,0], resolution=1024 | 262.images | UV 预览 | 原样保留；非 UV 质检 |
| 262 | PreviewImage | images=[261,0] | 无 | 预览 | 原样保留，仅调试 |
| 279 | CFGOverride | model=[40,0], cfg=1, start=0.769, end=1 | 126.model | 采样配置 | 原样保留 |
| 282 | MeshToFile3D | mesh=[252,0] | 323.model_3d | 中间导出 | 原样保留 |
| 285 | MeshToFile3D | mesh=[260,0] | 246、322 | 最终导出 | 原样保留 |
| 288 | PrimitiveInt | value=`{{texture_size}}` | 147.texture_size、196.resolution | 参数中转 | 原样保留 |
| 302 | PreviewImage | images=[312,0] | 327、328、329 | 三视角拆分 | 原样保留；虽名为 Preview，实际作为裁剪图源 |
| 303 | MaskPreview | mask=[248,0] | 312.masks | 遮罩 | 原样保留 |
| 312 | ImageCropToMask | images=[326,0], masks=[303,0], width=1024, height=1024, pad_factor=1.1 | 302.images | 输入预处理 | 原样保留 |
| 322 | Save3DAdvanced | model_3d=[285,0], filename_prefix=`{{filename_prefix}}`, 1024×1024 | 无 | 正式输出 | 原样保留；输出节点，不得更换 |
| 323 | Preview3DAdvanced | model_3d=[282,0], 1024×1024 | 无 | 预览 | 原样保留，仅调试 |
| 324 | LoadImage | image=`image (2).png` | 无 | 遗留 | 原样保留但当前未接入；禁止删除、禁止引用 |
| 325 | LoadImage | image=`image (2).png` | 无 | 遗留 | 原样保留但当前未接入；禁止删除、禁止引用 |
| 326 | BatchImagesNode | images.image0=[122,0] | 192.image、312.images | 多图入口 | 原样保留；`images` 展开点 |
| 327 | ImageFromBatch | image=[302,0], batch_index=0, length=1 | 331.front、400.image | 三视角拆分 | 原样保留 |
| 328 | ImageFromBatch | image=[302,0], batch_index=1, length=1 | 331.left | 三视角拆分 | 原样保留 |
| 329 | ImageFromBatch | image=[302,0], batch_index=2, length=1 | 331.back | 三视角拆分 | 原样保留 |
| 331 | Pixal3DMultiViewConditioning | clip=[15,0], fov=20, front=[327,0], left=[328,0], back=[329,0] | 无 | 遗留多视图分支 | 原样保留但当前无下游；禁止接回 91 |
| 400 | Pixal3DConditioning | clip=[15,0], image=[327,0], camera_angle_x=49.13 | 3、91 | 有效条件 | 原样保留；当前生成链关键节点 |

---

## 5. 缺失能力与改造位置

| 缺失 / 待验证能力 | 基线现状 | 改造位置 | 是否改原工作流 |
|---|---|---|---|
| 显式 Fill Holes | 无独立节点；`241.sign_mode.fill=20` 是 RemeshMesh 参数 | 新增 Blender `qa_mesh` / `optimize` 后置步骤，或新版本工作流副本 | 否 |
| 显式 Weld | `196.weld_distance=0.0002` 仅属于 UnwrapMesh；`adapters/blender/scripts/bridge_task.py::handle_optimize()` 已有 `bmesh.ops.remove_doubles` | 把 Blender `optimize` 作为独立任务步骤；不要改 `196` | 否 |
| UV 重叠 / 拉伸检测 | `261` 仅渲染 UV 图 | 新增 Blender 契约 op `qa_mesh`，输出 island/overlap/stretch 指标；`uv` op 只负责重新 smart project，不等于检测 | 否 |
| 几何质量评分 | `202` 只把 mesh 送给 `241`，无报告 | 新增 `qa_mesh` 步骤，写 `task_steps.output_json` 与资产 metadata | 否 |
| GLB / FBX 明确导出 | `322 Save3DAdvanced` 产出 GLB；schema 列了 GLB/GLTF/FBX/OBJ，但图内无格式参数节点 | 新增 Blender `export` 后置步骤生成 FBX/GLB 变体；不要给 `322` 增加模板 token | 否 |
| 批量质检闸门 | `BatchService` 只聚合任务状态，无 QA 门槛 | 在 BatchService 生成 steps 时追加 QA 步骤；失败进入 `NEEDS_REVIEW`，不自动导入 UE | 否 |
| 多视图条件有效性 | `331` 当前无下游；v10 修复要求 `91` 必须接 `400` | 保持现状；如需启用多视图条件，另建新版本并做 A/B 验证 | 否 |

---

## 6. 质检接入设计

### 6.1 任务步骤链

保留现有两步链，并在其后追加可选步骤：

```text
workflow (img23d_trellis2_multi)
  ↓
asset_register
  ↓
blender export   [可选：生成 FBX / 明确 GLB 变体]
  ↓
blender optimize [可选：weld + recalc normals，产物另登记]
  ↓
qa_mesh          [推荐：质量评分与闸门]
  ↓
ue_import        [可选：仅 APPROVED 资产]
```

实现要求：

- QA 参数必须来自任务级字段或步骤 `input`，不得进入 `parameters`。
- 建议在 `BatchCreateRequest` / `TaskCreateRequest` 增加 `qa_profile`，并在新迁移中持久化 `qa_profile_json`；迁移号必须按当前最大版本顺延——当前工作区已有 `0010_drama_project_docs.sql`，下一次应为 `0011_img23d_qa.sql` 之类。若只做最小实现，可直接写入 QA 步骤的 `input`。
- `qa_mesh` 可先作为 Blender 新 op 加入：
  - `mcp_server/adapters/blender/contract.py`：`OPS` 增加 `qa_mesh`，新增指标归一函数；
  - `mcp_server/adapters/blender/scripts/bridge_task.py`：新增 `handle_qa_mesh()`；
  - `mcp_server/adapters/blender/client.py`、`executor.py`：补齐协议与执行器；
  - `mcp_server/api/v1/services.py`：`register_executor("qa_mesh", ...)`。
- Blender 现有能力可复用：
  - `handle_uv()`：smart project，**不是** UV 检测；
  - `handle_optimize()`：`remove_doubles + recalc_face_normals`，可作为显式 Weld 后置步骤；
  - `handle_export()`：FBX / GLB / OBJ 导出。

### 6.2 QA 输出结构建议

`qa_mesh` 步骤的 `output_json` 建议包含：

```json
{
  "workflow_id": "img23d_trellis2_multi",
  "source_asset_id": "...",
  "source_sha256": "...",
  "mesh": {
    "vertices": 0,
    "faces": 0,
    "components": 0,
    "boundary_edges": 0,
    "non_manifold_edges": 0,
    "degenerate_faces": 0
  },
  "uv": {
    "islands": 0,
    "overlap_pairs": 0,
    "max_stretch": 0.0,
    "coverage": 0.0
  },
  "textures": {
    "base_color": {"present": true, "width": 4096, "height": 4096},
    "normal": {"present": true, "width": 2048, "height": 2048},
    "roughness": {"present": true, "width": 4096, "height": 4096},
    "metallic": {"present": true, "width": 4096, "height": 4096},
    "ao": {"present": true, "width": 1024, "height": 1024}
  },
  "score": 0,
  "issues": [],
  "pass": false
}
```

建议阈值（需试跑标定，不写死进原工作流）：

- `faces <= target_face_count`；
- `boundary_edges == 0`（若要求封闭网格）；
- `non_manifold_edges == 0`；
- `degenerate_faces == 0`；
- `overlap_pairs == 0`；
- `max_stretch <= 2.0`；
- UV / 贴图分辨率不低于对应参数；
- BaseColor、Normal、Roughness 必须存在；Metallic、AO 缺失记 warning。

判定与落点：

- QA 通过：写 `QA_PASSED` 事件，资产保持可审核；
- QA 失败：写 `QA_FAILED` 事件，任务进入 `NEEDS_REVIEW`，**不自动重试、不自动导入 UE**；
- 指标写入 `task_steps.output_json`，摘要写入 `asset_versions.metadata_json`；
- 报告端点 `GET /api/v1/tasks/{id}/report` 展示 QA 结果与失败原因。

---

## 7. OpenCode 实施任务拆分

| 顺序 | 任务 | 主要文件 | 验收 |
|---|---|---|---|
| 1 | 冻结校验 | `tests/test_workflows.py`（新增用例） | 断言两个 SHA-256、59 节点、91 引用、13 token、输出节点 322；不修改原 JSON |
| 2 | 参数映射回归 | `tests/test_workflows.py` | 13 个参数逐一生成 prompt 并断言落点；`images` 1/3/6 张展开正确 |
| 3 | 批量入口增强 | `api/v1/workflows.py`、`workflows/batch.py`、可选新迁移 | `qa_profile` 不进入 `parameters`；seed 递增；幂等键与 max_batch 不变 |
| 4 | Blender QA op | `adapters/blender/contract.py`、`scripts/bridge_task.py`、`client.py`、`executor.py`、`services.py` | `qa_mesh` 返回完整 JSON；`optimize` / `export` 仍通过原测试 |
| 5 | QA 闸门 | `tasks/state_machine.py`、`tasks/scheduler.py`、`assets/service.py` | QA 失败进入 NEEDS_REVIEW；无 UNKNOWN 自动重跑；UE 导入仍要求 APPROVED |
| 6 | 报告展示 | `api/v1/tasks.py`、`static/tasks-ui.js` | 任务报告显示 QA 分数、指标与问题列表 |
| 7 | 端到端验证 | 手工 + pytest | 原工作流 SHA 不变；批量 2 条成功；1 条 QA 失败被拦截；无 `/prompt` 直连绕过 |

### 明确禁止

- 不修改 `img23d_trellis2_multi.json` 与 `img23d_trellis2_multi.schema.json`。
- 不删除 / 不重连 `324`、`325`、`331`。
- 不把 `91.positive/negative` 接回 `331`。
- 不改 `23.steps=12` 与 `23.scheduler=simple`。
- 不在 `parameters` 里新增 `qa_profile`、`format`、`quality` 等 schema 外字段。
- 不改 UE 工具数、端口默认值、ComfyUI 0.42.0 / frontend 1.55.18 基线。
- 不在本阶段引入 Redis / Kubernetes / 多 GPU 调度。

---

## 8. 验收清单

- [ ] 原始工作流 JSON SHA-256 仍为 `475b...ced7`。
- [ ] 原始 schema SHA-256 仍为 `6299...6a`。
- [ ] `GET /api/v1/workflows/img23d_trellis2_multi/validate` 返回 valid=true，DB version=11。
- [ ] 工作流节点 59、引用 91、模板变量 13、输出节点 322。
- [ ] `POST /api/v1/batches` 能按 `img23d_trellis2_multi` 创建受限批量任务。
- [ ] `images` 列表按节点 `326` 展开，单图链路保持原样。
- [ ] QA 参数不进入 workflow parameters。
- [ ] `qa_mesh` 输出几何、UV、贴图、评分与判定。
- [ ] QA 失败后任务进入 `NEEDS_REVIEW`，UE 导入被阻止。
- [ ] 任务报告展示 QA 结果。
- [ ] 未修改 ComfyUI 原始工作流、未绕过 Scheduler 直连 `/prompt`。

---

## 9. 与现有文档的关系

- `AIUEBridge_Studio/docs/STUDIO_IMPLEMENTATION_AUDIT.md` 是总体审查与第二批计划；本文件补充其中的“图生3D 批量 + 质检”具体执行基线。
- `docs/architecture/04_COMFYUI.md` 继续定义 Adapter 边界；本文件不修改其职责。
- `docs/implementation/PHASE_08_13_PLATFORM.md` 是历史实施记录；本阶段作为 Phase 14 单列，避免覆盖历史记录。
