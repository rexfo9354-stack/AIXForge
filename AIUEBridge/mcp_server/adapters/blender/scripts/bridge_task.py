"""Blender 内运行的任务入口（由 client.py 以子进程方式调用）。

调用形式：
    blender --background --factory-startup --python bridge_task.py -- <task.json>

约定：
- 只做 bpy 调用，所有参数校验/命名/预算决策委托给 adapters.blender.contract。
- 结果统一写入 `<workdir>/result.json`，形状与 ComfyUI 产物保持一致，
  以便下游 asset_register / ue_import_model 零改动复用。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------- 契约加载
def _load_contract():
    """把 mcp_server 根目录加入 sys.path 后导入纯契约层。"""
    root = Path(__file__).resolve().parents[3]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from adapters.blender import contract  # noqa: PLC0415 - 运行时按路径导入

    return contract


# ---------------------------------------------------------------------- 进度
_CURRENT_WORKDIR: Path | None = None


def _write_progress(percent: float, stage: str, message: str = "") -> None:
    """把阶段进度写入 workdir/progress.json；进度写入失败不影响任务。"""
    workdir = _CURRENT_WORKDIR
    if workdir is None:
        return
    try:
        payload = {
            "percent": max(0.0, min(100.0, float(percent))),
            "stage": stage,
            "message": message,
            "updated_at": time.time(),
        }
        (workdir / "progress.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
    except OSError:
        pass


# ---------------------------------------------------------------------- 场景工具
def _reset_scene() -> None:
    import bpy  # noqa: PLC0415

    bpy.ops.wm.read_factory_settings(use_empty=True)


def _import_scene(path: str) -> None:
    import bpy  # noqa: PLC0415

    suffix = Path(path).suffix.lower()
    if suffix in {".glb", ".gltf"}:
        bpy.ops.import_scene.gltf(filepath=path)
    elif suffix == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    elif suffix == ".obj":
        bpy.ops.wm.obj_import(filepath=path)
    else:
        raise ValueError(f"不支持的模型格式: {suffix}")
    _write_progress(30, "imported", f"已导入 {Path(path).name}")


def _mesh_objects() -> list[Any]:
    import bpy  # noqa: PLC0415

    return [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]


def _requires_source(params: dict[str, Any]) -> str:
    source = params.get("source_path")
    if not isinstance(source, str) or not source:
        raise ValueError("缺少 source_path")
    if not Path(source).is_file():
        raise FileNotFoundError(f"源文件不存在: {source}")
    return source


def _triangles(obj: Any) -> int:
    import bpy  # noqa: PLC0415

    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        mesh.calc_loop_triangles()
        return len(mesh.loop_triangles)
    finally:
        evaluated.to_mesh_clear()


def _stats(obj: Any) -> dict[str, Any]:
    dims = [round(float(value), 4) for value in obj.dimensions]
    return {
        "triangles": _triangles(obj),
        "vertices": len(obj.data.vertices),
        "uv_layers": len(obj.data.uv_layers),
        "material_slots": len(obj.material_slots),
        "bbox_m": dims,
    }


def _select_only(obj: Any) -> None:
    import bpy  # noqa: PLC0415

    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def _export(obj: Any, target: Path, fmt: str, contract: Any) -> None:
    import bpy  # noqa: PLC0415

    _select_only(obj)
    _write_progress(70, "exporting", f"正在导出 {target.name}")
    ext = contract.EXPORT_FORMATS.get(fmt)
    if ext == "fbx":
        bpy.ops.export_scene.fbx(
            filepath=str(target), use_selection=True, **contract.ue_fbx_kwargs()
        )
    elif ext == "glb":
        bpy.ops.export_scene.gltf(filepath=str(target), use_selection=True)
    elif ext == "obj":
        bpy.ops.wm.obj_export(filepath=str(target), export_selected_objects=True)
    else:
        raise ValueError(f"不支持的导出格式: {fmt}")


# ---------------------------------------------------------------------- handlers
def handle_import(payload: dict[str, Any], contract: Any) -> dict[str, Any]:
    params = payload.get("params") or {}
    source = _requires_source(params)
    _reset_scene()
    _import_scene(source)
    meshes = _mesh_objects()
    if not meshes:
        raise ValueError("导入后没有任何网格对象")
    stats = _stats(meshes[0])
    workdir = Path(payload["workdir"])
    report = contract.ensure_inside(workdir, workdir / "import_report.json")
    report.write_text(
        json.dumps(
            {"source": source, "object_count": len(meshes), "stats": stats},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    outputs = [
        {
            "kind": "REPORT",
            "filename": report.name,
            "stored_path": str(report),
            "format": "JSON",
            "stats": stats,
        }
    ]
    if bool(params.get("save_blend")):
        outputs.extend(_save_scene(payload, contract, source, meshes, stats))
    return _result(payload, contract, outputs, source=source)


def _save_scene(
    payload: dict[str, Any],
    contract: Any,
    source: str,
    meshes: list[Any],
    stats: dict[str, Any],
) -> list[dict[str, Any]]:
    """把当前导入场景保存为 `.blend`，供前端一键打开。"""
    import bpy  # noqa: PLC0415
    from mathutils import Vector  # noqa: PLC0415

    params = payload.get("params") or {}
    scene_name = str(params.get("scene_name") or Path(source).stem).strip()
    workdir = Path(payload["workdir"])
    target = contract.ensure_inside(
        workdir, workdir / contract.scene_filename(scene_name)
    )

    scene = bpy.context.scene
    scene.name = scene_name[:63] or "AIUEBridge Scene"
    bpy.ops.object.select_all(action="DESELECT")
    for obj in meshes:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]

    center = Vector((0.0, 0.0, 0.0))
    for obj in meshes:
        center += obj.location
    center /= len(meshes)
    radius = max(float(max(obj.dimensions)) for obj in meshes)
    scene.cursor.location = center
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type != "VIEW_3D":
                continue
            space = area.spaces.active
            if hasattr(space, "shading"):
                space.shading.type = "MATERIAL"
            region = space.region_3d
            region.view_location = center
            region.view_distance = max(radius * 1.2, 1.0)
            region.view_perspective = "PERSP"
    _write_progress(60, "saving", f"正在保存 Blender 场景 {target.name}")
    bpy.ops.wm.save_as_mainfile(filepath=str(target), compress=True)
    return [
        {
            "kind": "SCENE",
            "filename": target.name,
            "stored_path": str(target),
            "format": "BLEND",
            "stats": stats,
        }
    ]


def handle_uv(payload: dict[str, Any], contract: Any) -> dict[str, Any]:
    import bpy  # noqa: PLC0415

    params = payload.get("params") or {}
    source = _requires_source(params)
    _reset_scene()
    _import_scene(source)
    for obj in _mesh_objects():
        _select_only(obj)
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(
            angle_limit=float(params.get("angle_limit", 66.0)),
            island_margin=float(params.get("margin", 0.02)),
        )
        bpy.ops.object.mode_set(mode="OBJECT")
    outputs = _export_all(payload, contract, source, "UV")
    return _result(payload, contract, outputs, source=source)


def handle_lod(payload: dict[str, Any], contract: Any) -> dict[str, Any]:
    import bpy  # noqa: PLC0415

    params = payload.get("params") or {}
    source = _requires_source(params)
    targets = params.get("targets") if isinstance(params.get("targets"), dict) else {}
    budgets = contract.resolve_tri_budget(
        targets.get("tri_budget", params.get("tri_budget"))
    )

    export_cfg = params.get("export") if isinstance(params.get("export"), dict) else {}
    fmt = str(export_cfg.get("format", "FBX")).lower()
    naming = str(export_cfg.get("naming") or "{name}_LOD{level}")

    _reset_scene()
    _import_scene(source)
    meshes = _mesh_objects()
    if not meshes:
        raise ValueError("导入后没有任何网格对象")
    base_obj = meshes[0]
    base_name = Path(source).stem
    current = max(_triangles(base_obj), 1)

    workdir = Path(payload["workdir"])
    outputs: list[dict[str, Any]] = []
    for level, budget in enumerate(budgets):
        clone = base_obj.copy()
        clone.data = base_obj.data.copy()
        bpy.context.collection.objects.link(clone)
        clone.name = naming.format(name=base_name, level=level)

        modifier = clone.modifiers.new(name="LOD_Decimate", type="DECIMATE")
        modifier.ratio = min(1.0, float(budget) / float(current))
        modifier.use_collapse_triangulate = True
        _select_only(clone)
        bpy.ops.object.modifier_apply(modifier=modifier.name)

        filename = contract.lod_filename(base_name, level, fmt)
        target = contract.ensure_inside(workdir, workdir / filename)
        _export(clone, target, fmt, contract)
        outputs.append(
            {
                "kind": "MODEL",
                "filename": filename,
                "stored_path": str(target),
                "format": fmt.upper(),
                "lod_level": level,
                "stats": _stats(clone),
            }
        )
    return _result(payload, contract, outputs, source=source)


def handle_optimize(payload: dict[str, Any], contract: Any) -> dict[str, Any]:
    import bmesh  # noqa: PLC0415
    import bpy  # noqa: PLC0415

    params = payload.get("params") or {}
    source = _requires_source(params)
    merge_distance = float(params.get("merge_distance", 0.0001))
    _reset_scene()
    _import_scene(source)
    for obj in _mesh_objects():
        _select_only(obj)
        mesh = bmesh.new()
        mesh.from_mesh(obj.data)
        bmesh.ops.remove_doubles(mesh, verts=mesh.verts, dist=merge_distance)
        bmesh.ops.recalc_face_normals(mesh, faces=mesh.faces)
        mesh.to_mesh(obj.data)
        mesh.free()
    outputs = _export_all(payload, contract, source, "OPTIMIZED")
    return _result(payload, contract, outputs, source=source)


def handle_preview(payload: dict[str, Any], contract: Any) -> dict[str, Any]:
    import bpy  # noqa: PLC0415
    from mathutils import Vector  # noqa: PLC0415

    params = payload.get("params") or {}
    source = _requires_source(params)
    resolution = int(params.get("resolution", 960))
    _reset_scene()
    _import_scene(source)
    meshes = _mesh_objects()
    if not meshes:
        raise ValueError("导入后没有任何网格对象")
    obj = meshes[0]

    scene = bpy.context.scene
    for engine in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "CYCLES"):
        try:
            scene.render.engine = engine
            break
        except TypeError:
            continue
    scene.render.resolution_x = resolution
    scene.render.resolution_y = int(resolution * 0.75)
    scene.render.film_transparent = False

    center = obj.location + Vector((0, 0, float(obj.dimensions.z) / 2))
    radius = max(float(max(obj.dimensions)) * 2.6, 1.0)
    camera_data = bpy.data.cameras.new("PreviewCam")
    camera = bpy.data.objects.new("PreviewCam", camera_data)
    bpy.context.collection.objects.link(camera)
    camera.location = center + Vector((radius, -radius, radius * 0.45))
    direction = center - camera.location
    camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    scene.camera = camera

    light_data = bpy.data.lights.new("PreviewKey", type="AREA")
    light_data.energy = 600.0
    light = bpy.data.objects.new("PreviewKey", light_data)
    light.location = center + Vector((radius, -radius, radius * 1.5))
    bpy.context.collection.objects.link(light)

    workdir = Path(payload["workdir"])
    target = contract.ensure_inside(workdir, workdir / "preview.png")
    scene.render.filepath = str(target)
    _write_progress(60, "rendering", "正在渲染预览")
    bpy.ops.render.render(write_still=True)

    outputs = [
        {
            "kind": "PREVIEW",
            "filename": target.name,
            "stored_path": str(target),
            "format": "PNG",
            "width": scene.render.resolution_x,
            "height": scene.render.resolution_y,
            "engine": scene.render.engine,
        }
    ]
    return _result(payload, contract, outputs, source=source)


def handle_export(payload: dict[str, Any], contract: Any) -> dict[str, Any]:
    params = payload.get("params") or {}
    source = _requires_source(params)
    _reset_scene()
    _import_scene(source)
    outputs = _export_all(payload, contract, source, "MODEL")
    return _result(payload, contract, outputs, source=source)


# ---------------------------------------------------------------------- 公共
def _export_all(
    payload: dict[str, Any], contract: Any, source: str, kind: str
) -> list[dict[str, Any]]:
    params = payload.get("params") or {}
    export_cfg = params.get("export") if isinstance(params.get("export"), dict) else {}
    fmt = str(export_cfg.get("format", "FBX")).lower()
    workdir = Path(payload["workdir"])
    outputs: list[dict[str, Any]] = []
    for index, obj in enumerate(_mesh_objects()):
        filename = contract.lod_filename(
            f"{Path(source).stem}_{index}" if index else Path(source).stem, 0, fmt
        ).replace("_LOD0", "")
        target = contract.ensure_inside(workdir, workdir / filename)
        _export(obj, target, fmt, contract)
        outputs.append(
            {
                "kind": kind,
                "filename": filename,
                "stored_path": str(target),
                "format": fmt.upper(),
                "stats": _stats(obj),
            }
        )
    if not outputs:
        raise ValueError("没有可导出的网格对象")
    return outputs


def _result(
    payload: dict[str, Any],
    contract: Any,
    outputs: list[dict[str, Any]],
    *,
    source: str | None = None,
    started: float | None = None,
) -> dict[str, Any]:
    import bpy  # noqa: PLC0415

    engine = {
        "blender_version": ".".join(str(part) for part in bpy.app.version),
        "python": sys.version.split()[0],
        "duration_seconds": round(time.monotonic() - started, 3) if started else None,
    }
    return contract.build_manifest(
        op=payload["op"],
        task_id=payload.get("task_id"),
        outputs=outputs,
        engine=engine,
        source=source,
    )


HANDLERS = {
    "import": handle_import,
    "uv": handle_uv,
    "lod": handle_lod,
    "optimize": handle_optimize,
    "preview": handle_preview,
    "export": handle_export,
}


def main() -> int:
    started = time.monotonic()
    if "--" not in sys.argv:
        print("缺少任务参数：-- <task.json>", file=sys.stderr)
        return 2
    task_file = Path(sys.argv[sys.argv.index("--") + 1])
    payload = json.loads(task_file.read_text(encoding="utf-8"))
    contract = _load_contract()

    workdir = Path(payload["workdir"])
    workdir.mkdir(parents=True, exist_ok=True)

    global _CURRENT_WORKDIR
    _CURRENT_WORKDIR = workdir
    op = payload.get("op")
    _write_progress(5, "starting", f"准备执行 {op}")

    handler = HANDLERS.get(str(payload.get("op")))
    if handler is None:
        print(f"不支持的 op: {payload.get('op')}", file=sys.stderr)
        return 2

    result = handler(payload, contract)
    _write_progress(95, "finalizing", "正在整理产物")
    result["engine"]["duration_seconds"] = round(time.monotonic() - started, 3)
    (workdir / "result.json").write_text(
        json.dumps(result, ensure_ascii=False), encoding="utf-8"
    )
    _write_progress(100, "completed", "完成")
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
