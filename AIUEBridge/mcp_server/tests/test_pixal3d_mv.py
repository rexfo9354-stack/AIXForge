"""Pixal3D MV 独立工作流：冻结哈希、图结构与 1~4 视图映射。"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

MCP_ROOT = Path(__file__).resolve().parents[1]
if str(MCP_ROOT) not in sys.path:
    sys.path.insert(0, str(MCP_ROOT))

from adapters.comfyui.registry import ComfyWorkflowRegistry, WorkflowSpec  # noqa: E402

WORKFLOW_DIR = MCP_ROOT / "workflows" / "comfyui"
LOCK_PATH = MCP_ROOT / "workflows" / "img23d_pixal3d_mv_v1.lock.json"
WORKFLOW_PATH = WORKFLOW_DIR / "img23d_pixal3d_mv_v1.json"
SCHEMA_PATH = WORKFLOW_DIR / "img23d_pixal3d_mv_v1.schema.json"


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _load_spec() -> WorkflowSpec:
    document = _load_json(WORKFLOW_PATH)
    schema = _load_json(SCHEMA_PATH)
    meta = schema["x-comfyui"]
    return WorkflowSpec(
        workflow_id="img23d_pixal3d_mv_v1",
        version=1,
        resource_class="GPU_HEAVY",
        checksum="test",
        document=document,
        schema=schema,
        mapping=meta.get("mapping", {}),
        output_nodes=tuple(meta["outputs"].values()),
        limits=meta.get("limits", {}),
        dependencies=meta.get("dependencies", {}),
        multi_image=meta.get("multi_image", {}),
    )


def test_pixal3d_mv_hashes_match_lock():
    lock = _load_json(LOCK_PATH)
    assert hashlib.sha256(WORKFLOW_PATH.read_bytes()).hexdigest() == lock["hashes"]["workflow_json_sha256"]
    assert hashlib.sha256(SCHEMA_PATH.read_bytes()).hexdigest() == lock["hashes"]["schema_json_sha256"]


def test_pixal3d_mv_graph_shape():
    document = _load_json(WORKFLOW_PATH)
    schema = _load_json(SCHEMA_PATH)
    nodes = {key for key, value in document.items() if isinstance(value, dict) and "class_type" in value}
    assert schema["x-comfyui"]["outputs"]["node"] in nodes
    assert document["40"]["inputs"]["unet_name"] == "pixal3d_multiview_int8_convrot.safetensors"
    assert document["400"]["class_type"] == "Pixal3DMultiViewConditioning"
    assert document["400"]["inputs"] == {
        "clip_vision_model": ["15", 0],
        "fov": 20.0,
    }
    assert schema["properties"]["images"]["minItems"] == 1
    assert schema["properties"]["images"]["maxItems"] == 4

    dangling: list[list] = []
    tokens: set[str] = set()
    token_re = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")

    def walk(value, path=""):
        if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str):
            if value[0] not in nodes:
                dangling.append(value)
        if isinstance(value, str):
            tokens.update(token_re.findall(value))
        elif isinstance(value, dict):
            for key, item in value.items():
                walk(item, f"{path}.{key}")
        elif isinstance(value, list):
            for item in value:
                walk(item, path)

    walk(document)
    assert dangling == []
    assert tokens <= set(schema["properties"])


def test_pixal3d_mv_maps_one_to_four_views():
    spec = _load_spec()
    names = ["front.png", "left.png", "back.png", "right.png"]
    expected_views = ("front", "left", "back", "right")
    for count in range(1, 5):
        prompt, _ = ComfyWorkflowRegistry.build_prompt(spec, {"images": names[:count]})
        conditioning = prompt["400"]["inputs"]
        assert tuple(conditioning.keys()) == ("clip_vision_model", "fov") + expected_views[:count]
        for index, view in enumerate(expected_views[:count]):
            node_id = conditioning[view][0]
            assert prompt[node_id]["class_type"] == "LoadImage"
            assert prompt[node_id]["inputs"]["image"] == names[index]
