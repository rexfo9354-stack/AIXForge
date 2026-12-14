"""编译入口。校验和参数检查都在这里完成，不创建任务。"""

from __future__ import annotations

from typing import Any

from observability.errors import AppError
from uvps.compilers.ref2va import Ref2VAAdapter
from uvps.compilers.references import resolve_references
from uvps.exceptions import UvpsError
from uvps.schemas.plan import UvpsPlan
from uvps.validators.suite import validate_plan

_ADAPTERS = {Ref2VAAdapter.adapter_id: Ref2VAAdapter()}
_BLOCK_ONLY = {"REF_BINDING_ORDER"}


def list_adapters() -> list[dict[str, Any]]:
    return [adapter.describe() for adapter in _ADAPTERS.values()]


def compile_plan(
    plan: UvpsPlan,
    *,
    assets: Any | None = None,
    workflows: Any | None = None,
    adapter_id: str = Ref2VAAdapter.adapter_id,
    workflow_id: str | None = None,
    workflow_version: str | None = None,
) -> dict[str, Any]:
    adapter = _ADAPTERS.get(adapter_id)
    if adapter is None:
        raise UvpsError(409, "ADAPTER_UNSUPPORTED", f"没有这个编译适配器: {adapter_id}")
    selected_workflow = (workflow_id or adapter.workflow_id).strip()
    if selected_workflow != adapter.workflow_id:
        raise UvpsError(409, "ADAPTER_UNSUPPORTED", "这个适配器不能编译到其他工作流")

    report = validate_plan(
        plan,
        assets=assets,
        workflows=workflows,
        workflow_id=selected_workflow,
        workflow_version=workflow_version,
    )
    issues = list(report["issues"])
    references, reference_issues = resolve_references(plan, assets)
    issues.extend(reference_issues)
    schema, registered_version = _schema(workflows, selected_workflow)
    sections = adapter.compile(plan, references)
    sections["ref_images"] = [item.filename for item in references if item.filename]
    settings = plan.generation_settings if isinstance(plan.generation_settings, dict) else {}
    if isinstance(settings.get("workflow_parameters"), dict):
        sections["workflow_parameters"] = settings["workflow_parameters"]
    compiled, parameter_issues = adapter.validate_output(sections, schema)
    issues.extend(parameter_issues)
    issues.extend(
        adapter.validate_capability(
            plan,
            schema=schema,
            binding_count=len(references),
            registered_version=registered_version,
        )
    )
    deduped = _dedupe(issues)
    errors = {item["code"] for item in deduped if item["severity"] == "error"}
    parameter_errors = any(item["code"] == "WORKFLOW_PARAMETER_UNSUPPORTED" for item in deduped)
    if not errors:
        status = "compiled"
    elif errors <= _BLOCK_ONLY and not parameter_errors:
        status = "blocked"
    else:
        status = "failed"
    compiled.pop("workflow_parameters", None)
    prompt = {
        "subject_definitions": compiled["subject_definitions"],
        "summary": compiled["summary"],
        "retention_analysis": compiled["retention_analysis"],
        "detailed_description": compiled["detailed_description"],
        "overall_soundscape": compiled["overall_soundscape"],
        "non_diegetic_music": compiled["non_diegetic_music"],
        "integrated_multimodal_description": compiled["integrated_multimodal_description"],
    }
    return {
        "adapter_id": adapter.adapter_id,
        "workflow_id": selected_workflow,
        "workflow_version": registered_version,
        "target_workflow_version": adapter.target_workflow_version,
        "status": status,
        "submittable": status == "compiled",
        "summary": {
            "errors": sum(1 for item in deduped if item["severity"] == "error"),
            "warnings": sum(1 for item in deduped if item["severity"] == "warning"),
        },
        "issues": deduped,
        "references": [item.public() for item in references],
        "prompt": prompt,
        "parameters": compiled.get("parameters") or {},
        "ref_images": compiled.get("ref_images") or [],
    }


def _schema(workflows: Any | None, workflow_id: str) -> tuple[dict[str, Any] | None, str | None]:
    if workflows is None:
        return None, None
    try:
        detail = workflows.get(workflow_id)
        document = workflows.schema(workflow_id)
    except AppError:
        return None, None
    schema = document.get("schema") if isinstance(document, dict) else None
    version = detail.get("version")
    return schema if isinstance(schema, dict) else None, None if version is None else str(version)


def _dedupe(issues: list[dict[str, str]]) -> list[dict[str, str]]:
    seen: set[tuple[str, str, str]] = set()
    result: list[dict[str, str]] = []
    for item in issues:
        key = (item.get("code", ""), item.get("path", ""), item.get("message", ""))
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result
