"""ComfyUI 工作流注册表。

从 `workflows` 表读取已登记工作流，校验文件 checksum，并按
`schema.x-comfyui` 中的映射把调用参数写入对应节点输入。

约定的扩展元数据（写在 schema JSON 内，避免改动既有表结构）：

```json
{
  "x-comfyui": {
    "mapping": {"prompt": {"node": "6", "input": "text"}},
    "outputs": {"node": "9"},
    "limits": {"max_width": 2048, "max_height": 2048, "formats": ["PNG", "EXR"]},
    "dependencies": {"models": ["sdxl"], "custom_nodes": []}
  }
}
```
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from observability.errors import AppError
from storage.db import Database
from workflows.validator import prepare_parameters


@dataclass(frozen=True)
class WorkflowSpec:
    """已校验的 ComfyUI 工作流快照。"""

    workflow_id: str
    version: int
    resource_class: str
    checksum: str
    document: dict[str, Any]
    schema: dict[str, Any]
    mapping: dict[str, Any] = field(default_factory=dict)
    output_nodes: tuple[str, ...] = ()
    limits: dict[str, Any] = field(default_factory=dict)
    dependencies: dict[str, Any] = field(default_factory=dict)
    multi_image: dict[str, Any] = field(default_factory=dict)


def _load_json_text(raw: str | None, label: str, workflow_id: str) -> Any:
    if raw in (None, ""):
        return {}
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise AppError(
            422,
            "WORKFLOW_INVALID",
            f"工作流 {workflow_id} 的 {label} 不是合法 JSON",
            details={"error": str(exc)},
        ) from exc


def _as_node_id(value: Any, *, workflow_id: str, param: str) -> str:
    node_id = str(value).strip()
    if not node_id:
        raise AppError(
            400,
            "MAPPING_INVALID",
            f"参数 {param} 的节点映射为空",
            details={"workflow_id": workflow_id},
        )
    return node_id


def _parse_mapping_entry(value: Any, *, workflow_id: str, param: str) -> tuple[str, str]:
    """支持 {"node": "6", "input": "text"} 或 ["6", "text"] 两种写法。"""
    if isinstance(value, dict):
        node = value.get("node")
        input_name = value.get("input")
    elif isinstance(value, (list, tuple)) and len(value) == 2:
        node, input_name = value[0], value[1]
    else:
        raise AppError(
            400,
            "MAPPING_INVALID",
            f"参数 {param} 的映射格式非法",
            details={"workflow_id": workflow_id},
        )
    if not input_name:
        raise AppError(
            400,
            "MAPPING_INVALID",
            f"参数 {param} 缺少 input 名称",
            details={"workflow_id": workflow_id},
        )
    return _as_node_id(node, workflow_id=workflow_id, param=param), str(input_name)


def _node_inputs(document: dict[str, Any], node_id: str, *, workflow_id: str) -> dict[str, Any]:
    node = document.get(node_id)
    if not isinstance(node, dict):
        raise AppError(
            422,
            "WORKFLOW_INVALID",
            f"工作流 {workflow_id} 中不存在节点 {node_id}",
        )
    inputs = node.get("inputs")
    if not isinstance(inputs, dict):
        inputs = {}
        node["inputs"] = inputs
    return inputs


def _replace_token(value: Any, token: str, replacement: Any) -> tuple[Any, bool]:
    """把字符串中完全等于 `{{token}}` 的占位替换成实际值。"""
    if isinstance(value, str):
        if value == token:
            return replacement, True
        return value, False
    if isinstance(value, list):
        changed = False
        result: list[Any] = []
        for item in value:
            new_item, hit = _replace_token(item, token, replacement)
            changed = changed or hit
            result.append(new_item)
        return result, changed
    if isinstance(value, dict):
        changed = False
        result_dict: dict[str, Any] = {}
        for key, item in value.items():
            new_item, hit = _replace_token(item, token, replacement)
            changed = changed or hit
            result_dict[key] = new_item
        return result_dict, changed
    return value, False


def _clean_image_names(names: list[Any], *, workflow_id: str) -> list[str]:
    clean: list[str] = []
    for item in names:
        if not isinstance(item, str) or not item.strip():
            raise AppError(
                422,
                "VALIDATION_ERROR",
                f"工作流 {workflow_id} 的多图参数包含非法文件名",
            )
        clean.append(item.strip())
    return clean


def _load_node_config(config: dict[str, Any]) -> tuple[str, str]:
    load = config.get("load_node") if isinstance(config.get("load_node"), dict) else {}
    return str(load.get("class_type") or "LoadImage"), str(load.get("input") or "image")


def _expand_named_images(
    document: dict[str, Any],
    names: list[Any],
    config: dict[str, Any],
    *,
    workflow_id: str,
) -> dict[str, Any]:
    """把 1..N 张图按顺序接到 front/left/back/right 等命名输入。

    缺失的视角会从 conditioning 节点移除，而不是留空 LoadImage，
    这样 1 张图也能提交（仅接 front），4 张图则完整接入。
    """
    targets = config.get("targets")
    if not isinstance(targets, list) or not targets:
        raise AppError(
            422,
            "WORKFLOW_INVALID",
            f"工作流 {workflow_id} 的 multi_image 缺少 targets",
        )
    clean = _clean_image_names(names, workflow_id=workflow_id)
    if len(clean) > len(targets):
        raise AppError(
            422,
            "VALIDATION_ERROR",
            f"工作流 {workflow_id} 最多支持 {len(targets)} 张多视图图片",
        )

    class_type, input_name = _load_node_config(config)
    next_id = 910001
    parsed: list[tuple[str, str]] = []
    for target in targets:
        node_id, target_input = _parse_mapping_entry(
            target, workflow_id=workflow_id, param="images"
        )
        parsed.append((node_id, target_input))

    for index, name in enumerate(clean):
        node_id, target_input = parsed[index]
        inputs = _node_inputs(document, node_id, workflow_id=workflow_id)
        while str(next_id) in document:
            next_id += 1
        new_id = str(next_id)
        next_id += 1
        document[new_id] = {
            "class_type": class_type,
            "inputs": {input_name: name},
        }
        inputs[target_input] = [new_id, 0]

    for node_id, target_input in parsed[len(clean):]:
        node = document.get(node_id)
        inputs = node.get("inputs") if isinstance(node, dict) else None
        if isinstance(inputs, dict):
            inputs.pop(target_input, None)
    return document


def _expand_multi_images(
    document: dict[str, Any],
    names: list[Any],
    config: dict[str, Any],
    *,
    workflow_id: str,
) -> dict[str, Any]:
    """把多张参考图展开成 BatchImagesNode 的 autogrow 输入。

    第 1 张沿用模板里已有的 LoadImage 节点（`{{image}}` 替换），
    第 2..N 张动态追加 LoadImage 节点并写入 `images.imageN` 链接。
    仅 1 张时不改动模板，保持与原有单图链路完全一致。
    """
    batch_id = str(config.get("batch_node") or "").strip()
    if not batch_id:
        raise AppError(
            422,
            "WORKFLOW_INVALID",
            f"工作流 {workflow_id} 的 multi_image 缺少 batch_node",
        )
    node = document.get(batch_id)
    inputs = node.get("inputs") if isinstance(node, dict) else None
    if not isinstance(inputs, dict):
        raise AppError(
            422,
            "WORKFLOW_INVALID",
            f"工作流 {workflow_id} 的多图聚合节点 {batch_id} 不存在或缺少 inputs",
        )
    prefix = str(config.get("input_prefix") or "images.image")
    class_type, input_name = _load_node_config(config)
    clean = _clean_image_names(names, workflow_id=workflow_id)

    # 清理上一次展开留下的动态输入，避免重复累积
    for key in list(inputs.keys()):
        if key.startswith(prefix) and key != prefix + "0":
            del inputs[key]

    next_id = 900001
    for index, name in enumerate(clean[1:], start=1):
        while str(next_id) in document:
            next_id += 1
        new_id = str(next_id)
        next_id += 1
        document[new_id] = {
            "class_type": class_type,
            "inputs": {input_name: name},
        }
        inputs[prefix + str(index)] = [new_id, 0]
    return document


def _expand_batch_chain_images(
    document: dict[str, Any],
    names: list[Any],
    config: dict[str, Any],
    *,
    workflow_id: str,
) -> dict[str, Any]:
    """把任意数量的参考图串成 IMAGE batch，绕开 Autogrow 的 socket 上限。

    第 1 张写入模板 LoadImage，第 2..N 张动态追加 LoadImage 并用 ImageBatch
    依次拼接，最终 batch 接到所有 target。仅 1 张时保持模板接线不变。
    """
    first_node = str(config.get("first_node") or "").strip()
    if not first_node:
        raise AppError(
            422,
            "WORKFLOW_INVALID",
            f"工作流 {workflow_id} 的 multi_image 缺少 first_node",
        )
    targets = config.get("targets")
    if not isinstance(targets, list) or not targets:
        raise AppError(
            422,
            "WORKFLOW_INVALID",
            f"工作流 {workflow_id} 的 multi_image 缺少 targets",
        )
    clean = _clean_image_names(names, workflow_id=workflow_id)
    load_class, load_input = _load_node_config(config)
    _node_inputs(document, first_node, workflow_id=workflow_id)[load_input] = clean[0]
    if len(clean) == 1:
        return document

    batch = config.get("batch_node") if isinstance(config.get("batch_node"), dict) else {}
    batch_class = str(batch.get("class_type") or "ImageBatch")
    batch_input1 = str(batch.get("input1") or "image1")
    batch_input2 = str(batch.get("input2") or "image2")
    parsed = [
        _parse_mapping_entry(target, workflow_id=workflow_id, param="images")
        for target in targets
    ]

    last = first_node
    next_id = 930001
    for name in clean[1:]:
        while str(next_id) in document:
            next_id += 1
        load_id = str(next_id)
        next_id += 1
        document[load_id] = {"class_type": load_class, "inputs": {load_input: name}}
        while str(next_id) in document:
            next_id += 1
        batch_id = str(next_id)
        next_id += 1
        document[batch_id] = {
            "class_type": batch_class,
            "inputs": {batch_input1: [last, 0], batch_input2: [load_id, 0]},
        }
        last = batch_id

    for node_id, input_name in parsed:
        _node_inputs(document, node_id, workflow_id=workflow_id)[input_name] = [last, 0]
    return document


_TOKEN_RE = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")


def _unresolved_tokens(value: Any) -> list[str]:
    """递归找出 prompt 中残留的 `{{token}}`，用于提交前硬拦截。"""
    found: set[str] = set()
    if isinstance(value, str):
        found.update(_TOKEN_RE.findall(value))
    elif isinstance(value, list):
        for item in value:
            found.update(_unresolved_tokens(item))
    elif isinstance(value, dict):
        for item in value.values():
            found.update(_unresolved_tokens(item))
    return sorted(found)


class ComfyWorkflowRegistry:
    """已登记工作流的只读视图。"""

    def __init__(self, db: Database) -> None:
        self.db = db

    def load(self, workflow_id: str) -> WorkflowSpec:
        conn = self.db.connect()
        try:
            row = conn.execute(
                "SELECT * FROM workflows WHERE id = ?", (workflow_id,)
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            raise AppError(404, "WORKFLOW_NOT_FOUND", f"工作流未登记: {workflow_id}")
        if not int(row["enabled"]):
            raise AppError(409, "WORKFLOW_DISABLED", f"工作流已停用: {workflow_id}")

        workflow_path = Path(row["workflow_file"])
        try:
            raw = workflow_path.read_bytes()
        except OSError as exc:
            raise AppError(
                422,
                "WORKFLOW_INVALID",
                f"工作流文件不可读: {workflow_path}",
                details={"error": str(exc)},
            ) from exc

        actual_checksum = hashlib.sha256(raw).hexdigest()
        if actual_checksum != row["checksum"]:
            raise AppError(
                409,
                "WORKFLOW_INVALID",
                "工作流文件与登记 checksum 不一致（可能被篡改）",
                details={"expected": row["checksum"], "actual": actual_checksum},
            )

        try:
            document = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AppError(
                422, "WORKFLOW_INVALID", "工作流文件不是合法 JSON", details={"error": str(exc)}
            ) from exc
        if not isinstance(document, dict) or not document:
            raise AppError(422, "WORKFLOW_INVALID", "工作流必须是非空 JSON 对象")
        if isinstance(document.get("nodes"), list):
            raise AppError(
                422,
                "WORKFLOW_INVALID",
                "仅支持 ComfyUI API 格式（节点以 id 为键），不支持 UI 导出格式",
            )

        schema = _load_json_text(row["schema_json"], "schema", workflow_id)
        meta = schema.get("x-comfyui") if isinstance(schema, dict) else None
        meta = meta if isinstance(meta, dict) else {}
        mapping = meta.get("mapping") if isinstance(meta.get("mapping"), dict) else {}
        output_nodes = self._normalize_output_nodes(meta.get("outputs"))
        limits = meta.get("limits") if isinstance(meta.get("limits"), dict) else {}
        dependencies = (
            meta.get("dependencies") if isinstance(meta.get("dependencies"), dict) else {}
        )
        multi_image = (
            meta.get("multi_image") if isinstance(meta.get("multi_image"), dict) else {}
        )
        return WorkflowSpec(
            workflow_id=workflow_id,
            version=int(row["version"]),
            resource_class=str(row["resource_class"]),
            checksum=row["checksum"],
            document=document,
            schema=schema if isinstance(schema, dict) else {},
            mapping=dict(mapping),
            output_nodes=output_nodes,
            limits=dict(limits),
            dependencies=dict(dependencies),
            multi_image=dict(multi_image),
        )

    @staticmethod
    def _normalize_output_nodes(raw: Any) -> tuple[str, ...]:
        if isinstance(raw, dict):
            node = raw.get("node") if "node" in raw else raw.get("nodes")
            if isinstance(node, (list, tuple)):
                return tuple(str(item) for item in node)
            if node is not None:
                return (str(node),)
            return ()
        if isinstance(raw, (list, tuple)):
            return tuple(str(item) for item in raw)
        return ()

    @staticmethod
    def build_prompt(
        spec: WorkflowSpec, parameters: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """把参数映射进 workflow，返回 (prompt, applied_mapping)。"""
        parameters, errors = prepare_parameters(spec.schema, parameters)
        if errors:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "参数校验失败",
                details={"errors": errors, "workflow_id": spec.workflow_id},
            )

        document = {
            key: value
            for key, value in copy.deepcopy(spec.document).items()
            if isinstance(value, dict) and "class_type" in value
        }
        applied: dict[str, Any] = {}
        used: set[str] = set()
        multi_cfg = spec.multi_image
        multi_param = str(multi_cfg.get("param")) if multi_cfg else ""
        for key, value in parameters.items():
            if multi_param and key == multi_param and isinstance(value, list):
                if str(multi_cfg.get("mode") or "") == "named":
                    document = _expand_named_images(
                        document, value, multi_cfg, workflow_id=spec.workflow_id
                    )
                    targets = multi_cfg.get("targets") or []
                    node_label = ",".join(
                        str(t.get("node") if isinstance(t, dict) else t[0])
                        for t in targets
                    )
                    applied[str(key)] = {"node": node_label, "input": "named_views"}
                elif str(multi_cfg.get("mode") or "") == "batch_chain":
                    document = _expand_batch_chain_images(
                        document, value, multi_cfg, workflow_id=spec.workflow_id
                    )
                    applied[str(key)] = {
                        "node": str(multi_cfg.get("first_node")),
                        "input": "batch_chain",
                    }
                else:
                    document = _expand_multi_images(
                        document, value, multi_cfg, workflow_id=spec.workflow_id
                    )
                    applied[str(key)] = {
                        "node": str(multi_cfg.get("batch_node")),
                        "input": "multi_image",
                    }
                used.add(str(key))
                continue
            entry = spec.mapping.get(key)
            if entry is None:
                token = "{{" + str(key) + "}}"
                document, hit = _replace_token(document, token, value)
                if hit:
                    used.add(key)
                continue
            node_id, input_name = _parse_mapping_entry(
                entry, workflow_id=spec.workflow_id, param=str(key)
            )
            inputs = _node_inputs(document, node_id, workflow_id=spec.workflow_id)
            inputs[input_name] = value
            applied[str(key)] = {"node": node_id, "input": input_name}
            used.add(str(key))

        unused = [str(key) for key in parameters if str(key) not in used]
        if unused:
            raise AppError(
                400,
                "MAPPING_INVALID",
                "参数未映射到任何工作流节点",
                details={"workflow_id": spec.workflow_id, "parameters": unused},
            )
        unresolved = _unresolved_tokens(document)
        if unresolved:
            raise AppError(
                400,
                "UNRESOLVED_TEMPLATE",
                "提交前仍有未解析的模板变量",
                details={"workflow_id": spec.workflow_id, "tokens": unresolved},
            )
        return document, applied


__all__ = ["ComfyWorkflowRegistry", "WorkflowSpec"]
