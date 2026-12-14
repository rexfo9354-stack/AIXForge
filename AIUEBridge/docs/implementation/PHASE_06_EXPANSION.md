# PHASE 06 — 工作流扩展

梳理 asset_factory recipes 与 Workflow Registry；增加更多纹理/图像 recipe、受限批量生成、资产标签/检索/审核/版本比较、任务 UI、蓝图/Widget/Gameplay 工具任务化封装。每个 workflow 有 schema、资源等级、依赖、测试输入和预期输出。

仍为单工作站，不增加远程 Worker、多 GPU 或分布式调度。

---

## 实施记录

### 1. Workflow Registry 元数据补全
- 迁移 `0002_phase06_expansion.sql`：`workflows` 追加 `dependencies_json` / `test_input_json` /
  `expected_output_json` / `max_batch`（只增列，语义不变）。
- 约定元数据来源（保持标准 JSON Schema 结构）：
  - 依赖 → `x-comfyui.dependencies`
  - 测试输入 → `examples[0]`
  - 预期输出 → `x-comfyui.outputs`
- `WorkflowService.register` 自动推导，缺失项写入 `validation.warnings`（不阻断登记）；
  `validate` / `validate-all` 同步返回 `warnings`。
- `max_batch` 受 `workflows.validator.MAX_BATCH_SIZE = 8` 硬限。

### 2. 新增纹理/图像 recipe
| workflow | 用途 | 默认尺寸 | 资源等级 |
|---|---|---|---|
| `texture_seamless_v1` | 无缝平铺贴图（含无缝负面词模板） | 1024×1024 | GPU_HEAVY |
| `normal_map_v1` | 切线空间法线贴图 | 1024×1024 | GPU_HEAVY |

两份均含 `x-comfyui.mapping / limits / outputs / dependencies / quality_rules`。

### 3. 受限批量生成
- `workflows/batch.py`：`POST /api/v1/batches` 一次最多创建
  `min(workflow.max_batch, MAX_BATCH_SIZE)=8` 个任务，超出返回 `400 BATCH_TOO_LARGE`。
- 每个条目按序号递增 seed（参数含 `seed` 时），幂等键 `{batch_id}:{index}`。
- 批次状态由任务状态聚合：`CREATED / QUEUED / RUNNING / NEEDS_REVIEW / SUCCEEDED / PARTIAL_FAILED`。
- 查询：`GET /api/v1/batches`、`GET /api/v1/batches/{batch_id}`（含 progress 计数）。

### 4. 资产标签 / 检索 / 版本比较
- 迁移新增 `asset_tags` 表（资产 × 标签，主键去重）。
- `PUT /api/v1/assets/{id}/tags`：全量替换，标签规范化（小写、`[a-z0-9_-]`、≤32 字符、单资产 ≤20 个）。
- `GET /api/v1/assets?tag=...&query=...`：按标签精确过滤、按 `logical_name` 关键字检索。
- `GET /api/v1/assets/{id}/versions/compare?from_version=&to_version=`：返回 sha256/size/尺寸/格式/
  metadata 键差异；版本不存在返回 `404 VERSION_NOT_FOUND`。
- 审核流转沿用既有 `PATCH /api/v1/assets/{id}/review`（`PENDING_REVIEW/APPROVED/REJECTED`）。

### 5. 任务 UI
- 右侧主标签新增「任务」面板（`static/tasks-ui.js` + `#right-panel-tasks`）。
- 最近 20 个任务列表、状态徽标、计划步骤详情；支持审批 / 取消 / 重试（复用既有 task API）。

### 6. 蓝图 / Widget / Gameplay 工具任务化封装
新增三个 plan 模板（全部通过 `ue_tool` 复用现有 UE 工具，不新增 C++ 工具）：
| 模板 | 步骤链 |
|---|---|
| `blueprint_setup_v1` | create_blueprint → add_component* → add_variable* → compile_blueprint → ue_save_asset |
| `widget_setup_v1` | create_widget → add_widget_node* → ue_save_asset |
| `gameplay_setup_v1` | create_gameplay_tag* / create_datatable* / create_input_action* / create_input_mapping* → add_input_mapping* |
- 单模板子项上限 12（`MAX_TEMPLATE_ITEMS`），`allow_overwrite=true` 时标记高风险需审批。
- `UnrealExecutor` 对未知 `ue_tool` 增加 asset_path 继承（取上游 `asset_path / object_path`），
  供 add_component / add_variable / compile_blueprint 等链式步骤定位目标资产。

### 测试
- `tests/test_expansion.py`：9 个用例（注册元数据、max_batch 边界、批量限流与 seed、标签与检索、
  版本比较、三模板计划链、缺参报错、模板任务落库、任务面板静态资源）。
- 全量 `pytest`：**72 passed**，无回归（旧 35 个 MCP 工具与旧 `/api/*` 未改动）。
