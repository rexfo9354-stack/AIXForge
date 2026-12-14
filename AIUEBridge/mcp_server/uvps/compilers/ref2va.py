"""MiniMax H3 Ref2VA 适配器。

把六段结构序列化成工作流唯一接受的 prompt 字符串。
不改工作流文件，也不调用会写回校验结果的注册接口。
"""

from __future__ import annotations

import re
from typing import Any

from uvps.compilers.references import ResolvedReference
from uvps.schemas.plan import UvpsPlan
from workflows.validator import prepare_parameters, validate_parameters

ADAPTER_ID = "minimax_h3_ref2vid"
TARGET_WORKFLOW_VERSION = "4"
_TOKEN_RE = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")
_SECTION_KEYS = (
    "subject_definitions",
    "summary",
    "retention_analysis",
    "detailed_description",
    "overall_soundscape",
    "non_diegetic_music",
)


class Ref2VAAdapter:
    adapter_id = ADAPTER_ID
    workflow_id = ADAPTER_ID
    target_workflow_version = TARGET_WORKFLOW_VERSION

    def describe(self) -> dict[str, Any]:
        return {
            "adapter_id": self.adapter_id,
            "workflow_id": self.workflow_id,
            "target_workflow_version": self.target_workflow_version,
            "media": ["video"],
            "max_reference_images": 8,
            "audio": "degraded",
            "limits": [
                "只编译一条 prompt 和 ref_images，六段结构写入这条 prompt",
                "登记的默认多图模式不会把第一张参考图写入首节点时，编译结果不可提交",
                "音频只写入提示词文本，不生成音频任务",
            ],
        }

    def compile(self, plan: UvpsPlan, bindings: list[ResolvedReference]) -> dict[str, str]:
        sections = {
            "subject_definitions": _subjects(plan, bindings),
            "summary": _summary(plan),
            "retention_analysis": _retention(plan),
            "detailed_description": _shots(plan),
            "overall_soundscape": _soundscape(plan),
            "non_diegetic_music": _music(plan),
        }
        sections["integrated_multimodal_description"] = _join(sections)
        return sections

    def validate_capability(
        self,
        plan: UvpsPlan,
        *,
        schema: dict[str, Any] | None,
        binding_count: int,
        registered_version: str | None,
    ) -> list[dict[str, str]]:
        issues: list[dict[str, str]] = []
        if _has_audio(plan):
            issues.append(
                _issue(
                    "AUDIO_UNSUPPORTED",
                    "warning",
                    "audio_design",
                    "当前适配器只编译视频提示词，音频内容写入提示词文本，不生成音频任务",
                )
            )
        if registered_version is not None and registered_version != self.target_workflow_version:
            issues.append(
                _issue(
                    "REGISTERED_VERSION_DIFFERS",
                    "warning",
                    "generation_settings.workflow_version",
                    f"适配器面向工作流 v{self.target_workflow_version}，当前登记版本是 {registered_version}",
                )
            )
        return issues

    def validate_output(
        self, output: dict[str, Any], schema: dict[str, Any] | None
    ) -> tuple[dict[str, Any], list[dict[str, str]]]:
        if not isinstance(schema, dict) or not schema:
            return output, [
                _issue("WORKFLOW_NOT_FOUND", "error", "generation_settings.workflow_id", "工作流 schema 不可用")
            ]
        parameters = {
            "prompt": output.get("integrated_multimodal_description") or "",
            "ref_images": list(output.get("ref_images") or []),
        }
        extra = output.get("workflow_parameters")
        if isinstance(extra, dict):
            for key, value in extra.items():
                if key not in parameters:
                    parameters[key] = value
        prepared, errors = prepare_parameters(schema, parameters)
        issues = [
            _issue(
                "WORKFLOW_PARAMETER_UNSUPPORTED",
                "error",
                str(item.get("path") or "parameters"),
                str(item.get("message") or "工作流不接受该参数"),
            )
            for item in errors
        ]
        if not issues:
            checked = validate_parameters(schema, prepared)
            issues.extend(
                _issue(
                    "WORKFLOW_PARAMETER_UNSUPPORTED",
                    "error",
                    str(item.get("path") or "parameters"),
                    str(item.get("message") or "工作流不接受该参数"),
                )
                for item in checked
            )
        prompt = str(prepared.get("prompt") or "")
        tokens = sorted(set(_TOKEN_RE.findall(prompt)))
        if tokens:
            issues.append(
                _issue(
                    "UNMAPPED_VARIABLE",
                    "error",
                    "parameters.prompt",
                    f"提示词含有未映射变量: {', '.join(tokens)}",
                )
            )
        output["parameters"] = prepared
        output["ref_images"] = list(prepared.get("ref_images") or [])
        return output, issues


def _subjects(plan: UvpsPlan, bindings: list[ResolvedReference]) -> str:
    if not bindings:
        return "无"
    lines: list[str] = []
    entities = {
        item.entity_id: item
        for item in plan.entities.characters + plan.entities.scenes + plan.entities.props
    }
    for item in bindings:
        entity = entities.get(item.entity_id)
        appearance = ""
        if entity is not None:
            raw = entity.attributes.get("appearance") or entity.attributes.get("description")
            if raw:
                appearance = f"{raw}的"
        lines.append(
            f"将 <Picture {item.index}> 中{appearance}{item.entity_name}定义为 <Subject {item.index}>。"
        )
    return "\n".join(lines)


def _summary(plan: UvpsPlan) -> str:
    intent = plan.creative_intent or {}
    for key in ("summary", "synopsis", "logline"):
        value = intent.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    lines = [shot.visual_description.strip() for shot in plan.episode_sequence.shots if shot.visual_description.strip()]
    return "\n".join(lines) if lines else "无"


def _retention(plan: UvpsPlan) -> str:
    if not plan.continuity_constraints:
        return "无"
    lines: list[str] = []
    for item in plan.continuity_constraints:
        entity_id = str(item.scope.get("entity_id") or "")
        shots = item.scope.get("shot_ids") or []
        where = f"，镜头 {'、'.join(str(shot) for shot in shots)}" if shots else ""
        target = f"{entity_id}：" if entity_id else ""
        lines.append(f"{item.type}：{target}{item.description}{where}")
    return "\n".join(lines)


def _shots(plan: UvpsPlan) -> str:
    if not plan.episode_sequence.shots:
        return "无"
    blocks: list[str] = []
    ordered = sorted(plan.episode_sequence.shots, key=lambda item: (item.sequence, item.time_range.start_ms))
    for shot in ordered:
        label = shot.sequence_label or shot.shot_id
        lines = [f"[{label}] {_seconds(shot.time_range.start_ms)}-{_seconds(shot.time_range.end_ms)}秒："]
        if shot.visual_description.strip():
            lines.append(shot.visual_description.strip())
        action = str(shot.action.get("description") or "").strip()
        if action:
            lines.append(action)
        if shot.dialogue_value:
            speaker = shot.speaker or "对白"
            lines.append(f"{speaker}：{shot.dialogue_value}")
        for line in shot.dialogue:
            if isinstance(line, dict) and (line.get("text") or line.get("line")):
                speaker = str(line.get("speaker") or shot.speaker or "对白")
                lines.append(f"{speaker}：{line.get('text') or line.get('line')}")
        blocks.append("\n".join(lines))
    return "\n".join(blocks)


def _soundscape(plan: UvpsPlan) -> str:
    lines: list[str] = []
    for shot in plan.episode_sequence.shots:
        for key in ("sfx", "ambience", "description"):
            value = shot.audio.get(key)
            if value:
                lines.append(str(value).strip())
        if shot.environment_description:
            lines.append(shot.environment_description.strip())
    return "\n".join(line for line in lines if line) or "无"


def _music(plan: UvpsPlan) -> str:
    lines: list[str] = []
    for item in plan.audio_design:
        if isinstance(item, str) and item.strip():
            lines.append(item.strip())
        elif isinstance(item, dict):
            value = item.get("music") or item.get("description") or item.get("prompt")
            if value:
                lines.append(str(value).strip())
    return "\n".join(lines) or "无"


def _has_audio(plan: UvpsPlan) -> bool:
    if _music(plan) != "无":
        return True
    return any(
        any(shot.audio.get(key) for key in ("sfx", "ambience", "description"))
        for shot in plan.episode_sequence.shots
    )


def _join(sections: dict[str, str]) -> str:
    return "\n\n".join(f"{key}:\n{sections[key]}" for key in _SECTION_KEYS)


def _seconds(value: int) -> str:
    seconds = value / 1000
    if seconds.is_integer():
        return str(int(seconds))
    return f"{seconds:.3f}".rstrip("0").rstrip(".")


def _issue(code: str, severity: str, path: str, message: str) -> dict[str, str]:
    return {"code": code, "severity": severity, "path": path, "message": message}
