"""Dry-run validator for the img23d_trellis2_multi v12 repair-chain candidate.

This script performs static validation and prompt construction only. It never
writes to the database, submits to ComfyUI, creates tasks, or generates assets.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any

MCP_ROOT = Path(__file__).resolve().parents[1]
if str(MCP_ROOT) not in sys.path:
    sys.path.insert(0, str(MCP_ROOT))

from adapters.comfyui.registry import ComfyWorkflowRegistry, WorkflowSpec  # noqa: E402
from workflows.validator import (  # noqa: E402
    parse_json_bytes,
    prepare_parameters,
    validate_schema,
    validate_workflow_document,
)

CANDIDATE_ID = "img23d_trellis2_multi_v12_candidate"
V11_WORKFLOW_SHA256 = "475b0933f47e0f2bf3d5ccbde7ce224b66b82ff3802b4e330080a0bfd7cfced7"
V11_SCHEMA_SHA256 = "62999ec8269a7a72a11ddc471dd58450759ab7a8cddbefca98a40d5f5484ae6a"
TOKEN_RE = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")

WORKFLOW_DIR = MCP_ROOT / "workflows" / "comfyui"
DEFAULT_CANDIDATE = WORKFLOW_DIR / f"{CANDIDATE_ID}.json"
DEFAULT_SCHEMA = WORKFLOW_DIR / f"{CANDIDATE_ID}.schema.json"
DEFAULT_V11_WORKFLOW = WORKFLOW_DIR / "img23d_trellis2_multi.json"
DEFAULT_V11_SCHEMA = WORKFLOW_DIR / "img23d_trellis2_multi.schema.json"

EXPECTED_340 = {
    "class_type": "WeldVertices",
    "inputs": {"mesh": ["186", 0], "epsilon_rel": 1e-5, "epsilon_abs": 0.0},
}
EXPECTED_341 = {
    "class_type": "FillHoles",
    "inputs": {
        "mesh": ["340", 0],
        "max_perimeter": 0.01,
        "weld_epsilon_rel": 0.0,
        "max_vertices": 16,
        "fill_chains": False,
    },
}


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []

    def check(self, condition: bool, message: str) -> None:
        if not condition:
            self.errors.append(message)

    def extend(self, messages: list[dict[str, str]], prefix: str) -> None:
        for item in messages:
            path = item.get("path", "")
            text = item.get("message", "")
            self.errors.append(f"{prefix}: {path}: {text}")


def sha256_path(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path, report: Report, label: str) -> Any:
    try:
        return parse_json_bytes(path.read_bytes(), label)
    except (OSError, ValueError) as exc:
        report.errors.append(f"{label}: cannot read JSON: {exc}")
        return None


def node_map(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(key): value
        for key, value in document.items()
        if str(key).isdigit() and isinstance(value, dict) and "class_type" in value
    }


def link_refs(document: dict[str, Any]) -> list[tuple[str, str, str, int]]:
    refs: list[tuple[str, str, str, int]] = []
    for node_id, node in node_map(document).items():
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue
        for input_name, value in inputs.items():
            if (
                isinstance(value, list)
                and len(value) == 2
                and isinstance(value[0], str)
                and value[0].isdigit()
                and isinstance(value[1], int)
            ):
                refs.append((node_id, str(input_name), value[0], value[1]))
    return refs


def collect_tokens(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, str):
        found.update(TOKEN_RE.findall(value))
    elif isinstance(value, list):
        for item in value:
            found.update(collect_tokens(item))
    elif isinstance(value, dict):
        for item in value.values():
            found.update(collect_tokens(item))
    return found


def check_v11_untouched(v11_workflow: Path, v11_schema: Path, report: Report) -> None:
    workflow_hash = sha256_path(v11_workflow)
    schema_hash = sha256_path(v11_schema)
    report.check(
        workflow_hash == V11_WORKFLOW_SHA256,
        f"v11 workflow hash changed: expected {V11_WORKFLOW_SHA256}, got {workflow_hash}",
    )
    report.check(
        schema_hash == V11_SCHEMA_SHA256,
        f"v11 schema hash changed: expected {V11_SCHEMA_SHA256}, got {schema_hash}",
    )


def check_candidate_diff(v11: dict[str, Any], candidate: dict[str, Any], report: Report) -> None:
    v11_nodes = node_map(v11)
    cand_nodes = node_map(candidate)
    report.check(
        set(cand_nodes) == set(v11_nodes) | {"340", "341"},
        "candidate node ids must equal v11 ids plus 340 and 341",
    )
    report.check(candidate.get("id") == CANDIDATE_ID, f"workflow id must be {CANDIDATE_ID}")
    report.check(
        candidate.get("resource_class") == v11.get("resource_class"),
        "resource_class must remain unchanged from v11",
    )

    for node_id in sorted(set(v11_nodes) & set(cand_nodes) - {"238"}):
        report.check(
            v11_nodes[node_id] == cand_nodes[node_id],
            f"node {node_id} changed unexpectedly from v11",
        )

    node_238_v11 = v11_nodes.get("238", {})
    node_238_cand = cand_nodes.get("238", {})
    expected_238 = json.loads(json.dumps(node_238_v11))
    expected_238.setdefault("inputs", {})["mesh"] = ["341", 0]
    report.check(node_238_cand == expected_238, "node 238 must only change inputs.mesh to ['341', 0]")

    report.check(cand_nodes.get("340") == EXPECTED_340, "node 340 WeldVertices spec mismatch")
    report.check(cand_nodes.get("341") == EXPECTED_341, "node 341 FillHoles spec mismatch")


def check_graph(candidate: dict[str, Any], report: Report) -> tuple[int, int]:
    nodes = node_map(candidate)
    refs = link_refs(candidate)
    missing = [ref for ref in refs if ref[2] not in nodes]
    report.check(len(nodes) == 61, f"expected 61 nodes, got {len(nodes)}")
    report.check(len(refs) == 93, f"expected 93 links, got {len(refs)}")
    report.check(not missing, f"broken link sources: {missing}")

    output = nodes.get("322")
    report.check(
        bool(output) and output.get("class_type") == "Save3DAdvanced",
        "output node 322 must remain Save3DAdvanced",
    )
    report.check("326" in nodes, "batch node 326 must exist")
    for node_id in ("324", "325", "331", "400"):
        report.check(node_id in nodes, f"frozen node {node_id} must exist")

    node_23 = nodes.get("23", {})
    node_23_inputs = node_23.get("inputs", {}) if isinstance(node_23.get("inputs"), dict) else {}
    report.check(node_23_inputs.get("steps") == 12, "node 23 steps must remain 12")
    node_91 = nodes.get("91", {})
    node_91_inputs = node_91.get("inputs", {}) if isinstance(node_91.get("inputs"), dict) else {}
    report.check(node_91_inputs.get("positive") == ["400", 0], "node 91 positive must stay ['400', 0]")
    report.check(node_91_inputs.get("negative") == ["400", 1], "node 91 negative must stay ['400', 1]")

    return len(nodes), len(refs)


def check_schema(
    schema: dict[str, Any], candidate: dict[str, Any], report: Report
) -> tuple[set[str], dict[str, Any]]:
    report.extend(validate_schema(schema), "schema")
    report.extend(validate_workflow_document(candidate), "workflow")

    properties = schema.get("properties")
    properties = properties if isinstance(properties, dict) else {}
    report.check(schema.get("required") == ["image"], "schema.required must be ['image']")
    report.check(schema.get("additionalProperties") is False, "schema.additionalProperties must be false")

    meta = schema.get("x-comfyui")
    meta = meta if isinstance(meta, dict) else {}
    outputs = meta.get("outputs")
    outputs = outputs if isinstance(outputs, dict) else {}
    multi = meta.get("multi_image")
    multi = multi if isinstance(multi, dict) else {}
    report.check(outputs.get("node") == "322", "x-comfyui.outputs.node must be 322")
    report.check(multi.get("batch_node") == "326", "x-comfyui.multi_image.batch_node must be 326")

    tokens = collect_tokens(candidate)
    expected_tokens = set(properties) - {"images"}
    report.check(tokens == expected_tokens, f"token mismatch: missing={expected_tokens - tokens}, extra={tokens - expected_tokens}")
    for key in sorted(expected_tokens):
        report.check("{{" + key + "}}" in json.dumps(candidate, ensure_ascii=False), f"token {key} not found")

    examples = schema.get("examples")
    example = examples[0] if isinstance(examples, list) and examples and isinstance(examples[0], dict) else {}
    report.check(bool(example), "schema.examples[0] must be an object")
    return tokens, example


def build_and_check_prompt(
    candidate: dict[str, Any], schema: dict[str, Any], example: dict[str, Any], report: Report
) -> tuple[dict[str, Any], dict[str, Any]]:
    meta = schema.get("x-comfyui")
    meta = meta if isinstance(meta, dict) else {}
    outputs = meta.get("outputs") if isinstance(meta.get("outputs"), dict) else {}
    limits = meta.get("limits") if isinstance(meta.get("limits"), dict) else {}
    dependencies = meta.get("dependencies") if isinstance(meta.get("dependencies"), dict) else {}
    multi_image = meta.get("multi_image") if isinstance(meta.get("multi_image"), dict) else {}

    prepared, errors = prepare_parameters(schema, example)
    report.extend(errors, "parameters")
    spec = WorkflowSpec(
        workflow_id=CANDIDATE_ID,
        version=12,
        resource_class=str(candidate.get("resource_class") or "GPU_HEAVY"),
        checksum="dry-run",
        document=candidate,
        schema=schema,
        mapping={},
        output_nodes=ComfyWorkflowRegistry._normalize_output_nodes(outputs),
        limits=limits,
        dependencies=dependencies,
        multi_image=multi_image,
    )
    try:
        prompt, applied = ComfyWorkflowRegistry.build_prompt(spec, prepared)
    except Exception as exc:  # build_prompt raises AppError on mapping failures
        report.errors.append(f"build_prompt failed: {exc}")
        return {}, {}

    report.check(collect_tokens(prompt) == set(), "prompt still contains unresolved tokens")
    report.check(len(node_map(prompt)) == 61, "built prompt must contain 61 nodes")
    report.check(not any(not str(key).isdigit() for key in prompt), "built prompt contains non-node metadata")

    prompt_nodes = node_map(prompt)
    report.check(prompt_nodes.get("340", {}).get("inputs", {}).get("mesh") == ["186", 0], "prompt node 340 mesh mismatch")
    report.check(prompt_nodes.get("341", {}).get("inputs", {}).get("mesh") == ["340", 0], "prompt node 341 mesh mismatch")
    report.check(prompt_nodes.get("238", {}).get("inputs", {}).get("mesh") == ["341", 0], "prompt node 238 mesh mismatch")
    return prompt, applied


def check_object_info(prompt: dict[str, Any], url: str, report: Report) -> None:
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            info = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        report.errors.append(f"object_info fetch failed: {exc}")
        return
    if not isinstance(info, dict):
        report.errors.append("object_info response is not an object")
        return
    classes = sorted({node.get("class_type") for node in node_map(prompt).values()})
    missing = [name for name in classes if name not in info]
    report.check(not missing, f"class_types missing from /object_info: {missing}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflow", type=Path, default=DEFAULT_CANDIDATE)
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA)
    parser.add_argument("--v11-workflow", type=Path, default=DEFAULT_V11_WORKFLOW)
    parser.add_argument("--v11-schema", type=Path, default=DEFAULT_V11_SCHEMA)
    parser.add_argument(
        "--object-info-url",
        default="",
        help="Optional read-only ComfyUI /object_info URL to verify class_type registration",
    )
    args = parser.parse_args()

    report = Report()
    for label, path in (
        ("candidate workflow", args.workflow),
        ("candidate schema", args.schema),
        ("v11 workflow", args.v11_workflow),
        ("v11 schema", args.v11_schema),
    ):
        if not path.is_file():
            report.errors.append(f"{label} not found: {path}")

    if report.errors:
        print(json.dumps({"ok": False, "errors": report.errors}, ensure_ascii=False, indent=2))
        return 1

    check_v11_untouched(args.v11_workflow, args.v11_schema, report)
    v11 = load_json(args.v11_workflow, report, "v11 workflow")
    candidate = load_json(args.workflow, report, "candidate workflow")
    schema = load_json(args.schema, report, "candidate schema")

    node_count = 0
    link_count = 0
    tokens: set[str] = set()
    prepared: dict[str, Any] = {}
    prompt: dict[str, Any] = {}
    applied: dict[str, Any] = {}
    if isinstance(v11, dict) and isinstance(candidate, dict):
        check_candidate_diff(v11, candidate, report)
        node_count, link_count = check_graph(candidate, report)
    if isinstance(candidate, dict) and isinstance(schema, dict):
        tokens, example = check_schema(schema, candidate, report)
        prompt, applied = build_and_check_prompt(candidate, schema, example, report)
        prepared, errors = prepare_parameters(schema, example)
        report.extend(errors, "prepared parameters")
        if errors:
            prepared = {}
    if args.object_info_url and prompt:
        check_object_info(prompt, args.object_info_url, report)

    summary = {
        "ok": not report.errors,
        "dry_run_only": True,
        "submission_performed": False,
        "database_writes": 0,
        "candidate_id": CANDIDATE_ID,
        "sha256": {
            "candidate_workflow": sha256_path(args.workflow),
            "candidate_schema": sha256_path(args.schema),
            "v11_workflow": sha256_path(args.v11_workflow),
            "v11_schema": sha256_path(args.v11_schema),
        },
        "graph": {"nodes": node_count, "links": link_count, "tokens": sorted(tokens)},
        "prompt": {"nodes": len(node_map(prompt)), "applied_explicit_mapping": applied},
        "parameters_prepared": prepared,
        "errors": report.errors,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if not report.errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
