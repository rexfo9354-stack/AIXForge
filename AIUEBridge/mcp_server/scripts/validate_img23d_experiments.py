"""Dry-run validator for the two img23d model-focus experiment workflows.

This script is static/read-only. It never registers a workflow, writes to the
database, submits to ComfyUI, cancels a queue item, or generates an asset.

The names ``TRELLIS2 ONLY`` and ``PIXAL3D ONLY`` describe the experiment
variable only. The live chain has no Pixal3D mesh decoder and no verified
TRELLIS-native UNET path, so both experiments deliberately retain the shared
voxel-to-mesh adapters that the current production graph requires.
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

TOKEN_RE = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")
WORKFLOW_DIR = MCP_ROOT / "workflows" / "comfyui"
LOCK_DIR = MCP_ROOT / "workflows"

V11_ID = "img23d_trellis2_multi"
V12_ID = "img23d_trellis2_multi_v12_candidate"

BASELINE_HASHES = {
    "v11_workflow": "475b0933f47e0f2bf3d5ccbde7ce224b66b82ff3802b4e330080a0bfd7cfced7",
    "v11_schema": "62999ec8269a7a72a11ddc471dd58450759ab7a8cddbefca98a40d5f5484ae6a",
    "v11_lock": "d2300773a7abddc7d1f305d8fcb2441f29fd6cb13d472794204def9ea905cf4d",
    "v12_workflow": "94edc87f7dde7f90a032686bb2316c0bb12029ef90186bc7515d7795e7e7747d",
    "v12_schema": "62999ec8269a7a72a11ddc471dd58450759ab7a8cddbefca98a40d5f5484ae6a",
    "v12_lock": "b371f2407ff38b34e01a67342f174b43bc8f3d9006dda93907d7d1577c418738",
}

TRELLIS_TOKENS = {
    "filename_prefix",
    "image",
    "remesh_resolution",
    "remove_background",
    "sampler_name",
    "seed",
    "slat_steps",
    "ss_cfg",
    "ss_steps",
    "target_face_count",
    "target_resolution",
    "texture_size",
    "texture_steps",
}
PIXAL_TOKENS = TRELLIS_TOKENS - {"texture_size", "texture_steps"}

TEXTURE_CHAIN_NODES = {
    "118",
    "12",
    "93",
    "98",
    "147",
    "164",
    "207",
    "208",
    "288",
    "196",
    "224",
    "226",
    "233",
    "235",
    "210",
    "260",
    "285",
}

CONFIGS: dict[str, dict[str, Any]] = {
    "trellis2": {
        "id": "img23d_trellis2_only_experiment",
        "nodes": 50,
        "links": 80,
        "tokens": TRELLIS_TOKENS,
        "removed_from_v12": {
            "246",
            "252",
            "261",
            "262",
            "282",
            "323",
            "324",
            "325",
            "328",
            "329",
            "331",
        },
        "expected_changed_nodes": set(),
        "forbidden_nodes": {"246", "252", "261", "262", "282", "323", "324", "325", "328", "329", "331"},
        "required_nodes": TEXTURE_CHAIN_NODES | {"322", "285"},
        "filename_prefix": "3d/experiments/trellis2",
        "expected_model_3d": ["285", 0],
        "scope": "TRELLIS 2 stage/texture focus; shared Pixal3D conditioning and voxel source retained",
    },
    "pixal3d": {
        "id": "img23d_pixal3d_only_experiment",
        "nodes": 34,
        "links": 48,
        "tokens": PIXAL_TOKENS,
        "removed_from_v12": {
            "118",
            "12",
            "147",
            "164",
            "196",
            "207",
            "208",
            "210",
            "224",
            "226",
            "233",
            "235",
            "246",
            "252",
            "260",
            "261",
            "262",
            "285",
            "288",
            "323",
            "324",
            "325",
            "328",
            "329",
            "331",
            "93",
            "98",
        },
        "expected_changed_nodes": {"282", "322"},
        "forbidden_nodes": TEXTURE_CHAIN_NODES
        | {"246", "252", "261", "262", "323", "324", "325", "328", "329", "331"},
        "required_nodes": {"282", "322", "92", "94", "91", "119", "117"},
        "filename_prefix": "3d/experiments/pixal3d",
        "expected_model_3d": ["282", 0],
        "scope": "Pixal3D structure focus; shared TRELLIS voxel-to-mesh adapters retained, texture branch removed",
    },
}

COMMON_REQUIRED_NODES = {
    "3",
    "15",
    "18",
    "23",
    "40",
    "87",
    "91",
    "92",
    "94",
    "108",
    "117",
    "119",
    "122",
    "125",
    "126",
    "186",
    "192",
    "193",
    "199",
    "202",
    "238",
    "241",
    "248",
    "279",
    "302",
    "303",
    "312",
    "322",
    "326",
    "327",
    "340",
    "341",
    "400",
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


def inputs_of(node: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(node, dict):
        return {}
    value = node.get("inputs")
    return value if isinstance(value, dict) else {}


def check_lock(
    lock: dict[str, Any], cfg: dict[str, Any], workflow_sha: str, schema_sha: str, report: Report, tag: str
) -> dict[str, Any]:
    report.check(lock.get("workflow_id") == cfg["id"], f"{tag}: lock workflow_id mismatch")
    report.check(
        lock.get("status") == "EXPERIMENT_DRY_RUN_VALIDATED_NOT_REGISTERED",
        f"{tag}: lock status must be EXPERIMENT_DRY_RUN_VALIDATED_NOT_REGISTERED",
    )
    report.check(lock.get("locked_version") == 1, f"{tag}: lock locked_version must be 1")
    hashes = lock.get("hashes") if isinstance(lock.get("hashes"), dict) else {}
    report.check(
        hashes.get("workflow_json_sha256") == workflow_sha,
        f"{tag}: lock workflow sha256 mismatch: {hashes.get('workflow_json_sha256')} != {workflow_sha}",
    )
    report.check(
        hashes.get("schema_json_sha256") == schema_sha,
        f"{tag}: lock schema sha256 mismatch: {hashes.get('schema_json_sha256')} != {schema_sha}",
    )
    graph = lock.get("graph") if isinstance(lock.get("graph"), dict) else {}
    report.check(graph.get("nodes") == cfg["nodes"], f"{tag}: lock graph.nodes mismatch")
    report.check(graph.get("links") == cfg["links"], f"{tag}: lock graph.links mismatch")
    report.check(graph.get("output_node") == "322", f"{tag}: lock output_node must be 322")

    safety = lock.get("production_safety") if isinstance(lock.get("production_safety"), dict) else {}
    report.check(safety.get("experiment_registered") is False, f"{tag}: lock must record experiment not registered")
    report.check(safety.get("real_generation_submitted") is False, f"{tag}: lock must record no generation submitted")
    report.check(safety.get("db_pointer_changed") is False, f"{tag}: lock must record DB pointer unchanged")

    dry_run = lock.get("dry_run") if isinstance(lock.get("dry_run"), dict) else {}
    report.check(dry_run.get("result") == "PASSED", f"{tag}: lock dry_run.result must be PASSED")
    report.check(dry_run.get("submission_performed") is False, f"{tag}: lock must record no submission")
    report.check(dry_run.get("database_writes") == 0, f"{tag}: lock must record zero database writes")

    parameters = lock.get("parameters") if isinstance(lock.get("parameters"), dict) else {}
    report.check(
        parameters.get("output_prefix") == cfg["filename_prefix"],
        f"{tag}: lock output_prefix must be {cfg['filename_prefix']}",
    )
    disclaimer = lock.get("scope_disclaimer") if isinstance(lock.get("scope_disclaimer"), dict) else {}
    report.check(
        "实验" in str(disclaimer.get("name_interpretation", "")),
        f"{tag}: lock must explain ONLY as experiment-variable scope",
    )
    return {
        "workflow_id": lock.get("workflow_id"),
        "status": lock.get("status"),
        "locked_version": lock.get("locked_version"),
        "nodes": graph.get("nodes"),
        "links": graph.get("links"),
        "output_prefix": parameters.get("output_prefix"),
    }


def check_baselines(report: Report) -> dict[str, str]:
    paths = {
        "v11_workflow": WORKFLOW_DIR / f"{V11_ID}.json",
        "v11_schema": WORKFLOW_DIR / f"{V11_ID}.schema.json",
        "v11_lock": LOCK_DIR / f"{V11_ID}.lock.json",
        "v12_workflow": WORKFLOW_DIR / f"{V12_ID}.json",
        "v12_schema": WORKFLOW_DIR / f"{V12_ID}.schema.json",
        "v12_lock": LOCK_DIR / f"{V12_ID}.lock.json",
    }
    actual: dict[str, str] = {}
    for label, path in paths.items():
        if not path.is_file():
            report.errors.append(f"baseline {label} not found: {path}")
            continue
        actual[label] = sha256_path(path)
        report.check(
            actual[label] == BASELINE_HASHES[label],
            f"{label} hash changed: expected {BASELINE_HASHES[label]}, got {actual[label]}",
        )
    return actual


def check_derived_from_v12(
    v12: dict[str, Any], document: dict[str, Any], cfg: dict[str, Any], report: Report
) -> None:
    v12_nodes = node_map(v12)
    nodes = node_map(document)
    expected_ids = set(v12_nodes) - cfg["removed_from_v12"]
    report.check(
        set(nodes) == expected_ids,
        f"{cfg['id']}: node ids differ from v12-derived expectation; "
        f"missing={sorted(expected_ids - set(nodes))}, extra={sorted(set(nodes) - expected_ids)}",
    )
    changed = {
        node_id
        for node_id in sorted(set(v12_nodes) & set(nodes))
        if v12_nodes[node_id] != nodes[node_id]
    }
    report.check(
        changed == cfg["expected_changed_nodes"],
        f"{cfg['id']}: unexpected changed nodes vs v12: {sorted(changed)}",
    )
    report.check(document.get("id") == cfg["id"], f"{cfg['id']}: workflow id mismatch")
    report.check(
        document.get("resource_class") == "GPU_HEAVY",
        f"{cfg['id']}: resource_class must remain GPU_HEAVY",
    )


def check_shared_spine(document: dict[str, Any], report: Report, tag: str) -> None:
    nodes = node_map(document)
    missing = sorted(COMMON_REQUIRED_NODES - set(nodes))
    report.check(not missing, f"{tag}: missing shared spine nodes: {missing}")

    n3 = inputs_of(nodes.get("3"))
    n91 = inputs_of(nodes.get("91"))
    n119 = inputs_of(nodes.get("119"))
    n18 = inputs_of(nodes.get("18"))
    n23 = inputs_of(nodes.get("23"))
    n94 = inputs_of(nodes.get("94"))
    n92 = inputs_of(nodes.get("92"))
    n202 = inputs_of(nodes.get("202"))

    report.check(n3.get("positive") == ["400", 0] and n3.get("negative") == ["400", 1], f"{tag}: node 3 must use Pixal3DConditioning 400")
    report.check(n3.get("latent_image") == ["87", 0], f"{tag}: node 3 latent_image must come from 87")
    report.check(n119.get("samples") == ["3", 0] and n119.get("vae") == ["117", 0], f"{tag}: node 119 links changed")
    report.check(
        n91.get("positive") == ["400", 0]
        and n91.get("negative") == ["400", 1]
        and n91.get("voxel") == ["119", 0],
        f"{tag}: node 91 must stay on the validated 400/119 conditioning path",
    )
    report.check(n18.get("positive") == ["91", 0] and n18.get("latent_image") == ["91", 2], f"{tag}: node 18 links changed")
    report.check(n23.get("steps") == 12, f"{tag}: node 23 steps must remain 12")
    report.check(n23.get("positive") == ["94", 0] and n23.get("latent_image") == ["94", 2], f"{tag}: node 23 links changed")
    report.check(
        n94.get("shape_latent") == ["18", 0]
        and n94.get("vae") == ["117", 0]
        and n94.get("target_resolution") == "{{target_resolution}}",
        f"{tag}: node 94 links/token changed",
    )
    report.check(n92.get("samples") == ["23", 0] and n92.get("vae") == ["117", 0], f"{tag}: node 92 links changed")
    report.check(n202.get("mesh") == ["92", 0], f"{tag}: node 202 must read mesh from 92")
    report.check(inputs_of(nodes.get("122")).get("image") == "{{image}}", f"{tag}: node 122 image token missing")
    report.check(
        inputs_of(nodes.get("326")).get("images.image0") == ["122", 0],
        f"{tag}: multi_image first batch input missing",
    )
    report.check(
        inputs_of(nodes.get("241")).get("mesh") == ["202", 0]
        and inputs_of(nodes.get("186")).get("mesh") == ["241", 0]
        and inputs_of(nodes.get("340")).get("mesh") == ["186", 0]
        and inputs_of(nodes.get("341")).get("mesh") == ["340", 0]
        and inputs_of(nodes.get("238")).get("mesh") == ["341", 0],
        f"{tag}: repair-chain postprocess order changed",
    )
    report.check(inputs_of(nodes.get("340")).get("epsilon_rel") == 1e-5 and inputs_of(nodes.get("340")).get("epsilon_abs") == 0.0, f"{tag}: WeldVertices parameters changed")
    report.check(inputs_of(nodes.get("341")).get("max_perimeter") == 0.01 and inputs_of(nodes.get("341")).get("max_vertices") == 16, f"{tag}: FillHoles parameters changed")
    report.check(
        nodes.get("322", {}).get("class_type") == "Save3DAdvanced"
        and inputs_of(nodes.get("322")).get("filename_prefix") == "{{filename_prefix}}",
        f"{tag}: output node 322 must remain tokenized Save3DAdvanced",
    )


def check_experiment_graph(
    document: dict[str, Any], cfg: dict[str, Any], report: Report, tag: str
) -> dict[str, Any]:
    nodes = node_map(document)
    refs = link_refs(document)
    broken = [ref for ref in refs if ref[2] not in nodes]
    report.check(len(nodes) == cfg["nodes"], f"{tag}: expected {cfg['nodes']} nodes, got {len(nodes)}")
    report.check(len(refs) == cfg["links"], f"{tag}: expected {cfg['links']} links, got {len(refs)}")
    report.check(not broken, f"{tag}: broken link sources: {broken}")

    forbidden_present = sorted(cfg["forbidden_nodes"] & set(nodes))
    report.check(not forbidden_present, f"{tag}: forbidden nodes present: {forbidden_present}")
    missing = sorted(cfg["required_nodes"] - set(nodes))
    report.check(not missing, f"{tag}: missing required nodes: {missing}")

    check_shared_spine(document, report, tag)

    n322 = inputs_of(nodes.get("322"))
    report.check(
        n322.get("model_3d") == cfg["expected_model_3d"],
        f"{tag}: node 322 model_3d must be {cfg['expected_model_3d']}, got {n322.get('model_3d')}",
    )

    if tag == "trellis2":
        n98 = inputs_of(nodes.get("98"))
        n12 = inputs_of(nodes.get("12"))
        n93 = inputs_of(nodes.get("93"))
        n147 = inputs_of(nodes.get("147"))
        n196 = inputs_of(nodes.get("196"))
        n210 = inputs_of(nodes.get("210"))
        n224 = inputs_of(nodes.get("224"))
        n233 = inputs_of(nodes.get("233"))
        n260 = inputs_of(nodes.get("260"))
        n285 = inputs_of(nodes.get("285"))
        report.check(
            n98.get("positive") == ["94", 0] and n98.get("shape_latent") == ["23", 0],
            "trellis2: texture stage 98 must stay on the TRELLIS shape path",
        )
        report.check(
            n12.get("steps") == "{{texture_steps}}" and n12.get("cfg") == 1,
            "trellis2: texture sampler token/cfg changed",
        )
        report.check(n93.get("vae") == ["118", 0] and n93.get("shape_subdivides") == ["92", 1], "trellis2: texture VAE decode changed")
        report.check(
            inputs_of(nodes.get("288")).get("value") == "{{texture_size}}",
            "trellis2: texture_size token missing from node 288",
        )
        report.check(
            n147.get("mesh") == ["196", 0]
            and n147.get("voxel_colors") == ["93", 0]
            and n147.get("reference_mesh") == ["92", 0],
            "trellis2: texture bake inputs changed",
        )
        report.check(n196.get("mesh") == ["238", 0], "trellis2: unwrap input changed")
        report.check(
            n210.get("mesh") == ["196", 0]
            and n224.get("high_poly") == ["241", 0]
            and n233.get("high_poly") == ["241", 0],
            "trellis2: material/bake chain changed",
        )
        report.check(n260.get("mesh") == ["210", 0] and n285.get("mesh") == ["260", 0], "trellis2: final mesh chain changed")
    else:
        n282 = inputs_of(nodes.get("282"))
        report.check(n282.get("mesh") == ["238", 0], "pixal3d: node 282 must read repaired mesh from 238")
        report.check("285" not in nodes, "pixal3d: materialized GLB node 285 must be absent")
        report.check("texture_size" not in collect_tokens(document), "pixal3d: texture_size token must be absent")
        report.check("texture_steps" not in collect_tokens(document), "pixal3d: texture_steps token must be absent")

    return {
        "nodes": len(nodes),
        "links": len(refs),
        "broken_links": broken,
        "forbidden_nodes_present": forbidden_present,
        "missing_required_nodes": missing,
        "model_3d_source": cfg["expected_model_3d"],
        "scope": cfg["scope"],
    }


def check_schema_and_prompt(
    document: dict[str, Any], schema: dict[str, Any], cfg: dict[str, Any], report: Report, tag: str
) -> tuple[set[str], dict[str, Any], dict[str, Any], dict[str, Any]]:
    report.extend(validate_schema(schema), f"{tag}.schema")
    report.extend(validate_workflow_document(document), f"{tag}.workflow")

    properties = schema.get("properties")
    properties = properties if isinstance(properties, dict) else {}
    report.check(schema.get("required") == ["image"], f"{tag}: schema.required must be ['image']")
    report.check(schema.get("additionalProperties") is False, f"{tag}: additionalProperties must be false")

    meta = schema.get("x-comfyui")
    meta = meta if isinstance(meta, dict) else {}
    outputs = meta.get("outputs") if isinstance(meta.get("outputs"), dict) else {}
    multi = meta.get("multi_image") if isinstance(meta.get("multi_image"), dict) else {}
    report.check(outputs.get("node") == "322", f"{tag}: x-comfyui.outputs.node must be 322")
    report.check(multi.get("batch_node") == "326", f"{tag}: multi_image.batch_node must be 326")
    report.check(multi.get("first_node") == "122", f"{tag}: multi_image.first_node must be 122")
    report.check(multi.get("input_prefix") == "images.image", f"{tag}: multi_image.input_prefix must be images.image")

    tokens = collect_tokens(document)
    expected_tokens = cfg["tokens"]
    report.check(tokens == expected_tokens, f"{tag}: token mismatch missing={sorted(expected_tokens - tokens)} extra={sorted(tokens - expected_tokens)}")
    report.check(set(properties) - {"images"} == expected_tokens, f"{tag}: schema properties mismatch tokens")
    report.check(
        properties.get("filename_prefix", {}).get("default") == cfg["filename_prefix"],
        f"{tag}: filename_prefix default must be {cfg['filename_prefix']}",
    )

    examples = schema.get("examples")
    example = examples[0] if isinstance(examples, list) and examples and isinstance(examples[0], dict) else {}
    report.check(bool(example), f"{tag}: schema.examples[0] must be an object")
    report.check(example.get("image"), f"{tag}: schema example must include image")

    if tag == "pixal3d":
        for key in ("texture_size", "texture_steps"):
            report.check(key not in properties, f"pixal3d: schema must not expose {key}")
            report.check(key not in example, f"pixal3d: example must not include {key}")
    else:
        for key in ("texture_size", "texture_steps"):
            report.check(key in properties, f"trellis2: schema must expose {key}")
            report.check(key in example, f"trellis2: example must include {key}")

    limits = meta.get("limits") if isinstance(meta.get("limits"), dict) else {}
    dependencies = meta.get("dependencies") if isinstance(meta.get("dependencies"), dict) else {}
    prepared, errors = prepare_parameters(schema, example)
    report.extend(errors, f"{tag}.parameters")
    spec = WorkflowSpec(
        workflow_id=cfg["id"],
        version=1,
        resource_class=str(document.get("resource_class") or "GPU_HEAVY"),
        checksum="dry-run",
        document=document,
        schema=schema,
        mapping={},
        output_nodes=ComfyWorkflowRegistry._normalize_output_nodes(outputs),
        limits=limits,
        dependencies=dependencies,
        multi_image=multi,
    )
    try:
        prompt, applied = ComfyWorkflowRegistry.build_prompt(spec, prepared)
    except Exception as exc:  # build_prompt raises AppError on mapping failures
        report.errors.append(f"{tag}: build_prompt failed: {exc}")
        return tokens, prepared, {}, {}

    unresolved = collect_tokens(prompt)
    report.check(not unresolved, f"{tag}: prompt has unresolved tokens: {sorted(unresolved)}")
    report.check(len(node_map(prompt)) == cfg["nodes"], f"{tag}: built prompt node count changed")
    report.check(all(str(key).isdigit() for key in prompt), f"{tag}: built prompt contains non-node metadata")
    report.check(
        inputs_of(node_map(prompt).get("322")).get("filename_prefix") == cfg["filename_prefix"],
        f"{tag}: built prompt filename_prefix mismatch",
    )
    return tokens, prepared, prompt, applied


def check_object_info(prompts: dict[str, dict[str, Any]], url: str, report: Report) -> dict[str, list[str]]:
    missing_by_tag: dict[str, list[str]] = {}
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            info = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        report.errors.append(f"object_info fetch failed: {exc}")
        return missing_by_tag
    if not isinstance(info, dict):
        report.errors.append("object_info response is not an object")
        return missing_by_tag
    for tag, prompt in prompts.items():
        if not prompt:
            continue
        classes = sorted({node.get("class_type") for node in node_map(prompt).values()})
        missing = [name for name in classes if name not in info]
        missing_by_tag[tag] = missing
        report.check(not missing, f"{tag}: class_types missing from /object_info: {missing}")
    return missing_by_tag


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--v11-workflow", type=Path, default=WORKFLOW_DIR / f"{V11_ID}.json")
    parser.add_argument("--v11-schema", type=Path, default=WORKFLOW_DIR / f"{V11_ID}.schema.json")
    parser.add_argument("--v11-lock", type=Path, default=LOCK_DIR / f"{V11_ID}.lock.json")
    parser.add_argument("--v12-workflow", type=Path, default=WORKFLOW_DIR / f"{V12_ID}.json")
    parser.add_argument("--v12-schema", type=Path, default=WORKFLOW_DIR / f"{V12_ID}.schema.json")
    parser.add_argument("--v12-lock", type=Path, default=LOCK_DIR / f"{V12_ID}.lock.json")
    for tag, cfg in CONFIGS.items():
        parser.add_argument(f"--{tag}-workflow", type=Path, default=WORKFLOW_DIR / f"{cfg['id']}.json")
        parser.add_argument(f"--{tag}-schema", type=Path, default=WORKFLOW_DIR / f"{cfg['id']}.schema.json")
        parser.add_argument(f"--{tag}-lock", type=Path, default=LOCK_DIR / f"{cfg['id']}.lock.json")
    parser.add_argument(
        "--object-info-url",
        default="",
        help="Optional read-only ComfyUI /object_info URL for class_type registration checks",
    )
    args = parser.parse_args()

    report = Report()
    baseline_hashes = check_baselines(report)

    paths: dict[str, dict[str, Path]] = {}
    for tag, cfg in CONFIGS.items():
        paths[tag] = {
            "workflow": getattr(args, f"{tag}_workflow"),
            "schema": getattr(args, f"{tag}_schema"),
            "lock": getattr(args, f"{tag}_lock"),
        }
        for label, path in paths[tag].items():
            if not path.is_file():
                report.errors.append(f"{tag} {label} not found: {path}")

    if report.errors:
        print(json.dumps({"ok": False, "errors": report.errors}, ensure_ascii=False, indent=2))
        return 1

    v12 = load_json(args.v12_workflow, report, "v12 workflow")
    v12_nodes = node_map(v12) if isinstance(v12, dict) else {}

    summary_experiments: dict[str, Any] = {}
    prompts: dict[str, dict[str, Any]] = {}
    for tag, cfg in CONFIGS.items():
        document = load_json(paths[tag]["workflow"], report, f"{tag} workflow")
        schema = load_json(paths[tag]["schema"], report, f"{tag} schema")
        lock = load_json(paths[tag]["lock"], report, f"{tag} lock")
        if not isinstance(document, dict) or not isinstance(schema, dict):
            continue

        workflow_sha = sha256_path(paths[tag]["workflow"])
        schema_sha = sha256_path(paths[tag]["schema"])
        lock_summary: dict[str, Any] = {}
        if isinstance(lock, dict):
            lock_summary = check_lock(lock, cfg, workflow_sha, schema_sha, report, tag)
        else:
            report.errors.append(f"{tag}: lock is not a JSON object")

        check_derived_from_v12(v12 if isinstance(v12, dict) else {}, document, cfg, report)
        graph = check_experiment_graph(document, cfg, report, tag)
        tokens, prepared, prompt, applied = check_schema_and_prompt(document, schema, cfg, report, tag)
        prompts[tag] = prompt
        summary_experiments[tag] = {
            "workflow_id": cfg["id"],
            "sha256": {
                "workflow": workflow_sha,
                "schema": schema_sha,
                "lock": sha256_path(paths[tag]["lock"]),
            },
            "lock": lock_summary,
            "graph": graph,
            "tokens": sorted(tokens),
            "prompt": {
                "nodes": len(node_map(prompt)),
                "unresolved_tokens": [],
                "applied_explicit_mapping": applied,
            },
            "prepared_parameters": prepared,
            "isolation": {
                "forbidden_nodes_absent": not graph["forbidden_nodes_present"],
                "required_nodes_present": not graph["missing_required_nodes"],
                "no_broken_links": not graph["broken_links"],
            },
        }

    missing_classes: dict[str, list[str]] = {}
    if args.object_info_url and prompts:
        missing_classes = check_object_info(prompts, args.object_info_url, report)

    summary = {
        "ok": not report.errors,
        "dry_run_only": True,
        "submission_performed": False,
        "database_writes": 0,
        "workflow_registration_performed": False,
        "production_safety": {
            "production_workflow_id": V11_ID,
            "v12_candidate_id": V12_ID,
            "baselines_unchanged": not any("hash changed" in error for error in report.errors),
            "sha256": baseline_hashes,
        },
        "v12_parent_nodes": len(v12_nodes),
        "experiments": summary_experiments,
        "object_info_missing_class_types": missing_classes,
        "errors": report.errors,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if not report.errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
