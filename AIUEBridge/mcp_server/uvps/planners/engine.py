"""剧本到 UVPS Plan。模型输出先校验，失败只修复有限次数，然后才入库。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from chat_planner import plan_from_message, plan_video_chain
from uvps.planners.ollama import LlmResult, STORY_SCHEMA
from uvps.planners.quality import analyze
from uvps.planners.story_parser import has_shot_headers, parse_script
from uvps.planners.storyboard import build_plan, draft_from_payload
from uvps.schemas.plan import UvpsPlan

MAX_REPAIRS = 2
_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

SYSTEM_PROMPT = """你是短剧分镜规划器。只输出 JSON 对象，不要输出 SQL、Shell、Python 或生成任务。
字段只使用 characters、scenes、props、shots。
每个 shot 使用 sequence_label、start_seconds、end_seconds、size、camera、description、action、emotion、dialogue、speaker、environment、sfx。
时间单位是秒。无法判断的内容留空，不要编造资产 ID。"""


class LlmClient(Protocol):
    def complete(
        self,
        *,
        messages: list[dict[str, str]],
        schema: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> LlmResult: ...


@dataclass
class PlanOutcome:
    plan: UvpsPlan
    mode: str
    calls: list[LlmResult] = field(default_factory=list)


def plan_script(
    script: str,
    *,
    project_id: str,
    episode_id: str | None = None,
    client: LlmClient | None = None,
    use_llm: bool = True,
    include_characters: bool = True,
    include_scenes: bool = True,
    include_storyboard: bool = True,
    max_repairs: int = MAX_REPAIRS,
    timeout: float | None = None,
) -> PlanOutcome:
    fallback = _deterministic_bridge(script)
    if use_llm and client is not None:
        return _from_llm(
            script,
            project_id=project_id,
            episode_id=episode_id,
            client=client,
            include_characters=include_characters,
            include_scenes=include_scenes,
            include_storyboard=include_storyboard,
            fallback=fallback,
            max_repairs=max_repairs,
            timeout=timeout,
        )
    plan = _deterministic_plan(
        script,
        project_id=project_id,
        episode_id=episode_id,
        include_characters=include_characters,
        include_scenes=include_scenes,
        include_storyboard=include_storyboard,
        fallback=fallback,
    )
    return PlanOutcome(plan=plan, mode="deterministic", calls=[])


def _from_llm(
    script: str,
    *,
    project_id: str,
    episode_id: str | None,
    client: LlmClient,
    include_characters: bool,
    include_scenes: bool,
    include_storyboard: bool,
    fallback: dict[str, Any],
    max_repairs: int,
    timeout: float | None,
) -> PlanOutcome | None:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": script},
    ]
    calls: list[LlmResult] = []
    error = ""
    for attempt in range(max_repairs + 1):
        result = client.complete(messages=messages, schema=STORY_SCHEMA, timeout=timeout)
        result.attempt = attempt
        calls.append(result)
        if not result.ok:
            plan = _deterministic_plan(
                script,
                project_id=project_id,
                episode_id=episode_id,
                include_characters=include_characters,
                include_scenes=include_scenes,
                include_storyboard=include_storyboard,
                fallback=fallback,
            )
            return PlanOutcome(plan=plan, mode="deterministic", calls=calls)
        payload, error = extract_json(result.content)
        if payload is None:
            messages.append({"role": "assistant", "content": result.content[:4000]})
            messages.append({"role": "user", "content": f"上次输出无法解析：{error}。请只返回 JSON 对象。"})
            continue
        try:
            draft = draft_from_payload(payload)
            plan = build_plan(
                draft,
                project_id=project_id,
                episode_id=episode_id,
                script=script,
                include_characters=include_characters,
                include_scenes=include_scenes,
                include_storyboard=include_storyboard,
                fallback=fallback,
                mode="llm",
            )
        except (ValueError, TypeError) as exc:
            error = str(exc)
            messages.append({"role": "assistant", "content": result.content[:4000]})
            messages.append({"role": "user", "content": f"结构不符合要求：{error}。请只返回 JSON 对象。"})
            continue
        analyze(plan)
        return PlanOutcome(plan=plan, mode="llm", calls=calls)
    plan = _deterministic_plan(
        script,
        project_id=project_id,
        episode_id=episode_id,
        include_characters=include_characters,
        include_scenes=include_scenes,
        include_storyboard=include_storyboard,
        fallback=fallback,
    )
    return PlanOutcome(plan=plan, mode="deterministic", calls=calls)


def extract_json(text: str) -> tuple[dict[str, Any] | None, str]:
    raw = _FENCE_RE.sub("", (text or "").strip()).strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if match is None:
            return None, "模型输出不是 JSON"
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            return None, f"JSON 无法解析: {exc.msg}"
    if not isinstance(data, dict):
        return None, "JSON 根节点必须是对象"
    return data, ""


def _deterministic_plan(
    script: str,
    *,
    project_id: str,
    episode_id: str | None,
    include_characters: bool,
    include_scenes: bool,
    include_storyboard: bool,
    fallback: dict[str, Any],
) -> UvpsPlan:
    draft = parse_script(script)
    if include_storyboard and not has_shot_headers(script):
        prompts = _chain_prompts(fallback)
        if prompts:
            draft.shots = [_shot_from_prompt(text, index) for index, text in enumerate(prompts)]
    plan = build_plan(
        draft,
        project_id=project_id,
        episode_id=episode_id,
        script=script,
        include_characters=include_characters,
        include_scenes=include_scenes,
        include_storyboard=include_storyboard,
        fallback=fallback,
        mode="deterministic",
    )
    analyze(plan)
    return plan


def _deterministic_bridge(script: str) -> dict[str, Any]:
    chain = plan_video_chain(script)
    decision = plan_from_message(script)
    chat_plan = None
    follow_up = None
    if decision is not None:
        follow_up = decision.follow_up
        if decision.plan is not None:
            chat_plan = {
                "template": decision.plan.template,
                "goal": decision.plan.goal,
            }
    return {"video_chain": chain, "chat_plan": chat_plan, "follow_up": follow_up}


def _chain_prompts(fallback: dict[str, Any]) -> list[str]:
    chain = fallback.get("video_chain")
    if not isinstance(chain, dict):
        return []
    parameters = chain.get("parameters")
    if not isinstance(parameters, dict):
        return []
    prompts = parameters.get("prompts")
    if not isinstance(prompts, list):
        return []
    return [str(item) for item in prompts if str(item).strip()]


def _shot_from_prompt(text: str, index: int) -> dict:
    start = index * 8
    return {
        "sequence_label": f"1-{index + 1}",
        "start_seconds": start,
        "end_seconds": start + 8,
        "size": "",
        "camera": "",
        "description": text,
        "action": "",
        "emotion": "",
        "dialogue": "",
        "speaker": "",
        "environment": "",
        "sfx": "",
    }
