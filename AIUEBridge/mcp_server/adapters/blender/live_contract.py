"""Blender 实时会话桥的纯契约层。

与 `contract.py`（headless 批处理）分工：

- `contract.py`：`blender --background` 的一次性原子 op（import/uv/lod/...）
- `live_contract.py`：用户已经打开的 Blender GUI 会话上的实时指令

本模块**禁止 import bpy / socket**，只做参数归一与校验，平台 Python 3.12
可直接单测。Blender 侧插件（live_addon）只负责执行，不重复实现校验规则；
这样「模型看到什么参数」与「Blender 真正收到什么」始终一致。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

PROTOCOL_VERSION = 1

# 单条指令上限：防止模型把整段脚本/文件塞进一次请求
MAX_CODE_CHARS = 20_000
MAX_STRING = 240
MAX_PATH = 1024
MAX_NAMES = 200

PRIMITIVES = frozenset({"cube", "sphere", "cylinder", "cone", "plane", "torus"})
LIGHT_TYPES = frozenset({"point", "sun", "spot", "area"})
ENGINES = frozenset({"eevee", "cycles", "workbench"})
EXPORT_FORMATS = frozenset({"fbx", "glb", "obj", "stl"})

# 查询类 op（无副作用）
QUERY_OPS = frozenset({"ping", "scene_info", "object_info"})

# 写操作 op（全部走同一套参数校验）
APPLY_OPS = (
    "create_object",
    "delete_object",
    "transform_object",
    "duplicate_object",
    "rename_object",
    "assign_material",
    "add_light",
    "set_camera",
    "select_objects",
    "set_frame",
    "render_preview",
    "save_blend",
    "import_file",
    "export_scene",
)

_HEX_COLOR = re.compile(r"^#?([0-9a-fA-F]{6})$")
_WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:")


class LiveContractError(Exception):
    """参数校验失败；`code` 会原样透出给模型和前端。"""

    def __init__(self, code: str, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


# ---------------------------------------------------------------------- 基础校验
def _fail(code: str, message: str, **details: Any) -> "LiveContractError":
    return LiveContractError(code, message, details=details)


def parse_color(value: Any) -> list[float]:
    """`#RRGGBB` 或 `[r, g, b]`（0-1）→ 3 个 float。"""
    if isinstance(value, str):
        match = _HEX_COLOR.match(value.strip())
        if match is None:
            raise _fail("LIVE_PARAM_INVALID", f"颜色必须是 #RRGGBB 或 [r,g,b]，收到 {value!r}")
        raw = match.group(1)
        return [int(raw[index : index + 2], 16) / 255.0 for index in (0, 2, 4)]
    if isinstance(value, (list, tuple)) and len(value) in (3, 4):
        out: list[float] = []
        for item in value[:3]:
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                raise _fail("LIVE_PARAM_INVALID", f"颜色分量必须是数字: {item!r}")
            number = float(item)
            if not 0.0 <= number <= 1.0:
                raise _fail("LIVE_PARAM_INVALID", f"颜色分量必须在 0-1 之间: {number}")
            out.append(round(number, 4))
        return out
    raise _fail("LIVE_PARAM_INVALID", "颜色必须是 #RRGGBB 或 [r,g,b]")


def parse_vector3(value: Any, field: str) -> list[float]:
    """`[x, y, z]` 或 `{"x":..,"y":..,"z":..}` → 3 个 float。"""
    if isinstance(value, dict):
        value = [value.get("x"), value.get("y"), value.get("z")]
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise _fail("LIVE_PARAM_INVALID", f"{field} 必须是 3 个数字")
    out: list[float] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise _fail("LIVE_PARAM_INVALID", f"{field} 含非数字项: {item!r}")
        if abs(float(item)) > 1_000_000:
            raise _fail("LIVE_PARAM_INVALID", f"{field} 数值过大: {item}")
        out.append(round(float(item), 5))
    return out


def safe_relative_name(value: Any, *, default: str = "") -> str:
    """输出文件名：只允许相对路径，禁止盘符、绝对路径和 `..`。"""
    text = str(value or "").strip()
    if not text:
        if not default:
            raise _fail("LIVE_PARAM_INVALID", "file_name 不能为空")
        return default
    if len(text) > MAX_STRING:
        raise _fail("LIVE_PARAM_INVALID", "file_name 过长")
    if _WINDOWS_DRIVE.match(text) or text.startswith(("/", "\\")):
        raise _fail("LIVE_PARAM_INVALID", "file_name 必须是相对路径（不允许盘符或绝对路径）")
    parts = [part for part in re.split(r"[\\/]+", text) if part]
    if not parts or any(part in {".", ".."} for part in parts):
        raise _fail("LIVE_PARAM_INVALID", "file_name 不能包含 . 或 ..")
    return "/".join(parts)


# ---------------------------------------------------------------------- 参数构造器
def _string(max_len: int = MAX_STRING, *, allow_empty: bool = False) -> Callable[[Any], str]:
    def _check(value: Any) -> str:
        text = str(value if value is not None else "").strip()
        if not text and not allow_empty:
            raise _fail("LIVE_PARAM_INVALID", "参数不能为空字符串")
        if len(text) > max_len:
            raise _fail("LIVE_PARAM_INVALID", f"参数长度超过 {max_len}")
        return text

    return _check


def _boolean(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    raise _fail("LIVE_PARAM_INVALID", f"需要布尔值，收到 {value!r}")


def _integer(low: int, high: int) -> Callable[[Any], int]:
    def _check(value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _fail("LIVE_PARAM_INVALID", f"需要整数，收到 {value!r}")
        if not low <= value <= high:
            raise _fail("LIVE_PARAM_INVALID", f"整数必须在 {low}-{high} 之间: {value}")
        return value

    return _check


def _number(low: float, high: float) -> Callable[[Any], float]:
    def _check(value: Any) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _fail("LIVE_PARAM_INVALID", f"需要数字，收到 {value!r}")
        number = float(value)
        if not low <= number <= high:
            raise _fail("LIVE_PARAM_INVALID", f"数字必须在 {low:g}-{high:g} 之间: {number}")
        return round(number, 6)

    return _check


def _enum(values: Iterable[str]) -> Callable[[Any], str]:
    allowed = tuple(sorted(values))

    def _check(value: Any) -> str:
        text = str(value or "").strip().lower()
        if text not in allowed:
            raise _fail("LIVE_PARAM_INVALID", f"取值必须是 {', '.join(allowed)} 之一，收到 {value!r}")
        return text

    return _check


def _vector3(field: str) -> Callable[[Any], list[float]]:
    def _check(value: Any) -> list[float]:
        return parse_vector3(value, field)

    return _check


def _color(value: Any) -> list[float]:
    return parse_color(value)


def _names(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)) or not value:
        raise _fail("LIVE_PARAM_INVALID", "names 必须是非空字符串数组")
    if len(value) > MAX_NAMES:
        raise _fail("LIVE_PARAM_INVALID", f"一次最多操作 {MAX_NAMES} 个对象")
    out: list[str] = []
    for item in value:
        text = str(item or "").strip()
        if not text:
            raise _fail("LIVE_PARAM_INVALID", "names 不能包含空字符串")
        if len(text) > MAX_STRING:
            raise _fail("LIVE_PARAM_INVALID", "对象名过长")
        out.append(text)
    return out


def _absolute_path(value: Any) -> str:
    text = str(value or "").strip()
    if not text or len(text) > MAX_PATH:
        raise _fail("LIVE_PARAM_INVALID", "path 必须是非空且不超过 1024 字符的路径")
    return text


# ---------------------------------------------------------------------- op 规格
Spec = dict[str, Any]

_COMMON_MATERIAL: dict[str, Callable[[Any], Any]] = {
    "material_name": _string(),
    "base_color": _color,
    "metallic": _number(0.0, 1.0),
    "roughness": _number(0.0, 1.0),
}

_APPLY_SPECS: dict[str, Spec] = {
    "create_object": {
        "required": {"primitive": _enum(PRIMITIVES)},
        "optional": {
            "name": _string(),
            "location": _vector3("location"),
            "rotation": _vector3("rotation"),
            "scale": _vector3("scale"),
            "size": _number(0.0001, 10_000.0),
            "smooth": _boolean,
            **_COMMON_MATERIAL,
        },
        "defaults": {
            "location": [0.0, 0.0, 0.0],
            "rotation": [0.0, 0.0, 0.0],
            "scale": [1.0, 1.0, 1.0],
            "size": 2.0,
            "smooth": False,
        },
    },
    "delete_object": {
        "required": {"names": _names},
        "optional": {},
        "defaults": {},
    },
    "transform_object": {
        "required": {"name": _string()},
        "optional": {
            "location": _vector3("location"),
            "rotation": _vector3("rotation"),
            "scale": _vector3("scale"),
        },
        "defaults": {},
        "post": "at_least_one_vector",
    },
    "duplicate_object": {
        "required": {"name": _string()},
        "optional": {
            "new_name": _string(),
            "offset": _vector3("offset"),
            "linked": _boolean,
        },
        "defaults": {"offset": [0.0, 0.0, 0.0], "linked": False},
    },
    "rename_object": {
        "required": {"name": _string(), "new_name": _string()},
        "optional": {},
        "defaults": {},
    },
    "assign_material": {
        "required": {"object": _string()},
        "optional": {**_COMMON_MATERIAL, "alpha": _number(0.0, 1.0)},
        "defaults": {},
        "post": "material_has_payload",
    },
    "add_light": {
        "required": {"type": _enum(LIGHT_TYPES)},
        "optional": {
            "name": _string(),
            "energy": _number(0.0, 10_000_000.0),
            "color": _color,
            "location": _vector3("location"),
            "rotation": _vector3("rotation"),
            "size": _number(0.0, 10_000.0),
            "spot_size": _number(1.0, 180.0),
            "spot_blend": _number(0.0, 1.0),
        },
        "defaults": {
            "location": [0.0, 0.0, 3.0],
            "rotation": [0.0, 0.0, 0.0],
            "energy": 1000.0,
            "color": [1.0, 1.0, 1.0],
            "size": 1.0,
            "spot_size": 45.0,
            "spot_blend": 0.15,
        },
    },
    "set_camera": {
        "required": {},
        "optional": {
            "name": _string(),
            "location": _vector3("location"),
            "rotation": _vector3("rotation"),
            "look_at": _vector3("look_at"),
            "lens": _number(1.0, 1000.0),
            "make_active": _boolean,
        },
        "defaults": {"lens": 50.0, "make_active": True},
    },
    "select_objects": {
        "required": {"names": _names},
        "optional": {"active": _string(), "deselect_all": _boolean},
        "defaults": {"deselect_all": True},
    },
    "set_frame": {
        "required": {"frame": _integer(0, 1_000_000)},
        "optional": {},
        "defaults": {},
    },
    "render_preview": {
        "required": {},
        "optional": {
            "file_name": _string(),
            "resolution_x": _integer(16, 16_384),
            "resolution_y": _integer(16, 16_384),
            "samples": _integer(1, 8192),
            "engine": _enum(ENGINES),
            "camera": _string(),
            "film_transparent": _boolean,
        },
        "defaults": {
            "file_name": "preview.png",
            "resolution_x": 1280,
            "resolution_y": 720,
            "engine": "eevee",
            "film_transparent": False,
        },
        "output_name": True,
    },
    "save_blend": {
        "required": {},
        "optional": {"file_name": _string(), "make_current": _boolean},
        "defaults": {"file_name": "scene.blend", "make_current": False},
        "output_name": True,
    },
    "import_file": {
        "required": {"path": _absolute_path},
        "optional": {"prefix": _string()},
        "defaults": {},
    },
    "export_scene": {
        "required": {},
        "optional": {
            "file_name": _string(),
            "format": _enum(EXPORT_FORMATS),
            "selected_only": _boolean,
            "apply_modifiers": _boolean,
        },
        "defaults": {
            "file_name": "export.fbx",
            "format": "fbx",
            "selected_only": False,
            "apply_modifiers": True,
        },
        "output_name": True,
    },
}

# 允许通过「实时桥」下发的全部 op
LIVE_OPS: frozenset[str] = frozenset({*QUERY_OPS, *APPLY_OPS})


# ---------------------------------------------------------------------- 归一入口
def _post_check(op: str, params: dict[str, Any]) -> None:
    if op == "transform_object":
        if not any(key in params for key in ("location", "rotation", "scale")):
            raise _fail(
                "LIVE_PARAM_MISSING",
                "transform_object 至少需要 location / rotation / scale 之一",
            )
    elif op == "assign_material":
        if not any(
            key in params
            for key in ("material_name", "base_color", "metallic", "roughness", "alpha")
        ):
            raise _fail(
                "LIVE_PARAM_MISSING",
                "assign_material 至少需要 material_name 或颜色/粗糙度参数之一",
            )


def normalize_apply(op: Any, params: dict[str, Any] | None) -> dict[str, Any]:
    """校验并归一一次写操作，返回可直接下发给 Blender 的参数字典。"""
    name = str(op or "").strip().lower()
    spec = _APPLY_SPECS.get(name)
    if spec is None:
        raise _fail(
            "LIVE_INVALID_OP",
            f"不支持的实时 op: {op!r}",
            supported=sorted(APPLY_OPS),
        )
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise _fail("LIVE_PARAM_INVALID", "params 必须是对象")

    required: dict[str, Callable[[Any], Any]] = spec["required"]
    optional: dict[str, Callable[[Any], Any]] = spec["optional"]
    unknown = sorted(set(params) - set(required) - set(optional))
    if unknown:
        raise _fail(
            "LIVE_PARAM_UNKNOWN",
            f"{name} 不支持参数: {', '.join(unknown)}",
            supported=sorted([*required, *optional]),
        )

    normalized: dict[str, Any] = {}
    for key, validator in required.items():
        if key not in params or params[key] is None:
            raise _fail("LIVE_PARAM_MISSING", f"{name} 缺少必填参数: {key}")
        normalized[key] = validator(params[key])
    for key, validator in optional.items():
        if key in params and params[key] is not None:
            normalized[key] = validator(params[key])
    for key, value in (spec.get("defaults") or {}).items():
        normalized.setdefault(key, value)
    if spec.get("output_name") and "file_name" in normalized:
        normalized["file_name"] = safe_relative_name(normalized["file_name"])

    _post_check(name, normalized)
    return normalized


def normalize_query(op: Any, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """校验查询类 op 的参数（scene_info / object_info / ping）。"""
    name = str(op or "").strip().lower()
    if name not in QUERY_OPS:
        raise _fail("LIVE_INVALID_OP", f"不支持的查询 op: {op!r}", supported=sorted(QUERY_OPS))
    params = {} if params is None else params
    if not isinstance(params, dict):
        raise _fail("LIVE_PARAM_INVALID", "params 必须是对象")

    if name == "ping":
        if params:
            raise _fail("LIVE_PARAM_UNKNOWN", "ping 不接受参数")
        return {}

    if name == "scene_info":
        allowed = {"name_filter", "limit", "include_materials"}
        unknown = sorted(set(params) - allowed)
        if unknown:
            raise _fail("LIVE_PARAM_UNKNOWN", f"scene_info 不支持参数: {', '.join(unknown)}")
        result: dict[str, Any] = {
            "name_filter": str(params.get("name_filter") or "").strip()[:MAX_STRING],
            "limit": _integer(1, 2000)(params.get("limit", 200)),
            "include_materials": _boolean(params.get("include_materials", True)),
        }
        return result

    # object_info
    unknown = sorted(set(params) - {"name"})
    if unknown:
        raise _fail("LIVE_PARAM_UNKNOWN", f"object_info 不支持参数: {', '.join(unknown)}")
    if not params.get("name"):
        raise _fail("LIVE_PARAM_MISSING", "object_info 缺少必填参数: name")
    return {"name": _string()(params["name"])}


# ---------------------------------------------------------------------- exec 防护
_BLOCKED_CODE: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bquit_blender\b"), "退出 Blender"),
    (re.compile(r"\b(?:sys\.exit|os\._exit|os\.abort)\b"), "终止进程"),
    (re.compile(r"\b(?:subprocess|os\.system|os\.popen)\b"), "启动外部进程"),
    (re.compile(r"\bctypes\b"), "加载原生库"),
    (re.compile(r"\b(?:shutil\.rmtree|os\.remove|os\.unlink|os\.rmdir)\b"), "删除文件"),
)


def guard_python(
    code: Any,
    *,
    allowed: bool,
    confirmed: bool = False,
    max_chars: int = MAX_CODE_CHARS,
) -> str:
    """`blender_live_exec` 的三重闸门：配置开关 → 显式确认 → 静态黑名单。"""
    if not allowed:
        raise _fail(
            "LIVE_EXEC_DISABLED",
            "实时 Python 执行未开启（BLENDER_LIVE_ALLOW_EXEC / 插件偏好 allow_python_exec）",
        )
    if not confirmed:
        raise _fail(
            "LIVE_EXEC_NOT_CONFIRMED",
            "blender_live_exec 会执行任意 bpy 代码，必须显式传入 confirm=true",
        )
    text = str(code or "")
    if not text.strip():
        raise _fail("LIVE_PARAM_INVALID", "code 不能为空")
    if len(text) > max_chars:
        raise _fail("LIVE_PARAM_INVALID", f"code 超过 {max_chars} 字符上限")
    for pattern, reason in _BLOCKED_CODE:
        if pattern.search(text):
            raise _fail("LIVE_EXEC_BLOCKED", f"代码包含被禁止的操作（{reason}）")
    return text


def describe_apply(op: str, params: dict[str, Any]) -> str:
    """把一次写操作转成给用户看的一句话（用于对话回复）。"""
    name = str(op or "").strip().lower()
    label = {
        "create_object": "创建",
        "delete_object": "删除",
        "transform_object": "移动/旋转/缩放",
        "duplicate_object": "复制",
        "rename_object": "重命名",
        "assign_material": "赋予材质",
        "add_light": "添加灯光",
        "set_camera": "设置相机",
        "select_objects": "选择",
        "set_frame": "设置帧",
        "render_preview": "渲染预览",
        "save_blend": "保存场景",
        "import_file": "导入文件",
        "export_scene": "导出",
    }.get(name, name)
    target = (
        params.get("name")
        or params.get("object")
        or params.get("file_name")
        or params.get("path")
        or ""
    )
    if not target and params.get("names"):
        names = params["names"]
        target = names[0] if len(names) == 1 else f"{len(names)} 个对象"
    return f"{label} {target}".strip()


__all__: Sequence[str] = (
    "PROTOCOL_VERSION",
    "MAX_CODE_CHARS",
    "PRIMITIVES",
    "LIGHT_TYPES",
    "ENGINES",
    "EXPORT_FORMATS",
    "QUERY_OPS",
    "APPLY_OPS",
    "LIVE_OPS",
    "LiveContractError",
    "parse_color",
    "parse_vector3",
    "safe_relative_name",
    "normalize_apply",
    "normalize_query",
    "guard_python",
    "describe_apply",
)
