"""Blender 实时会话插件（单文件、可独立安装）。

架构：
- 后台线程跑 TCP 服务器（只监听回环地址），不碰 bpy
- 所有 bpy 操作通过 queue + `bpy.app.timers` 回到主线程执行
- 每条指令一行 UTF-8 JSON，响应同格式

安装：
  Edit > Preferences > Add-ons > Install from Disk… > 选择本目录
  （或在 4.2+ 扩展仓库中把本目录打成 zip 安装）
"""

from __future__ import annotations

bl_info = {
    "name": "AIUEBridge Live Bridge",
    "author": "AIUEBridge",
    "version": (1, 0, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > AIUEBridge",
    "description": "把当前 Blender 会话暴露为本地实时工具（仅 127.0.0.1，供 AIUEBridge / MCP 调用）",
    "category": "System",
}

import contextlib
import hmac
import io
import json
import math
import os
import queue
import re
import secrets
import socketserver
import threading
import time
import traceback
from pathlib import Path
from typing import Any

try:  # Blender 之外（单元测试/平台 Python）导入时允许缺失
    import bpy
except ImportError:  # pragma: no cover - 仅在非 Blender 环境命中
    bpy = None  # type: ignore[assignment]

# 扩展安装时模块名是 bl_ext.<repo>.live_addon，传统单文件是 blender_live_addon，
# 目录插件是 live_addon —— 三者都必须用「完整模块名」作为 AddonPreferences 的 bl_idname。
ADDON_ID = __package__ or __name__
ADDON_VERSION = "1.0.0"
PROTOCOL_VERSION = 1
DEFAULT_PORT = 9877
DEFAULT_HOST = "127.0.0.1"
MAX_LINE_BYTES = 1024 * 1024
MAX_RESPONSE_CHARS = 200_000
MAX_STRING = 240
_WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:")

_OP_TIMEOUTS: dict[str, float] = {
    "ping": 10.0,
    "scene_info": 60.0,
    "object_info": 30.0,
    "exec_python": 300.0,
    "apply": 60.0,
}
_APPLY_TIMEOUTS: dict[str, float] = {
    "render_preview": 900.0,
    "export_scene": 900.0,
    "import_file": 900.0,
    "save_blend": 300.0,
    "create_object": 120.0,
    "delete_object": 120.0,
    "duplicate_object": 120.0,
}

_APPLY_HANDLERS: dict[str, Any] = {}


def _log(message: str) -> None:
    print(f"[AIUEBridgeLive] {message}")


class LiveError(Exception):
    """Blender 侧可分类错误。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------------------------------------------------------------- 纯工具函数
def _is_loopback(address: str) -> bool:
    host = str(address or "")
    return host in {"127.0.0.1", "::1", "localhost"} or host.startswith("::ffff:127.")


def _check_token(expected: str, provided: Any) -> bool:
    if not expected:
        return True
    return hmac.compare_digest(str(provided or ""), str(expected))


def _safe_join(root: str | Path, name: str, *, default: str = "") -> Path:
    """把相对文件名限制在 root 内，防目录穿越。"""
    text = str(name or default or "").strip()
    if not text:
        raise LiveError("LIVE_OUTPUT_PATH_INVALID", "文件名不能为空")
    if len(text) > MAX_STRING:
        raise LiveError("LIVE_OUTPUT_PATH_INVALID", "文件名过长")
    if _WINDOWS_DRIVE.match(text) or text.startswith(("/", "\\")):
        raise LiveError("LIVE_OUTPUT_PATH_INVALID", "必须是相对路径（不允许盘符或绝对路径）")
    parts = [part for part in re.split(r"[\\/]+", text) if part]
    if not parts or any(part in {".", ".."} for part in parts):
        raise LiveError("LIVE_OUTPUT_PATH_INVALID", "文件名不能包含 . 或 ..")
    root_path = Path(root).expanduser().resolve()
    target = (root_path / Path(*parts)).resolve()
    if target != root_path and root_path not in target.parents:
        raise LiveError("LIVE_OUTPUT_PATH_INVALID", f"输出路径越界: {text}")
    return target


def _parse_color(value: Any) -> tuple[float, float, float]:
    if isinstance(value, str):
        text = value.strip().lstrip("#")
        if len(text) != 6:
            raise LiveError("LIVE_PARAM_INVALID", f"颜色格式非法: {value!r}")
        try:
            return tuple(int(text[index : index + 2], 16) / 255.0 for index in (0, 2, 4))  # type: ignore[return-value]
        except ValueError as exc:
            raise LiveError("LIVE_PARAM_INVALID", f"颜色格式非法: {value!r}") from exc
    if isinstance(value, (list, tuple)) and len(value) in (3, 4):
        try:
            return tuple(max(0.0, min(1.0, float(item))) for item in value[:3])  # type: ignore[return-value]
        except (TypeError, ValueError) as exc:
            raise LiveError("LIVE_PARAM_INVALID", f"颜色格式非法: {value!r}") from exc
    raise LiveError("LIVE_PARAM_INVALID", f"颜色格式非法: {value!r}")


def _jsonable(value: Any, depth: int = 0) -> Any:
    """把 bpy 的 Vector/Color/矩阵等转成 JSON 可编码结构。"""
    if depth > 6:
        return str(value)[:200]
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if math.isfinite(value):
            return round(value, 6)
        return str(value)
    if isinstance(value, (list, tuple)):
        return [_jsonable(item, depth + 1) for item in value[:1000]]
    if isinstance(value, dict):
        return {str(key): _jsonable(item, depth + 1) for key, item in list(value.items())[:200]}
    for attr in ("to_list", "to_tuple"):
        method = getattr(value, attr, None)
        if callable(method):
            try:
                return _jsonable(method(), depth + 1)
            except Exception:  # noqa: BLE001 - 转换失败就退化为字符串
                break
    return str(value)[:200]


# ---------------------------------------------------------------------- 任务队列
class LiveState:
    """跨线程状态：socket 线程只入队，主线程定时器消费。"""

    def __init__(self) -> None:
        self.server: Any = None
        self.thread: threading.Thread | None = None
        self.queue: queue.Queue = queue.Queue(maxsize=64)
        self.started_at: float = 0.0
        self.requests: int = 0
        self.last_error: str = ""
        self.token: str = ""
        self.allow_exec: bool = False
        self.output_root: str = ""
        self.host: str = DEFAULT_HOST
        self.port: int = DEFAULT_PORT
        self._counter_lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self.server is not None

    def next_request_id(self) -> int:
        with self._counter_lock:
            self.requests += 1
            return self.requests

    def call(self, op: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        done = threading.Event()
        box: dict[str, Any] = {}
        try:
            self.queue.put((op, params, done, box), timeout=2.0)
        except queue.Full as exc:
            raise LiveError("LIVE_BUSY", "Blender 指令队列已满，请稍后重试") from exc
        if not done.wait(timeout):
            raise LiveError(
                "LIVE_TIMEOUT",
                f"Blender 主线程 {timeout:g}s 内未完成（可能在渲染或弹窗）",
            )
        error = box.get("error")
        if error is not None:
            raise error
        result = box.get("result")
        return result if isinstance(result, dict) else {"value": _jsonable(result)}


_STATE = LiveState()


def _pump() -> float:
    """主线程定时器：执行排队的 bpy 操作。返回间隔即自动重复注册。"""
    state = _STATE
    while True:
        try:
            op, params, done, box = state.queue.get_nowait()
        except queue.Empty:
            break
        try:
            box["result"] = _dispatch(op, params)
        except LiveError as exc:
            box["error"] = exc
        except Exception as exc:  # noqa: BLE001 - 不能让单个指令拖垮定时器
            state.last_error = f"{type(exc).__name__}: {exc}"
            _log("指令执行异常:\n" + traceback.format_exc(limit=4))
            box["error"] = LiveError("LIVE_INTERNAL_ERROR", state.last_error)
        finally:
            done.set()
    return 0.03


def _dispatch(op: str, params: dict[str, Any]) -> dict[str, Any]:
    name = str(op or "").strip().lower()
    values = params if isinstance(params, dict) else {}
    if name == "ping":
        return _op_ping()
    if name == "scene_info":
        return _op_scene_info(values)
    if name == "object_info":
        return _op_object_info(values)
    if name == "apply":
        sub = str(values.get("op") or "").strip().lower()
        handler = _APPLY_HANDLERS.get(sub)
        if handler is None:
            raise LiveError("LIVE_INVALID_OP", f"不支持的写操作: {sub!r}")
        payload = values.get("params") if isinstance(values.get("params"), dict) else {}
        result = handler(payload)
        result.setdefault("op", sub)
        result.setdefault("message", f"{sub} 完成")
        return result
    if name == "exec_python":
        return _op_exec_python(values)
    raise LiveError("LIVE_INVALID_OP", f"不支持的实时 op: {name!r}")


# ---------------------------------------------------------------------- 服务器
class _LiveServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 8

    def __init__(self, address: tuple[str, int], state: LiveState) -> None:
        self.state = state
        super().__init__(address, _LiveHandler)

    def verify_request(self, request: Any, client_address: Any) -> bool:
        # 只接受本机回环连接，避免同局域网其他机器直接操作场景
        return _is_loopback(client_address[0])


class _LiveHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        state: LiveState = getattr(self.server, "state", _STATE)
        while True:
            raw = self.rfile.readline(MAX_LINE_BYTES + 1)
            if not raw:
                return
            if len(raw) > MAX_LINE_BYTES:
                self._send(
                    {
                        "ok": False,
                        "error": {
                            "code": "LIVE_REQUEST_TOO_LARGE",
                            "message": "请求超过 1MB 上限",
                        },
                    }
                )
                return
            if not raw.strip():
                continue
            try:
                request = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._send(
                    {
                        "ok": False,
                        "error": {
                            "code": "LIVE_PROTOCOL_ERROR",
                            "message": f"请求不是合法 JSON: {exc}",
                        },
                    }
                )
                continue
            if not isinstance(request, dict):
                self._send(
                    {
                        "ok": False,
                        "error": {
                            "code": "LIVE_PROTOCOL_ERROR",
                            "message": "请求必须是 JSON 对象",
                        },
                    }
                )
                continue

            request_id = request.get("id")
            if not _check_token(state.token, request.get("token")):
                self._send(
                    {
                        "id": request_id,
                        "ok": False,
                        "error": {
                            "code": "LIVE_AUTH_FAILED",
                            "message": "访问令牌不正确",
                        },
                    }
                )
                return

            op = str(request.get("op") or "").strip().lower()
            params = request.get("params") if isinstance(request.get("params"), dict) else {}
            request_id = state.next_request_id()
            timeout = _OP_TIMEOUTS.get(op, 60.0)
            if op == "apply":
                timeout = _APPLY_TIMEOUTS.get(str(params.get("op") or "").lower(), timeout)

            try:
                result = state.call(op, params, timeout)
                self._send({"id": request_id, "ok": True, "result": result})
            except LiveError as exc:
                self._send(
                    {
                        "id": request_id,
                        "ok": False,
                        "error": {"code": exc.code, "message": exc.message},
                    }
                )
            except Exception as exc:  # noqa: BLE001 - 传输层兜底
                state.last_error = f"{type(exc).__name__}: {exc}"
                self._send(
                    {
                        "id": request_id,
                        "ok": False,
                        "error": {
                            "code": "LIVE_INTERNAL_ERROR",
                            "message": state.last_error,
                        },
                    }
                )

    def _send(self, payload: dict[str, Any]) -> None:
        try:
            data = json.dumps(payload, ensure_ascii=False, default=str)
            self.wfile.write(data.encode("utf-8") + b"\n")
            self.wfile.flush()
        except (OSError, ValueError):
            pass


def start_server(
    *,
    port: int = DEFAULT_PORT,
    token: str = "",
    allow_exec: bool = False,
    output_root: str = "",
) -> dict[str, Any]:
    state = _STATE
    if state.running:
        return server_status()
    state.token = str(token or "")
    state.allow_exec = bool(allow_exec)
    state.output_root = str(output_root or "")
    server = _LiveServer((DEFAULT_HOST, int(port)), state)
    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.2},
        name="AIUEBridgeLiveBridge",
        daemon=True,
    )
    thread.start()
    state.server = server
    state.thread = thread
    state.started_at = time.monotonic()
    state.host = DEFAULT_HOST
    state.port = int(port)
    _log(f"实时桥已启动 {state.host}:{state.port}（仅回环地址）")
    return server_status()


def stop_server() -> dict[str, Any]:
    state = _STATE
    server = state.server
    state.server = None
    state.thread = None
    state.started_at = 0.0
    if server is not None:
        try:
            server.shutdown()
            server.server_close()
        except Exception:  # noqa: BLE001 - 关闭失败不应阻塞卸载
            pass
        _log("实时桥已停止")
    return {"running": False}


def server_status() -> dict[str, Any]:
    state = _STATE
    return {
        "running": state.running,
        "host": state.host,
        "port": state.port,
        "uptime_seconds": round(time.monotonic() - state.started_at, 1) if state.running else 0,
        "requests": state.requests,
        "last_error": state.last_error,
        "allow_exec": state.allow_exec,
        "token_required": bool(state.token),
        "output_root": state.output_root,
    }


# ---------------------------------------------------------------------- bpy 侧实现
if bpy is not None:  # pragma: no cover - 仅在 Blender 内执行

    def _prefs():
        """找到本插件的偏好实例。

        兼容三种安装方式：扩展（bl_ext.*）、传统单文件、目录插件；
        键名对不上时再按偏好类名兜底扫描，避免「偏好不可用」。
        """
        try:
            addons = bpy.context.preferences.addons
        except Exception:  # noqa: BLE001 - 扩展加载早期 preferences 可能不可用
            return None
        candidates = [ADDON_ID]
        leaf = ADDON_ID.rsplit(".", 1)[-1]
        if leaf not in candidates:
            candidates.append(leaf)
        for name in candidates:
            addon = addons.get(name)
            prefs = getattr(addon, "preferences", None) if addon is not None else None
            if prefs is not None:
                return prefs
        for addon in addons.values():
            prefs = getattr(addon, "preferences", None)
            if prefs is not None and type(prefs).__name__ == "AIUEBridgeLivePreferences":
                return prefs
        return None

    def _output_root() -> Path:
        prefs = _prefs()
        raw = str(getattr(prefs, "output_root", "") or "").strip()
        if not raw:
            raw = str(Path.home() / "AIUEBridge" / "BlenderLive")
        root = Path(bpy.path.abspath(raw)).expanduser()
        root.mkdir(parents=True, exist_ok=True)
        return root

    def _effective_root() -> Path:
        """优先使用启动时快照的输出目录，避免运行中改偏好导致路径漂移。"""
        raw = str(_STATE.output_root or "").strip()
        if not raw:
            return _output_root()
        root = Path(bpy.path.abspath(raw)).expanduser()
        root.mkdir(parents=True, exist_ok=True)
        return root

    def _obj(name: str):
        obj = bpy.data.objects.get(str(name))
        if obj is None:
            raise LiveError("LIVE_OBJECT_NOT_FOUND", f"场景中找不到对象: {name}")
        return obj

    def _scene():
        return bpy.context.scene

    def _view_layer():
        return bpy.context.view_layer

    def _object_summary(obj: Any, include_materials: bool) -> dict[str, Any]:
        item: dict[str, Any] = {
            "name": obj.name,
            "type": obj.type,
            "location": _jsonable(tuple(obj.location)),
            "rotation_deg": [round(math.degrees(value), 2) for value in obj.rotation_euler],
            "scale": _jsonable(tuple(obj.scale)),
            "dimensions": _jsonable(tuple(obj.dimensions)),
            "parent": obj.parent.name if obj.parent else None,
            "hide_viewport": bool(obj.hide_viewport),
            "hide_render": bool(obj.hide_render),
        }
        try:
            item["selected"] = bool(obj.select_get())
        except RuntimeError:
            item["selected"] = False
        data = getattr(obj, "data", None)
        if obj.type == "MESH" and data is not None:
            item["stats"] = {
                "vertices": len(data.vertices),
                "edges": len(data.edges),
                "polygons": len(data.polygons),
            }
        if include_materials and hasattr(data, "materials"):
            item["materials"] = [
                slot.material.name for slot in obj.material_slots if slot.material
            ]
        return item

    def _op_ping() -> dict[str, Any]:
        scene = _scene()
        return {
            "protocol": PROTOCOL_VERSION,
            "addon": ADDON_VERSION,
            "blender": bpy.app.version_string,
            "file": bpy.data.filepath or "",
            "dirty": bool(bpy.data.is_dirty),
            "engine": scene.render.engine,
            "frame": scene.frame_current,
            "uptime_seconds": round(time.monotonic() - _STATE.started_at, 1),
        }

    def _op_scene_info(params: dict[str, Any]) -> dict[str, Any]:
        scene = _scene()
        name_filter = str(params.get("name_filter") or "").strip().lower()
        limit = max(1, min(2000, int(params.get("limit") or 200)))
        include_materials = bool(params.get("include_materials", True))

        all_objects = sorted(scene.objects, key=lambda item: item.name.lower())
        matched = [
            obj for obj in all_objects if not name_filter or name_filter in obj.name.lower()
        ]
        selected = [obj.name for obj in _view_layer().objects if obj.select_get()]
        active = _view_layer().objects.active
        return {
            "blender": bpy.app.version_string,
            "file": bpy.data.filepath or "",
            "dirty": bool(bpy.data.is_dirty),
            "engine": scene.render.engine,
            "frames": [scene.frame_start, scene.frame_end],
            "current_frame": scene.frame_current,
            "fps": scene.render.fps,
            "unit_system": scene.unit_settings.system,
            "active_object": active.name if active else None,
            "selected": selected[:200],
            "counts": {
                "objects": len(scene.objects),
                "meshes": sum(1 for obj in scene.objects if obj.type == "MESH"),
                "lights": sum(1 for obj in scene.objects if obj.type == "LIGHT"),
                "cameras": sum(1 for obj in scene.objects if obj.type == "CAMERA"),
                "materials": len(bpy.data.materials),
            },
            "total_polygons": sum(
                len(obj.data.polygons)
                for obj in scene.objects
                if obj.type == "MESH" and getattr(obj, "data", None) is not None
            ),
            "matched": len(matched),
            "truncated": len(matched) > limit,
            "objects": [_object_summary(obj, include_materials) for obj in matched[:limit]],
        }

    def _op_object_info(params: dict[str, Any]) -> dict[str, Any]:
        obj = _obj(str(params.get("name") or ""))
        data = getattr(obj, "data", None)
        detail = _object_summary(obj, True)
        detail.update(
            {
                "data_name": getattr(data, "name", None),
                "collections": [collection.name for collection in obj.users_collection],
                "children": [child.name for child in obj.children],
                "modifiers": [
                    {
                        "name": modifier.name,
                        "type": modifier.type,
                        "show_viewport": bool(modifier.show_viewport),
                        "show_render": bool(modifier.show_render),
                    }
                    for modifier in obj.modifiers
                ],
                "vertex_groups": [group.name for group in obj.vertex_groups],
                "constraints": [constraint.type for constraint in obj.constraints],
                "bound_box": _jsonable([[round(value, 4) for value in corner] for corner in obj.bound_box]),
                "custom_properties": {
                    key: _jsonable(obj[key])
                    for key in list(obj.keys())[:50]
                    if not str(key).startswith("_")
                },
            }
        )
        return detail

    def _assign_material(obj: Any, params: dict[str, Any]) -> Any:
        name = str(params.get("material_name") or f"{obj.name}_Material").strip()
        mat = bpy.data.materials.get(name)
        if mat is None:
            mat = bpy.data.materials.new(name)
        try:
            mat.use_nodes = True
            nodes = mat.node_tree.nodes if mat.node_tree else None
            bsdf = nodes.get("Principled BSDF") if nodes else None
            if bsdf is not None:
                if params.get("base_color"):
                    color = _parse_color(params["base_color"])
                    _set_bsdf(bsdf, "Base Color", (*color, 1.0))
                    mat.diffuse_color = (*color, 1.0)
                if params.get("metallic") is not None:
                    _set_bsdf(bsdf, "Metallic", float(params["metallic"]))
                if params.get("roughness") is not None:
                    _set_bsdf(bsdf, "Roughness", float(params["roughness"]))
                if params.get("alpha") is not None:
                    _set_bsdf(bsdf, "Alpha", float(params["alpha"]))
        except Exception as exc:  # noqa: BLE001 - 老版本节点名差异不该中断整体操作
            _log(f"材质节点设置失败（可忽略）: {exc}")
        data = getattr(obj, "data", None)
        if data is not None and hasattr(data, "materials"):
            existing = [slot.material for slot in obj.material_slots if slot.material]
            if mat.name not in [item.name for item in existing]:
                data.materials.append(mat)
        return mat

    def _set_bsdf(bsdf: Any, name: str, value: Any) -> None:
        socket = bsdf.inputs.get(name)
        if socket is not None:
            socket.default_value = value

    def _create_object(params: dict[str, Any]) -> dict[str, Any]:
        primitive = str(params["primitive"]).lower()
        location = tuple(float(value) for value in params.get("location", [0, 0, 0]))
        rotation = tuple(math.radians(float(value)) for value in params.get("rotation", [0, 0, 0]))
        size = float(params.get("size", 2.0))
        if primitive == "cube":
            bpy.ops.mesh.primitive_cube_add(size=size, location=location, rotation=rotation)
        elif primitive == "sphere":
            bpy.ops.mesh.primitive_uv_sphere_add(radius=size / 2, location=location, rotation=rotation)
        elif primitive == "cylinder":
            bpy.ops.mesh.primitive_cylinder_add(radius=size / 2, depth=size, location=location, rotation=rotation)
        elif primitive == "cone":
            bpy.ops.mesh.primitive_cone_add(radius1=size / 2, depth=size, location=location, rotation=rotation)
        elif primitive == "plane":
            bpy.ops.mesh.primitive_plane_add(size=size, location=location, rotation=rotation)
        elif primitive == "torus":
            bpy.ops.mesh.primitive_torus_add(
                major_radius=size / 2,
                minor_radius=size / 8,
                location=location,
                rotation=rotation,
            )
        else:
            raise LiveError("LIVE_PARAM_INVALID", f"不支持的 primitive: {primitive}")

        obj = bpy.context.object
        if obj is None:
            raise LiveError("LIVE_OPERATOR_FAILED", "Blender 未返回新建对象")
        name = str(params.get("name") or "").strip()
        if name:
            obj.name = name
            if getattr(obj, "data", None) is not None:
                obj.data.name = name
        scale = params.get("scale")
        if scale:
            obj.scale = tuple(float(value) for value in scale)
        if params.get("smooth"):
            for polygon in getattr(obj.data, "polygons", []):
                polygon.use_smooth = True
        if any(key in params for key in ("material_name", "base_color", "metallic", "roughness")):
            _assign_material(obj, params)
        return {"name": obj.name, "object": obj.name, "type": obj.type}

    def _delete_object(params: dict[str, Any]) -> dict[str, Any]:
        removed: list[str] = []
        missing: list[str] = []
        for name in params.get("names") or []:
            obj = bpy.data.objects.get(str(name))
            if obj is None:
                missing.append(str(name))
                continue
            bpy.data.objects.remove(obj, do_unlink=True)
            removed.append(str(name))
        if not removed:
            raise LiveError("LIVE_OBJECT_NOT_FOUND", f"场景中找不到对象: {', '.join(missing)}")
        return {"removed": removed, "missing": missing}

    def _transform_object(params: dict[str, Any]) -> dict[str, Any]:
        obj = _obj(params["name"])
        if "location" in params:
            obj.location = tuple(float(value) for value in params["location"])
        if "rotation" in params:
            obj.rotation_euler = tuple(math.radians(float(value)) for value in params["rotation"])
        if "scale" in params:
            obj.scale = tuple(float(value) for value in params["scale"])
        _view_layer().update()
        return {"name": obj.name, "object": obj.name}

    def _duplicate_object(params: dict[str, Any]) -> dict[str, Any]:
        from mathutils import Vector

        source = _obj(params["name"])
        clone = source.copy()
        if not params.get("linked"):
            clone.data = source.data.copy()
        clone.name = str(params.get("new_name") or f"{source.name}_copy")
        bpy.context.collection.objects.link(clone)
        offset = params.get("offset") or [0, 0, 0]
        clone.location = Vector(source.location) + Vector(tuple(float(v) for v in offset))
        return {"name": clone.name, "object": clone.name, "source": source.name}

    def _rename_object(params: dict[str, Any]) -> dict[str, Any]:
        obj = _obj(params["name"])
        old = obj.name
        obj.name = params["new_name"]
        if getattr(obj, "data", None) is not None:
            obj.data.name = obj.name
        return {"name": obj.name, "object": obj.name, "old_name": old}

    def _assign_material_op(params: dict[str, Any]) -> dict[str, Any]:
        obj = _obj(params["object"])
        mat = _assign_material(obj, params)
        return {"name": obj.name, "object": obj.name, "material": mat.name}

    def _add_light(params: dict[str, Any]) -> dict[str, Any]:
        light_type = str(params["type"]).lower()
        name = str(params.get("name") or f"AIUE_{light_type.title()}_Light")
        data = bpy.data.lights.new(name, type=light_type.upper())
        data.energy = float(params.get("energy", 1000.0))
        if params.get("color"):
            data.color = _parse_color(params["color"])
        size = float(params.get("size", 1.0))
        if light_type == "area":
            data.size = max(0.01, size)
        elif light_type == "point":
            data.shadow_soft_size = max(0.0, size)
        elif light_type == "spot":
            data.spot_size = math.radians(float(params.get("spot_size", 45.0)))
            data.spot_blend = float(params.get("spot_blend", 0.15))
            data.shadow_soft_size = max(0.0, size)
        obj = bpy.data.objects.new(data.name, data)
        bpy.context.collection.objects.link(obj)
        obj.location = tuple(float(value) for value in params.get("location", [0, 0, 3]))
        obj.rotation_euler = tuple(
            math.radians(float(value)) for value in params.get("rotation", [0, 0, 0])
        )
        return {"name": obj.name, "object": obj.name, "light_type": light_type}

    def _set_camera(params: dict[str, Any]) -> dict[str, Any]:
        from mathutils import Vector

        name = str(params.get("name") or "").strip()
        camera = bpy.data.objects.get(name) if name else _scene().camera
        if camera is None or camera.type != "CAMERA":
            data = bpy.data.cameras.new(name or "AIUE_Camera")
            data.lens = float(params.get("lens", 50.0))
            camera = bpy.data.objects.new(name or data.name, data)
            bpy.context.collection.objects.link(camera)
        if "lens" in params and camera.data is not None:
            camera.data.lens = float(params["lens"])
        if "location" in params:
            camera.location = tuple(float(value) for value in params["location"])
        if params.get("look_at"):
            target = Vector(tuple(float(value) for value in params["look_at"]))
            direction = target - Vector(camera.location)
            if direction.length > 1e-6:
                camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        elif "rotation" in params:
            camera.rotation_euler = tuple(
                math.radians(float(value)) for value in params["rotation"]
            )
        if params.get("make_active", True):
            _scene().camera = camera
        return {"name": camera.name, "object": camera.name}

    def _select_objects(params: dict[str, Any]) -> dict[str, Any]:
        view_layer = _view_layer()
        if params.get("deselect_all", True):
            for obj in view_layer.objects:
                obj.select_set(False)
        selected: list[str] = []
        missing: list[str] = []
        for name in params.get("names") or []:
            obj = bpy.data.objects.get(str(name))
            if obj is None or obj.name not in view_layer.objects:
                missing.append(str(name))
                continue
            obj.select_set(True)
            selected.append(obj.name)
        active_name = str(params.get("active") or "").strip()
        if active_name:
            active = bpy.data.objects.get(active_name)
            if active is not None and active.name in view_layer.objects:
                view_layer.objects.active = active
        elif selected:
            view_layer.objects.active = bpy.data.objects.get(selected[-1])
        return {"selected": selected, "missing": missing, "active": getattr(view_layer.objects.active, "name", None)}

    def _set_frame(params: dict[str, Any]) -> dict[str, Any]:
        frame = int(params["frame"])
        _scene().frame_set(frame)
        return {"frame": _scene().frame_current}

    def _set_engine(engine: str) -> str:
        candidates = {
            "eevee": ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"),
            "cycles": ("CYCLES",),
            "workbench": ("BLENDER_WORKBENCH",),
        }.get(engine, ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"))
        scene = _scene()
        # 直接尝试赋值：engine 的 enum_items 在不同版本/后台模式下可能为空
        for candidate in candidates:
            try:
                scene.render.engine = candidate
                return candidate
            except TypeError:
                continue
        return scene.render.engine

    def _render_preview(params: dict[str, Any]) -> dict[str, Any]:
        scene = _scene()
        root = _effective_root()
        path = _safe_join(root, params.get("file_name") or "preview.png", default="preview.png")
        if not path.suffix:
            path = path.with_suffix(".png")
        path.parent.mkdir(parents=True, exist_ok=True)

        camera_name = str(params.get("camera") or "").strip()
        if camera_name:
            scene.camera = _obj(camera_name)
        if scene.camera is None:
            raise LiveError("LIVE_CAMERA_MISSING", "场景没有相机，请先调用 set_camera")

        engine = _set_engine(str(params.get("engine") or "eevee").lower())
        scene.render.resolution_x = int(params.get("resolution_x", 1280))
        scene.render.resolution_y = int(params.get("resolution_y", 720))
        scene.render.resolution_percentage = 100
        samples = params.get("samples")
        if samples:
            if engine == "CYCLES" and hasattr(scene, "cycles"):
                scene.cycles.samples = int(samples)
            elif hasattr(scene, "eevee") and hasattr(scene.eevee, "taa_render_samples"):
                scene.eevee.taa_render_samples = int(samples)
        scene.render.film_transparent = bool(params.get("film_transparent", False))
        scene.render.image_settings.file_format = "PNG"
        scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
        if not path.is_file():
            raise LiveError("LIVE_RENDER_FAILED", f"渲染结束但未找到输出文件: {path}")
        return {
            "path": str(path),
            "file_name": path.name,
            "engine": engine,
            "resolution": [scene.render.resolution_x, scene.render.resolution_y],
            "size_bytes": path.stat().st_size,
        }

    def _save_blend(params: dict[str, Any]) -> dict[str, Any]:
        root = _effective_root()
        path = _safe_join(root, params.get("file_name") or "scene.blend", default="scene.blend")
        if path.suffix.lower() != ".blend":
            path = path.with_suffix(".blend")
        path.parent.mkdir(parents=True, exist_ok=True)
        make_current = bool(params.get("make_current", False))
        bpy.ops.wm.save_as_mainfile(filepath=str(path), copy=not make_current)
        return {"path": str(path), "file_name": path.name, "size_bytes": path.stat().st_size}

    def _import_file(params: dict[str, Any]) -> dict[str, Any]:
        source = Path(str(params.get("path") or "")).expanduser()
        if not source.is_file():
            raise LiveError("LIVE_FILE_NOT_FOUND", f"文件不存在: {source}")
        suffix = source.suffix.lower()
        before = {obj.name for obj in bpy.data.objects}
        if suffix == ".fbx":
            bpy.ops.import_scene.fbx(filepath=str(source))
        elif suffix in {".glb", ".gltf"}:
            bpy.ops.import_scene.gltf(filepath=str(source))
        elif suffix == ".obj":
            try:
                bpy.ops.wm.obj_import(filepath=str(source))
            except (AttributeError, TypeError):
                bpy.ops.import_scene.obj(filepath=str(source))
        elif suffix == ".stl":
            try:
                bpy.ops.wm.stl_import(filepath=str(source))
            except (AttributeError, TypeError):
                bpy.ops.import_mesh.stl(filepath=str(source))
        else:
            raise LiveError("LIVE_UNSUPPORTED_FORMAT", f"不支持的导入格式: {suffix}")
        imported = [obj.name for obj in bpy.data.objects if obj.name not in before]
        prefix = str(params.get("prefix") or "").strip()
        if prefix:
            for name in list(imported):
                obj = bpy.data.objects.get(name)
                if obj is not None:
                    obj.name = f"{prefix}{name}"
            imported = [f"{prefix}{name}" for name in imported]
        return {"imported": imported, "source": str(source)}

    def _export_scene(params: dict[str, Any]) -> dict[str, Any]:
        root = _effective_root()
        fmt = str(params.get("format") or "fbx").lower()
        default_name = {
            "fbx": "export.fbx",
            "glb": "export.glb",
            "obj": "export.obj",
            "stl": "export.stl",
        }[fmt]
        path = _safe_join(root, params.get("file_name") or default_name, default=default_name)
        if path.suffix.lower() != f".{fmt}":
            path = path.with_suffix(f".{fmt}")
        path.parent.mkdir(parents=True, exist_ok=True)
        selected_only = bool(params.get("selected_only", False))
        apply_modifiers = bool(params.get("apply_modifiers", True))
        if fmt == "fbx":
            bpy.ops.export_scene.fbx(
                filepath=str(path),
                use_selection=selected_only,
                use_mesh_modifiers=apply_modifiers,
                axis_forward="-Y",
                axis_up="Z",
                global_scale=100.0,
                apply_scale_options="FBX_SCALE_ALL",
                mesh_smooth_type="FACE",
                bake_space_transform=True,
            )
        elif fmt == "glb":
            bpy.ops.export_scene.gltf(
                filepath=str(path),
                export_format="GLB",
                use_selection=selected_only,
                export_apply=apply_modifiers,
            )
        elif fmt == "obj":
            bpy.ops.wm.obj_export(
                filepath=str(path),
                export_selected_objects=selected_only,
                apply_modifiers=apply_modifiers,
            )
        else:
            bpy.ops.wm.stl_export(
                filepath=str(path),
                export_selected_objects=selected_only,
                apply_modifiers=apply_modifiers,
            )
        if not path.is_file():
            raise LiveError("LIVE_EXPORT_FAILED", f"导出结束但未找到文件: {path}")
        return {"path": str(path), "file_name": path.name, "format": fmt, "size_bytes": path.stat().st_size}

    def _op_exec_python(params: dict[str, Any]) -> dict[str, Any]:
        prefs = _prefs()
        if prefs is None or not bool(getattr(prefs, "allow_python_exec", False)):
            raise LiveError(
                "LIVE_EXEC_DISABLED",
                "插件偏好未开启「允许执行 Python 代码」（allow_python_exec）",
            )
        if not params.get("confirm"):
            raise LiveError("LIVE_EXEC_NOT_CONFIRMED", "exec 需要 confirm=true")
        code = str(params.get("code") or "")
        if not code.strip():
            raise LiveError("LIVE_PARAM_INVALID", "code 不能为空")
        if len(code) > 20_000:
            raise LiveError("LIVE_PARAM_INVALID", "code 超过 20000 字符上限")
        for pattern, reason in (
            (r"\bquit_blender\b", "退出 Blender"),
            (r"\b(?:sys\.exit|os\._exit|os\.abort)\b", "终止进程"),
            (r"\b(?:subprocess|os\.system|os\.popen)\b", "启动外部进程"),
            (r"\bctypes\b", "加载原生库"),
            (r"\b(?:shutil\.rmtree|os\.remove|os\.unlink|os\.rmdir)\b", "删除文件"),
        ):
            if re.search(pattern, code):
                raise LiveError("LIVE_EXEC_BLOCKED", f"代码包含被禁止的操作（{reason}）")

        buffer = io.StringIO()
        namespace: dict[str, Any] = {"bpy": bpy, "__name__": "__aiuebridge_live__"}
        try:
            with contextlib.redirect_stdout(buffer):
                exec(compile(code, "<aiuebridge-live>", "exec"), namespace)  # noqa: S102 - 已有多重闸门
        except Exception as exc:  # noqa: BLE001 - 回传给模型排查
            detail = traceback.format_exc(limit=5)[-4000:]
            raise LiveError("LIVE_EXEC_FAILED", f"{type(exc).__name__}: {exc}\n{detail}") from exc
        return {
            "stdout": buffer.getvalue()[:8000],
            "result": _jsonable(namespace.get("result")),
        }

    _APPLY_HANDLERS.update(
        {
            "create_object": _create_object,
            "delete_object": _delete_object,
            "transform_object": _transform_object,
            "duplicate_object": _duplicate_object,
            "rename_object": _rename_object,
            "assign_material": _assign_material_op,
            "add_light": _add_light,
            "set_camera": _set_camera,
            "select_objects": _select_objects,
            "set_frame": _set_frame,
            "render_preview": _render_preview,
            "save_blend": _save_blend,
            "import_file": _import_file,
            "export_scene": _export_scene,
        }
    )

    class AIUEBridgeLivePreferences(bpy.types.AddonPreferences):
        bl_idname = ADDON_ID

        port: bpy.props.IntProperty(
            name="端口",
            description="仅监听 127.0.0.1",
            default=DEFAULT_PORT,
            min=1024,
            max=65535,
        )
        token: bpy.props.StringProperty(
            name="访问令牌",
            description="非空时客户端必须携带相同令牌；留空表示不校验",
            default="",
        )
        auto_start: bpy.props.BoolProperty(
            name="随 Blender 启动",
            description="Blender 启动后自动开启实时桥",
            default=False,
        )
        allow_python_exec: bpy.props.BoolProperty(
            name="允许执行 Python 代码",
            description="高风险：仅在你信任调用方时开启（blender_live_exec）",
            default=False,
        )
        output_root: bpy.props.StringProperty(
            name="输出目录",
            description="渲染/导出/保存 .blend 只能写入该目录内",
            default=str(Path.home() / "AIUEBridge" / "BlenderLive"),
            subtype="DIR_PATH",
        )

        def draw(self, context):
            layout = self.layout
            layout.label(text="仅监听 127.0.0.1；修改端口/令牌后需重启实时桥。", icon="INFO")
            row = layout.row()
            row.prop(self, "port")
            row.operator("aiuebridge_live.generate_token", text="生成令牌", icon="FILE_REFRESH")
            layout.prop(self, "token")
            layout.prop(self, "output_root")
            layout.prop(self, "auto_start")
            layout.prop(self, "allow_python_exec")

    class AIUEBRIDGE_OT_start(bpy.types.Operator):
        bl_idname = "aiuebridge_live.start"
        bl_label = "启动实时桥"
        bl_description = "在 127.0.0.1 上开启本地实时桥"

        def execute(self, context):
            prefs = _prefs()
            # 偏好缺失时用默认值兜底，至少能启动；真正的修复是 ADDON_ID/bl_idname 一致。
            port = int(getattr(prefs, "port", DEFAULT_PORT) or DEFAULT_PORT)
            token = str(getattr(prefs, "token", "") or "")
            allow_exec = bool(getattr(prefs, "allow_python_exec", False))
            output_root = str(getattr(prefs, "output_root", "") or "")
            try:
                status = start_server(
                    port=port,
                    token=token,
                    allow_exec=allow_exec,
                    output_root=output_root,
                )
            except OSError as exc:
                self.report({"ERROR"}, f"启动失败（端口被占用？）: {exc}")
                return {"CANCELLED"}
            if prefs is None:
                self.report(
                    {"WARNING"},
                    f"偏好不可用，已用默认端口 {DEFAULT_PORT} 启动；建议重新启用插件",
                )
            else:
                self.report({"INFO"}, f"实时桥已监听 {status['host']}:{status['port']}")
            return {"FINISHED"}

    class AIUEBRIDGE_OT_stop(bpy.types.Operator):
        bl_idname = "aiuebridge_live.stop"
        bl_label = "停止实时桥"
        bl_description = "关闭本地实时桥"

        def execute(self, context):
            stop_server()
            self.report({"INFO"}, "实时桥已停止")
            return {"FINISHED"}

    class AIUEBRIDGE_OT_generate_token(bpy.types.Operator):
        bl_idname = "aiuebridge_live.generate_token"
        bl_label = "生成令牌"
        bl_description = "生成随机访问令牌"

        def execute(self, context):
            prefs = _prefs()
            if prefs is not None:
                prefs.token = secrets.token_urlsafe(18)
            return {"FINISHED"}

    class AIUEBRIDGE_OT_status(bpy.types.Operator):
        bl_idname = "aiuebridge_live.status"
        bl_label = "查看实时桥状态"

        def execute(self, context):
            status = server_status()
            self.report(
                {"INFO"},
                "运行中: {host}:{port}（{requests} 次请求）".format(**status)
                if status["running"]
                else "未启动",
            )
            return {"FINISHED"}

    class AIUEBridgeLivePanel(bpy.types.Panel):
        bl_label = "AIUEBridge 实时控制"
        bl_idname = "AIUEBRIDGE_PT_live_panel"
        bl_space_type = "VIEW_3D"
        bl_region_type = "UI"
        bl_category = "AIUEBridge"

        def draw(self, context):
            layout = self.layout
            status = server_status()
            box = layout.box()
            if status["running"]:
                box.label(text=f"运行中 · {status['host']}:{status['port']}", icon="CHECKMARK")
                box.label(text=f"请求 {status['requests']} 次 · Python {'开' if status['allow_exec'] else '关'}")
                box.operator("aiuebridge_live.stop", text="停止", icon="PAUSE")
            else:
                box.label(text="未启动", icon="RADIOBUT_OFF")
                box.operator("aiuebridge_live.start", text="启动", icon="PLAY")
            prefs = _prefs()
            if prefs is not None:
                layout.prop(prefs, "token", text="令牌")
                layout.prop(prefs, "output_root", text="输出")
                layout.prop(prefs, "allow_python_exec", text="允许 Python")

    _CLASSES = (
        AIUEBridgeLivePreferences,
        AIUEBRIDGE_OT_start,
        AIUEBRIDGE_OT_stop,
        AIUEBRIDGE_OT_generate_token,
        AIUEBRIDGE_OT_status,
        AIUEBridgeLivePanel,
    )


def register() -> None:
    if bpy is None:
        return
    for cls in _CLASSES:  # type: ignore[name-defined]
        bpy.utils.register_class(cls)
    try:
        bpy.app.timers.register(_pump, first_interval=0.1, persistent=True)
    except ValueError:
        pass  # 已注册（重载插件时）
    prefs = _prefs()  # type: ignore[name-defined]
    if prefs is not None and bool(getattr(prefs, "auto_start", False)):
        try:
            start_server(
                port=int(prefs.port),
                token=str(prefs.token or ""),
                allow_exec=bool(prefs.allow_python_exec),
                output_root=str(prefs.output_root or ""),
            )
        except OSError as exc:
            _log(f"自动启动失败: {exc}")


def unregister() -> None:
    if bpy is None:
        return
    stop_server()
    try:
        if bpy.app.timers.is_registered(_pump):
            bpy.app.timers.unregister(_pump)
    except Exception:  # noqa: BLE001 - 卸载阶段尽力而为
        pass
    for cls in reversed(_CLASSES):  # type: ignore[name-defined]
        try:
            bpy.utils.unregister_class(cls)
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    register()
