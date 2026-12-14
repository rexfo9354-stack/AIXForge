# img23d_trellis2_multi v12 修复链候选说明

## 状态

- 候选状态：`CANDIDATE_REAL_GLB_VALIDATED`
- 生产工作流：`img23d_trellis2_multi` 仍为 `version=11`，未切换
- 候选工作流 id：`img23d_trellis2_multi_v12_candidate`（独立 id，DB 版本为 1）
- 本轮未修改任何 v11 文件、未改生产 DB 指针、未升级依赖、未提交 git

## 变更范围

只新增两个真实修复节点，不引入新参数、不新增假旋钮：

```text
DecimateMesh(186)
  -> WeldVertices(340)   epsilon_rel=1e-5, epsilon_abs=0
  -> FillHoles(341)      max_perimeter=0.01, weld_epsilon_rel=0,
                         max_vertices=16, fill_chains=false
  -> MeshSmoothNormals(238)
  -> UnwrapMesh / Bake / ApplyTexture / MeshToFile3D(285)
  -> Save3DAdvanced(322)  [输出 GLB]
```

只改动一条既有连线：`238.inputs.mesh` 从 `["186", 0]` 改为 `["341", 0]`。

保持不变的冻结约束：

- 节点 `23` 的 `steps=12`
- 节点 `91` 的 `positive/negative` 仍接 `400`
- 节点 `324/325/331` 未删除
- 输出节点 `322 Save3DAdvanced` 未替换
- 13 个 schema token 完全不变
- `high_poly` 仍来自 `241`，`reference_mesh` 仍来自 `92`

未接入的非修复节点：`MergeMeshes`、`RotateMesh`、`Load3D`、`Load3DAdvanced`、`SaveGLB`、`Preview3D`。

## 新增文件

- `mcp_server/workflows/comfyui/img23d_trellis2_multi_v12_candidate.json`
- `mcp_server/workflows/comfyui/img23d_trellis2_multi_v12_candidate.schema.json`
- `mcp_server/workflows/img23d_trellis2_multi_v12_candidate.lock.json`
- `mcp_server/scripts/validate_workflow_candidate.py`
- `mcp_server/tests/test_workflow_v12_candidate.py`

## Dry-run 校验

```powershell
python AIUEBridge/mcp_server/scripts/validate_workflow_candidate.py `
  --object-info-url http://127.0.0.1:8188/object_info
```

结果：

- `ok=true`
- 61 节点 / 93 连线 / 13 token
- v11 workflow/schema SHA256 未变
- prompt 可构建，无未解析 token
- 所有 class_type 均在 ComfyUI `/object_info` 中注册
- 没有提交任务、没有数据库写入

## 真实 GLB 验证

使用同一张 `D.png` 和 v11 默认验证档，通过 `workflow_id` 覆盖调用候选：

- 任务：`T-CFCF0C057A`
- 状态：`SUCCEEDED`
- 耗时：`138.656s`
- prompt id：`efedf95d-c0b9-4fd9-8538-dd9a7afb1676`
- 输出：`ComfyUI_00030.glb`
- 资产：`A-C72930DBCC`
- 审核状态：`PENDING_REVIEW`
- 大小：`67,312,828` bytes
- SHA256：`68ef5990165c87f1136154d572503a97fcf534f39488ded86205d8bb4a3a7309`

ComfyUI history 已确认实际执行了：

- `340 WeldVertices`：`mesh=["186",0]`，`epsilon_rel=1e-5`
- `341 FillHoles`：`mesh=["340",0]`，`max_perimeter=0.01`，`weld_epsilon_rel=0`，`max_vertices=16`，`fill_chains=false`
- `238 MeshSmoothNormals`：`mesh=["341",0]`
- 节点 `3/12/18/23/186/241/322` 参数与默认验证档一致

### 与 v11 输出对比

| 项 | v11 (`T-ED3B13BB7F`) | v12 候选 (`T-CFCF0C057A`) | 差值 |
|---|---:|---:|---:|
| 文件字节 | 68,938,852 | 67,312,828 | -1,626,024 |
| POSITION 顶点 | 813,457 | 816,236 | +2,779 |
| 三角面 | 1,535,962 | 1,535,890 | -72 |
| meshes / primitives | 1 / 1 | 1 / 1 | 不变 |
| materials / images / textures | 1 / 3 / 3 | 1 / 3 / 3 | 不变 |

GLB header 均为 glTF 2.0，JSON/BIN chunk 可正常解析。

顶点增加且三角面略减，符合先焊接重合点、再补小洞的预期；贴图资源数量未变，说明修复发生在 UV/烘焙之前，没有破坏贴图链。

## 如何复用候选

```json
{
  "mode": "img23d",
  "workflow_id": "img23d_trellis2_multi_v12_candidate",
  "parameters": {
    "image": "D.png",
    "ss_steps": 12,
    "ss_cfg": 7.5,
    "slat_steps": 20,
    "sampler_name": "euler",
    "texture_steps": 12,
    "target_resolution": 1024,
    "texture_size": 4096,
    "remove_background": true,
    "target_face_count": 1537900,
    "remesh_resolution": 1332,
    "seed": 42,
    "filename_prefix": "3d/ComfyUI"
  },
  "auto_approve": true
}
```

提交前仍需确认 ComfyUI 队列空闲；本轮曾因已有 v11 任务占用队列而等待，不插队、不取消他人任务。

## 升级为生产版本的条件

需要用户明确批准后才能执行。批准前不做以下动作：

- 不把候选注册为 `img23d_trellis2_multi` 的 `version=12`
- 不更新 v11 lock 或冻结测试常量
- 不改前端默认入口
- 不改生产 DB 指针

若未来批准升级，必须通过独立提交完成，并同步更新 lock、冻结测试和 Phase 14 文档；当前 v11 文件保持原样，便于回滚对照。
