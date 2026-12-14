"""内置 Plan 模板：纹理生成 → 资产登记 → UE 导入/材质/保存/截图（垂直切片）。"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Callable

from observability.errors import AppError
from plans.models import PlanDocument
from plans.validator import validate_plan
from tasks.models import StepSpec

TEMPLATE_TEXTURE_TO_UE_MATERIAL_V1 = "texture_to_ue_material_v1"
TEMPLATE_BLUEPRINT_SETUP_V1 = "blueprint_setup_v1"
TEMPLATE_WIDGET_SETUP_V1 = "widget_setup_v1"
TEMPLATE_GAMEPLAY_SETUP_V1 = "gameplay_setup_v1"
TEMPLATE_BLENDER_TO_UE_V1 = "blender_optimize_to_ue_v1"

MAX_TEMPLATE_ITEMS = 12


def _step_key(seed: str, name: str) -> str:
    return hashlib.sha256(f"{seed}:{name}".encode("utf-8")).hexdigest()[:32]


def build_texture_pipeline_plan(
    *,
    workflow_id: str | None,
    parameters: dict[str, Any],
    ue_target: dict[str, Any],
    approval: dict[str, Any],
    task_seed: str,
) -> PlanDocument:
    """垂直切片：ComfyUI 生成纹理 → 资产登记 → 导入 UE → 建材质 → 保存 → 截图。"""
    content_root = str((ue_target or {}).get("content_path") or "/Game/Generated").rstrip("/")
    seed = task_seed
    steps = [
        StepSpec(
            step_type="workflow",
            resource_class="GPU_HEAVY",
            input={"workflow_id": workflow_id, "parameters": dict(parameters)},
            timeout_seconds=1800,
            max_attempts=3,
            idempotency_key=_step_key(seed, "generate"),
        ),
        StepSpec(
            step_type="asset_register",
            resource_class="CPU_IO",
            depends_on=[0],
            input={"asset_type": "TEXTURE", "source": "COMFYUI"},
            timeout_seconds=300,
            max_attempts=2,
            idempotency_key=_step_key(seed, "asset_register"),
        ),
        StepSpec(
            step_type="ue_import_texture",
            resource_class="UE_MAIN_THREAD",
            depends_on=[1],
            input={"content_path": f"{content_root}/Textures"},
            timeout_seconds=300,
            max_attempts=2,
            idempotency_key=_step_key(seed, "ue_import_texture"),
        ),
        StepSpec(
            step_type="ue_create_material",
            resource_class="UE_MAIN_THREAD",
            depends_on=[2],
            input={"content_path": f"{content_root}/Materials"},
            timeout_seconds=300,
            max_attempts=2,
            idempotency_key=_step_key(seed, "ue_create_material"),
        ),
        StepSpec(
            step_type="ue_save_asset",
            resource_class="UE_MAIN_THREAD",
            depends_on=[3],
            input={},
            timeout_seconds=300,
            max_attempts=2,
            idempotency_key=_step_key(seed, "ue_save_asset"),
        ),
        StepSpec(
            step_type="ue_capture_screenshot",
            resource_class="UE_MAIN_THREAD",
            depends_on=[4],
            input={},
            timeout_seconds=300,
            max_attempts=2,
            idempotency_key=_step_key(seed, "ue_capture_screenshot"),
        ),
    ]
    allow_overwrite = bool((approval or {}).get("allow_overwrite"))
    risk = "high" if allow_overwrite else "medium"
    plan = PlanDocument(
        goal=f"生成纹理并导入 UE 创建材质（{workflow_id or 'inline'}）",
        workflow_id=workflow_id,
        steps=steps,
        expected_outputs=[
            "staging 纹理文件",
            "资产库登记记录",
            "UE 纹理资产",
            "UE 材质资产",
            "材质编辑器截图",
        ],
        approval_requirements={"requires_manual_approval": risk == "high"},
        estimated_risk=risk,
    )
    errors = validate_plan(plan)
    if errors:
        raise AppError(422, "PLAN_INVALID", "生成的执行计划未通过校验", details={"errors": errors})
    return plan


def _ue_tool_step(
    tool: str,
    params: dict[str, Any],
    *,
    depends_on: list[int] | None,
    seed: str,
    key_name: str,
) -> StepSpec:
    return StepSpec(
        step_type="ue_tool",
        resource_class="UE_MAIN_THREAD",
        depends_on=list(depends_on or []),
        input={"tool": tool, "params": dict(params)},
        timeout_seconds=300,
        max_attempts=2,
        idempotency_key=_step_key(seed, key_name),
    )


def _finalize_plan(
    *,
    goal: str,
    steps: list[StepSpec],
    expected_outputs: list[str],
    risk: str,
) -> PlanDocument:
    plan = PlanDocument(
        goal=goal,
        steps=steps,
        expected_outputs=expected_outputs,
        approval_requirements={"requires_manual_approval": risk == "high"},
        estimated_risk=risk,
    )
    errors = validate_plan(plan)
    if errors:
        raise AppError(422, "PLAN_INVALID", "生成的执行计划未通过校验", details={"errors": errors})
    return plan


def _require_name(parameters: dict[str, Any], template: str) -> str:
    name = str(parameters.get("name") or "").strip()
    if not name:
        raise AppError(400, "VALIDATION_ERROR", f"{template} 需要参数 name")
    return name


def _list_of_dicts(parameters: dict[str, Any], key: str) -> list[dict[str, Any]]:
    raw = parameters.get(key)
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise AppError(400, "VALIDATION_ERROR", f"参数 {key} 必须是对象数组")
    if len(raw) > MAX_TEMPLATE_ITEMS:
        raise AppError(
            400,
            "VALIDATION_ERROR",
            f"参数 {key} 最多 {MAX_TEMPLATE_ITEMS} 项",
        )
    return [item for item in raw if isinstance(item, dict)]


def build_blueprint_setup_plan(
    *,
    workflow_id: str | None,
    parameters: dict[str, Any],
    ue_target: dict[str, Any],
    approval: dict[str, Any],
    task_seed: str,
) -> PlanDocument:
    """蓝图搭建：创建 → 组件 → 变量 → 编译 → 保存（全部走 ue_tool）。"""
    template = TEMPLATE_BLUEPRINT_SETUP_V1
    name = _require_name(parameters, template)
    package_path = str(
        parameters.get("path") or (ue_target or {}).get("content_path") or "/Game/Generated/Blueprints"
    ).rstrip("/")
    parent_class = str(parameters.get("parent_class") or "Actor")
    components = _list_of_dicts(parameters, "components")
    variables = _list_of_dicts(parameters, "variables")

    steps = [
        _ue_tool_step(
            "create_blueprint",
            {"name": name, "path": package_path, "parent_class": parent_class},
            depends_on=[],
            seed=task_seed,
            key_name="create_blueprint",
        )
    ]
    for index, comp in enumerate(components):
        steps.append(
            _ue_tool_step(
                "add_component",
                {
                    "component_name": comp.get("name"),
                    "component_class": comp.get("class"),
                },
                depends_on=[0],
                seed=task_seed,
                key_name=f"add_component_{index}",
            )
        )
    for index, var in enumerate(variables):
        steps.append(
            _ue_tool_step(
                "add_variable",
                {
                    "var_name": var.get("name"),
                    "var_type": var.get("type") or "bool",
                },
                depends_on=[0],
                seed=task_seed,
                key_name=f"add_variable_{index}",
            )
        )
    steps.append(
        _ue_tool_step(
            "compile_blueprint",
            {},
            depends_on=[0],
            seed=task_seed,
            key_name="compile_blueprint",
        )
    )
    if str(parameters.get("save", "true")).lower() not in {"false", "0"}:
        steps.append(
            StepSpec(
                step_type="ue_save_asset",
                resource_class="UE_MAIN_THREAD",
                depends_on=[len(steps) - 1],
                input={},
                timeout_seconds=300,
                max_attempts=2,
                idempotency_key=_step_key(task_seed, "ue_save_asset"),
            )
        )

    risk = "high" if bool((approval or {}).get("allow_overwrite")) else "medium"
    return _finalize_plan(
        goal=f"搭建蓝图 {package_path}/{name}",
        steps=steps,
        expected_outputs=["蓝图资产", "组件", "成员变量", "编译通过"],
        risk=risk,
    )


def build_widget_setup_plan(
    *,
    workflow_id: str | None,
    parameters: dict[str, Any],
    ue_target: dict[str, Any],
    approval: dict[str, Any],
    task_seed: str,
) -> PlanDocument:
    """Widget 搭建：创建 Widget Blueprint → 逐个挂节点 → 保存。"""
    template = TEMPLATE_WIDGET_SETUP_V1
    name = _require_name(parameters, template)
    package_path = str(
        parameters.get("path") or (ue_target or {}).get("content_path") or "/Game/Generated/UI"
    ).rstrip("/")
    nodes = _list_of_dicts(parameters, "nodes")

    steps = [
        _ue_tool_step(
            "create_widget",
            {"name": name, "path": package_path},
            depends_on=[],
            seed=task_seed,
            key_name="create_widget",
        )
    ]
    for index, node in enumerate(nodes):
        params = {
            "widget_class": node.get("class") or "TextBlock",
            "widget_name": node.get("name"),
        }
        if node.get("parent"):
            params["parent_name"] = node["parent"]
        # 每个节点都编译会把 Widget 蓝图编译放大成整段耗时；只在最后一个节点编译一次。
        params["compile"] = index == len(nodes) - 1
        steps.append(
            _ue_tool_step(
                "add_widget_node",
                params,
                depends_on=[0],
                seed=task_seed,
                key_name=f"add_widget_node_{index}",
            )
        )
    if str(parameters.get("save", "true")).lower() not in {"false", "0"}:
        steps.append(
            StepSpec(
                step_type="ue_save_asset",
                resource_class="UE_MAIN_THREAD",
                depends_on=[len(steps) - 1],
                input={},
                timeout_seconds=300,
                max_attempts=2,
                idempotency_key=_step_key(task_seed, "ue_save_asset"),
            )
        )

    risk = "high" if bool((approval or {}).get("allow_overwrite")) else "medium"
    return _finalize_plan(
        goal=f"搭建 Widget {package_path}/{name}",
        steps=steps,
        expected_outputs=["Widget Blueprint 资产", "控件树节点"],
        risk=risk,
    )


def build_gameplay_setup_plan(
    *,
    workflow_id: str | None,
    parameters: dict[str, Any],
    ue_target: dict[str, Any],
    approval: dict[str, Any],
    task_seed: str,
) -> PlanDocument:
    """Gameplay 配置：GameplayTag / DataTable / InputAction / InputMapping 全套封装。"""
    template = TEMPLATE_GAMEPLAY_SETUP_V1
    tags = _list_of_dicts(parameters, "tags")
    datatables = _list_of_dicts(parameters, "datatables")
    actions = _list_of_dicts(parameters, "input_actions")
    mappings = _list_of_dicts(parameters, "input_mappings")
    if not any((tags, datatables, actions, mappings)):
        raise AppError(
            400,
            "VALIDATION_ERROR",
            f"{template} 至少需要 tags/datatables/input_actions/input_mappings 之一",
        )

    tag_path = str(parameters.get("tag_path") or (ue_target or {}).get("content_path") or "/Game/Generated")
    steps: list[StepSpec] = []
    action_steps: dict[str, int] = {}
    action_paths: dict[str, str] = {}
    mapping_steps: dict[str, int] = {}
    mapping_paths: dict[str, str] = {}
    save_enabled = str(parameters.get("save", "true")).lower() not in {"false", "0"}

    def _append_save(depends_on: int, key_name: str) -> None:
        steps.append(
            StepSpec(
                step_type="ue_save_asset",
                resource_class="UE_MAIN_THREAD",
                depends_on=[depends_on],
                input={},
                timeout_seconds=300,
                max_attempts=2,
                idempotency_key=_step_key(task_seed, key_name),
            )
        )

    for index, item in enumerate(tags):
        if not item.get("name"):
            raise AppError(400, "VALIDATION_ERROR", f"tags[{index}] 缺少 name")
        steps.append(
            _ue_tool_step(
                "create_gameplay_tag",
                {"tag": item["name"]},
                depends_on=[],
                seed=task_seed,
                key_name=f"create_gameplay_tag_{index}",
            )
        )
    for index, item in enumerate(datatables):
        if not item.get("name"):
            raise AppError(400, "VALIDATION_ERROR", f"datatables[{index}] 缺少 name")
        steps.append(
            _ue_tool_step(
                "create_datatable",
                {
                    "name": item["name"],
                    "path": str(item.get("path") or f"{tag_path}/Data"),
                    "row_struct": str(item.get("row_struct") or "TableRowBase"),
                },
                depends_on=[],
                seed=task_seed,
                key_name=f"create_datatable_{index}",
            )
        )
        if save_enabled:
            _append_save(len(steps) - 1, f"save_datatable_{index}")
    for index, item in enumerate(actions):
        if not item.get("name"):
            raise AppError(400, "VALIDATION_ERROR", f"input_actions[{index}] 缺少 name")
        action_steps[item["name"]] = len(steps)
        action_path = str(item.get("path") or f"{tag_path}/Input").rstrip("/")
        action_paths[item["name"]] = f"{action_path}/{item['name']}"
        steps.append(
            _ue_tool_step(
                "create_input_action",
                {
                    "name": item["name"],
                    "path": action_path,
                    "value_type": str(item.get("value_type") or "Boolean"),
                },
                depends_on=[],
                seed=task_seed,
                key_name=f"create_input_action_{index}",
            )
        )
        if save_enabled:
            _append_save(len(steps) - 1, f"save_input_action_{index}")
    for index, item in enumerate(mappings):
        if not item.get("name"):
            raise AppError(400, "VALIDATION_ERROR", f"input_mappings[{index}] 缺少 name")
        mapping_steps[item["name"]] = len(steps)
        mapping_path = str(item.get("path") or f"{tag_path}/Input").rstrip("/")
        mapping_paths[item["name"]] = f"{mapping_path}/{item['name']}"
        steps.append(
            _ue_tool_step(
                "create_input_mapping",
                {
                    "name": item["name"],
                    "path": mapping_path,
                },
                depends_on=[],
                seed=task_seed,
                key_name=f"create_input_mapping_{index}",
            )
        )
        if save_enabled:
            _append_save(len(steps) - 1, f"save_input_mapping_{index}")

    for index, item in enumerate(mappings):
        bindings = item.get("bindings") or []
        if not isinstance(bindings, list) or len(bindings) > MAX_TEMPLATE_ITEMS:
            raise AppError(400, "VALIDATION_ERROR", f"input_mappings[{index}].bindings 非法")
        for bind_index, binding in enumerate(bindings):
            if not isinstance(binding, dict):
                continue
            action_name = str(binding.get("action") or "").strip()
            key = str(binding.get("key") or "").strip()
            if action_name not in action_steps or not key:
                raise AppError(
                    400,
                    "VALIDATION_ERROR",
                    f"input_mappings[{index}].bindings[{bind_index}] 需要合法 action 与 key",
                )
            steps.append(
                _ue_tool_step(
                    "add_input_mapping",
                    {
                        "key": key,
                        "mapping_context_path": mapping_paths[item["name"]],
                        "action_path": action_paths[action_name],
                    },
                    depends_on=[mapping_steps[item["name"]], action_steps[action_name]],
                    seed=task_seed,
                    key_name=f"add_input_mapping_{index}_{bind_index}",
                )
            )
            if save_enabled:
                _append_save(len(steps) - 1, f"save_input_mapping_binding_{index}_{bind_index}")

    risk = "high" if bool((approval or {}).get("allow_overwrite")) else "medium"
    return _finalize_plan(
        goal="配置 Gameplay 资产（Tag / DataTable / Input）",
        steps=steps,
        expected_outputs=["GameplayTag", "DataTable", "InputAction", "InputMapping"],
        risk=risk,
    )


def build_blender_to_ue_plan(
    *,
    workflow_id: str | None,
    parameters: dict[str, Any],
    ue_target: dict[str, Any],
    approval: dict[str, Any],
    task_seed: str,
) -> PlanDocument:
    """Blender 减面/LOD → 资产登记 → 导入 UE → 保存 → 截图。"""
    params = dict(parameters or {})
    source_path = str(params.get("source_path") or "").strip()
    if not source_path:
        raise AppError(
            400,
            "VALIDATION_ERROR",
            "blender 计划需要 parameters.source_path（待处理的模型文件）",
        )

    content_root = str((ue_target or {}).get("content_path") or "/Game/Generated").rstrip("/")
    tri_budget = params.get("tri_budget") or [8000, 3000, 1200]
    export_format = str(params.get("export_format") or "FBX")
    seed = task_seed

    steps = [
        StepSpec(
            step_type="blender_lod",
            resource_class="BLENDER",
            input={
                "source_path": source_path,
                "tri_budget": tri_budget,
                "export": {"format": export_format, "ue_preset": True},
            },
            timeout_seconds=1800,
            max_attempts=2,
            idempotency_key=_step_key(seed, "blender_lod"),
        ),
        StepSpec(
            step_type="asset_register",
            resource_class="CPU_IO",
            depends_on=[0],
            input={"asset_type": "MODEL", "source": "BLENDER"},
            timeout_seconds=300,
            max_attempts=2,
            idempotency_key=_step_key(seed, "asset_register"),
        ),
        StepSpec(
            step_type="ue_tool",
            resource_class="UE_MAIN_THREAD",
            depends_on=[1],
            input={
                "tool": "import_model",
                "params": {"content_path": f"{content_root}/Models"},
            },
            timeout_seconds=300,
            max_attempts=2,
            idempotency_key=_step_key(seed, "ue_import_model"),
        ),
        StepSpec(
            step_type="ue_save_asset",
            resource_class="UE_MAIN_THREAD",
            depends_on=[2],
            input={},
            timeout_seconds=300,
            max_attempts=2,
            idempotency_key=_step_key(seed, "ue_save_asset"),
        ),
        StepSpec(
            step_type="ue_capture_screenshot",
            resource_class="UE_MAIN_THREAD",
            depends_on=[3],
            input={},
            timeout_seconds=300,
            max_attempts=2,
            idempotency_key=_step_key(seed, "ue_capture_screenshot"),
        ),
    ]
    allow_overwrite = bool((approval or {}).get("allow_overwrite"))
    risk = "high" if allow_overwrite else "medium"
    return _finalize_plan(
        goal=f"Blender 减面/LOD 并导入 UE（{Path(source_path).name}）",
        steps=steps,
        expected_outputs=[
            "LOD0..N 模型文件",
            "资产库 MODEL 记录",
            "UE StaticMesh 资产",
            "编辑器截图",
        ],
        risk=risk,
    )


PLAN_TEMPLATES: dict[str, Callable[..., PlanDocument]] = {
    TEMPLATE_TEXTURE_TO_UE_MATERIAL_V1: build_texture_pipeline_plan,
    TEMPLATE_BLUEPRINT_SETUP_V1: build_blueprint_setup_plan,
    TEMPLATE_WIDGET_SETUP_V1: build_widget_setup_plan,
    TEMPLATE_GAMEPLAY_SETUP_V1: build_gameplay_setup_plan,
    TEMPLATE_BLENDER_TO_UE_V1: build_blender_to_ue_plan,
}


def build_plan(
    *,
    template: str,
    workflow_id: str | None,
    parameters: dict[str, Any],
    ue_target: dict[str, Any],
    approval: dict[str, Any],
    task_seed: str,
) -> PlanDocument:
    """按模板名生成并校验计划；模板不存在或校验失败时抛出 AppError。"""
    builder = PLAN_TEMPLATES.get(template)
    if builder is None:
        raise AppError(
            400,
            "PLAN_TEMPLATE_NOT_FOUND",
            f"未知计划模板: {template}",
            details={"available": sorted(PLAN_TEMPLATES)},
        )
    return builder(
        workflow_id=workflow_id,
        parameters=parameters,
        ue_target=ue_target,
        approval=approval,
        task_seed=task_seed,
    )
