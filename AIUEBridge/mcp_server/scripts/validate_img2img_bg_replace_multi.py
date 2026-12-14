"""Static/read-only validator for the multi-image Qwen image-edit workflow.

Never registers a workflow, writes to the database, submits to ComfyUI, or
generates an asset. Only reads local JSON files, builds prompts in memory and
optionally reads ComfyUI /object_info.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path
from typing import Any

MCP_ROOT = Path(__file__).resolve().parents[1]
if str(MCP_ROOT) not in sys.path:
    sys.path.insert(0, str(MCP_ROOT))

from adapters.comfyui.registry import ComfyWorkflowRegistry, WorkflowSpec  # noqa: E402
from workflows.validator import parse_json_bytes  # noqa: E402

WORKFLOW_DIR = MCP_ROOT / "workflows" / "comfyui"
LOCK_DIR = MCP_ROOT / "workflows"
WORKFLOW_ID = "img2img_bg_replace_multi"
BASELINE_ID = "img2img_bg_replace"

BASELINE_HASHES = {
    "workflow": "c90a0b7c469b3c867f45dfae210c896b3cd38824ad69c24c8f3358ab79c8cd1f",
    "schema": "8dae0f7f55ed846b418ffbd2942b3081accaa4db61986573b0b30b08e1b09817",
    "lock": "9ac7e579c2a66f24ab186005ac9d55c46cba9e2d292f3230c5f2320c3ab66b3a",
}

REQUIRED_CLASSES = {
    "LoadImage",
    "FluxKontextImageScale",
    "UNETLoader",
    "CLIPLoader",
    "VAELoader",
    "ModelSamplingAuraFlow",
    "CFGNorm",
    "LoraLoaderModelOnly",
    "TextEncodeQwenImageEditPlus",
    "VAEEncode",
    "KSampler",
    "VAEDecode",
    "SaveImage",
    "ImageBatch",
}


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []

    def check(self, condition: bool, message: str) -> None:
        if not condition:
            self.errors.append(message)


def sha256_path(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path, report: Report, label: str) -> Any:
    try:
        return parse_json_bytes(path.read_bytes(), label)
    except (OSError, ValueError) as exc:
        report.errors.append(f"{label}: cannot read JSON: {exc}")
        return None


def check_baselines(report: Report) -> None:
    for key, expected in BASELINE_HASHES.items():
        if key == "lock":
            path = LOCK_DIR / f"{BASELINE_ID}.lock.json"
        elif key == "schema":
            path = WORKFLOW_DIR / f"{BASELINE_ID}.schema.json"
        else:
            path = WORKFLOW_DIR / f"{BASELINE_ID}.json"
        report.check(sha256_path(path) == expected, f"baseline {key} changed")


def check_lock(report: Report, lock: dict[str, Any], workflow_hash: str, schema_hash: str) -> None:
    report.check(lock.get("workflow_id") == WORKFLOW_ID, "lock workflow_id mismatch")
    report.check(lock.get("locked_version") == 1, "lock version mismatch")
    hashes = lock.get("hashes") or {}
    report.check(hashes.get("workflow_json_sha256") == workflow_hash, "lock workflow hash mismatch")
    report.check(hashes.get("schema_json_sha256") == schema_hash, "lock schema hash mismatch")
    report.check(lock.get("status") == "STATIC_VALIDATED", "lock status mismatch")
    safety = lock.get("safety") or {}
    report.check(safety.get("baseline_modified") is False, "baseline must not be modified")
    report.check(safety.get("database_writes") == 0, "validator must not write database")
    report.check(safety.get("generation_submitted") is False, "validator must not submit generation")


def check_schema(report: Report, schema: dict[str, Any]) -> None:
    report.check(schema.get("required") == ["images", "prompt"], "schema.required mismatch")
    report.check(schema.get("additionalProperties") is False, "additionalProperties must be false")
    props = schema.get("properties") or {}
    report.check("image" not in props, "single-image parameter must not be present")
    images = props.get("images") or {}
    report.check(images.get("type") == "array", "images must be an array")
    report.check(images.get("minItems") == 1, "images.minItems must be 1")
    report.check("maxItems" not in images, "images must not declare maxItems")
    meta = schema.get("x-comfyui") or {}
    report.check((meta.get("outputs") or {}).get("node") == "14", "output node mismatch")
    multi = meta.get("multi_image") or {}
    report.check(multi.get("param") == "images", "multi_image.param mismatch")
    report.check(multi.get("mode") == "batch_chain", "multi_image.mode mismatch")
    report.check(multi.get("first_node") == "1", "multi_image.first_node mismatch")
    report.check(
        (multi.get("batch_node") or {}).get("class_type") == "ImageBatch",
        "multi_image.batch_node mismatch",
    )
    report.check(len(multi.get("targets") or []) == 2, "multi_image targets must be 9/10")


def check_graph(report: Report, document: dict[str, Any], baseline: dict[str, Any]) -> None:
    report.check(set(document) == set(baseline), "workflow node ids must match baseline")
    for node_id, node in baseline.items():
        current = document.get(node_id) or {}
        expected = dict(node)
        if node_id == "14":
            expected["inputs"] = dict(node["inputs"])
            expected["inputs"]["filename_prefix"] = "AIUEBridge_BgReplaceMulti"
        report.check(current == expected, f"node {node_id} differs from baseline")
    for node in document.values():
        for value in (node.get("inputs") or {}).values():
            if isinstance(value, str):
                report.check("{{" not in value, "workflow must not contain template tokens")


def spec_for(schema: dict[str, Any], document: dict[str, Any]) -> WorkflowSpec:
    meta = schema.get("x-comfyui") or {}
    return WorkflowSpec(
        workflow_id=WORKFLOW_ID,
        version=1,
        resource_class="GPU_HEAVY",
        checksum="static",
        document=document,
        schema=schema,
        mapping=dict(meta.get("mapping") or {}),
        multi_image=dict(meta.get("multi_image") or {}),
    )


def check_prompts(report: Report, schema: dict[str, Any], document: dict[str, Any]) -> list[int]:
    checked: list[int] = []
    for count in (1, 2, 7):
        names = [f"ref_{index}.png" for index in range(count)]
        parameters = {"images": names, "prompt": "Replace the background, keep the subject"}
        prompt, applied = ComfyWorkflowRegistry.build_prompt(spec_for(schema, document), parameters)
        checked.append(count)
        report.check(prompt["1"]["inputs"]["image"] == names[0], f"{count} images: primary image")
        report.check(prompt["9"]["inputs"]["prompt"] == parameters["prompt"], f"{count} images: prompt")
        report.check(prompt["12"]["inputs"]["steps"] == 4, f"{count} images: default steps")
        report.check(applied.get("images", {}).get("input") == "batch_chain", f"{count} images: applied")
        loads = sorted(
            node_id for node_id, node in prompt.items()
            if node_id.isdigit() and int(node_id) >= 930000 and node["class_type"] == "LoadImage"
        )
        batches = sorted(
            node_id for node_id, node in prompt.items()
            if node_id.isdigit() and int(node_id) >= 930000 and node["class_type"] == "ImageBatch"
        )
        report.check(len(loads) == count - 1, f"{count} images: dynamic LoadImage count")
        report.check(len(batches) == count - 1, f"{count} images: ImageBatch count")
        report.check(
            [prompt[node_id]["inputs"]["image"] for node_id in loads] == names[1:],
            f"{count} images: all names injected",
        )
        target = ["2", 0] if count == 1 else [batches[-1], 0]
        for node_id in ("9", "10"):
            report.check(prompt[node_id]["inputs"]["image1"] == target, f"{count} images: node {node_id} target")
        report.check(len(prompt) == 14 + 2 * (count - 1), f"{count} images: prompt node count")
    return checked


def check_object_info(report: Report, url: str) -> None:
    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 - read-only probe, report as validation failure
        report.errors.append(f"object_info unavailable: {exc}")
        return
    for class_type in sorted(REQUIRED_CLASSES):
        report.check(class_type in data, f"object_info missing {class_type}")
    plus = (data.get("TextEncodeQwenImageEditPlus") or {}).get("input") or {}
    for key in ("image1", "image2", "image3"):
        report.check(key in (plus.get("optional") or {}), f"object_info missing Qwen {key}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--object-info-url",
        default=None,
        help="Optional read-only ComfyUI /object_info URL for class checks",
    )
    args = parser.parse_args()

    report = Report()
    check_baselines(report)
    lock = load_json(LOCK_DIR / f"{WORKFLOW_ID}.lock.json", report, "lock")
    schema = load_json(WORKFLOW_DIR / f"{WORKFLOW_ID}.schema.json", report, "schema")
    document = load_json(WORKFLOW_DIR / f"{WORKFLOW_ID}.json", report, "workflow")
    baseline = load_json(WORKFLOW_DIR / f"{BASELINE_ID}.json", report, "baseline workflow")
    if None in (lock, schema, document, baseline):
        print(json.dumps({"ok": False, "errors": report.errors}, ensure_ascii=False, indent=2))
        return 1

    workflow_hash = sha256_path(WORKFLOW_DIR / f"{WORKFLOW_ID}.json")
    schema_hash = sha256_path(WORKFLOW_DIR / f"{WORKFLOW_ID}.schema.json")
    check_lock(report, lock, workflow_hash, schema_hash)
    check_schema(report, schema)
    check_graph(report, document, baseline)
    checked = check_prompts(report, schema, document)
    if args.object_info_url:
        check_object_info(report, args.object_info_url)

    summary = {
        "ok": not report.errors,
        "errors": report.errors,
        "workflow_id": WORKFLOW_ID,
        "dry_run_only": True,
        "submission_performed": False,
        "database_writes": 0,
        "image_counts_checked": checked,
        "baselines_unchanged": not report.errors,
        "object_info_checked": bool(args.object_info_url),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
