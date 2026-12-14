"""轻量 JSON Schema 子集校验（避免新增 jsonschema 依赖）。"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

WORKFLOW_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
RESOURCE_CLASSES = {"GPU_HEAVY", "CPU_IO", "NETWORK", "UE_MAIN_THREAD", "BLENDER", "NONE"}
# 单工作站受限批量：一批最多 8 个任务，禁止无限批量。
MAX_BATCH_SIZE = 8


def _error(path: str, message: str) -> dict[str, str]:
    return {"path": path, "message": message}


def _type_ok(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    return True


def validate_schema(schema: Any) -> list[dict[str, str]]:
    """校验 schema 自身结构；空对象 `{}` 视为无约束。"""
    if not isinstance(schema, dict):
        return [_error("schema", "schema 必须是 JSON 对象")]
    errors: list[dict[str, str]] = []
    schema_type = schema.get("type")
    if schema_type is not None and not isinstance(schema_type, str):
        errors.append(_error("schema.type", "type 必须是字符串"))
    properties = schema.get("properties")
    if properties is not None and not isinstance(properties, dict):
        errors.append(_error("schema.properties", "properties 必须是对象"))
    required = schema.get("required")
    if required is not None and not isinstance(required, list):
        errors.append(_error("schema.required", "required 必须是数组"))
    whitelist = schema.get("parameter_whitelist")
    if whitelist is not None and not isinstance(whitelist, list):
        errors.append(_error("schema.parameter_whitelist", "parameter_whitelist 必须是数组"))
    examples = schema.get("examples")
    if examples is not None and not isinstance(examples, list):
        errors.append(_error("schema.examples", "examples 必须是数组"))
    return errors


def validate_workflow_document(payload: Any) -> list[dict[str, str]]:
    """校验 workflow JSON 可执行文档的基本结构。"""
    if not isinstance(payload, dict) or not payload:
        return [_error("workflow", "workflow 必须是非空 JSON 对象")]
    errors: list[dict[str, str]] = []
    nodes = payload.get("nodes")
    if nodes is not None and not isinstance(nodes, (list, dict)):
        errors.append(_error("workflow.nodes", "nodes 必须是数组或对象"))
    if isinstance(nodes, list):
        for index, node in enumerate(nodes):
            if not isinstance(node, dict):
                errors.append(_error(f"workflow.nodes[{index}]", "节点必须是对象"))
    links = payload.get("links")
    if links is not None and not isinstance(links, list):
        errors.append(_error("workflow.links", "links 必须是数组"))
    return errors


def validate_parameters(schema: dict[str, Any], parameters: dict[str, Any]) -> list[dict[str, str]]:
    """按 schema 校验调用参数，含白名单与基础类型检查。"""
    errors = validate_schema(schema)
    if errors:
        return errors
    if not isinstance(parameters, dict):
        return [_error("parameters", "parameters 必须是对象")]
    properties = schema.get("properties") or {}
    if not isinstance(properties, dict):
        properties = {}
    required = schema.get("required") or []
    if not isinstance(required, list):
        required = []
    whitelist = schema.get("parameter_whitelist")
    if isinstance(whitelist, list):
        allowed = {str(item) for item in whitelist}
    elif schema.get("additionalProperties") is False:
        allowed = set(properties.keys())
    else:
        allowed = None

    if allowed is not None:
        for key in parameters:
            if key not in allowed:
                errors.append(_error(f"parameters.{key}", "参数不在允许列表中"))

    for key in required:
        if key not in parameters:
            errors.append(_error(f"parameters.{key}", "缺少必填参数"))

    for key, value in parameters.items():
        spec = properties.get(key)
        if not isinstance(spec, dict):
            continue
        expected = spec.get("type")
        if isinstance(expected, str) and not _type_ok(value, expected):
            errors.append(_error(f"parameters.{key}", f"类型应为 {expected}"))
            continue
        enum = spec.get("enum")
        if isinstance(enum, list) and value not in enum:
            errors.append(_error(f"parameters.{key}", f"取值必须是 {enum} 之一"))
        if isinstance(value, str):
            min_length = spec.get("minLength")
            max_length = spec.get("maxLength")
            if isinstance(min_length, int) and len(value) < min_length:
                errors.append(_error(f"parameters.{key}", f"长度不能小于 {min_length}"))
            if isinstance(max_length, int) and len(value) > max_length:
                errors.append(_error(f"parameters.{key}", f"长度不能大于 {max_length}"))
        if isinstance(value, list):
            min_items = spec.get("minItems")
            max_items = spec.get("maxItems")
            if isinstance(min_items, int) and len(value) < min_items:
                errors.append(_error(f"parameters.{key}", f"元素数量不能小于 {min_items}"))
            if isinstance(max_items, int) and len(value) > max_items:
                errors.append(_error(f"parameters.{key}", f"元素数量不能大于 {max_items}"))
            items = spec.get("items")
            if isinstance(items, dict) and isinstance(items.get("type"), str):
                item_type = str(items["type"])
                for index, item in enumerate(value):
                    if not _type_ok(item, item_type):
                        errors.append(
                            _error(f"parameters.{key}[{index}]", f"元素类型应为 {item_type}")
                        )
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            minimum = spec.get("minimum")
            maximum = spec.get("maximum")
            if isinstance(minimum, (int, float)) and value < minimum:
                errors.append(_error(f"parameters.{key}", f"不能小于 {minimum}"))
            if isinstance(maximum, (int, float)) and value > maximum:
                errors.append(_error(f"parameters.{key}", f"不能大于 {maximum}"))
    return errors


def prepare_parameters(
    schema: dict[str, Any], parameters: dict[str, Any] | None
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """校验必填项后注入 schema 默认值，返回 (参数副本, 错误列表)。

    默认值只从 schema `properties[*].default` 读取；调用方的参数永远不被原地修改。
    必填项在注入前检查，避免用默认值掩盖调用方漏传。
    """
    source = parameters if isinstance(parameters, dict) else {}
    errors: list[dict[str, str]] = []
    for key in (schema.get("required") or []) if isinstance(schema.get("required"), list) else []:
        if key not in source:
            errors.append(_error(f"parameters.{key}", "缺少必填参数"))
    if errors:
        return dict(source), errors

    prepared = copy.deepcopy(dict(source))
    properties = schema.get("properties")
    if isinstance(properties, dict):
        for key, spec in properties.items():
            if key in prepared or not isinstance(spec, dict) or "default" not in spec:
                continue
            prepared[key] = copy.deepcopy(spec["default"])
    return prepared, validate_parameters(schema, prepared)


def parse_json_bytes(data: bytes, label: str) -> Any:
    try:
        return json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{label} 不是合法 JSON: {exc}") from exc
