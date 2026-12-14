"""分镜结构检查。只读 Plan，不修改业务项目，也不提交生成任务。"""

from __future__ import annotations

from uvps.schemas.plan import UvpsPlan


def analyze(plan: UvpsPlan) -> list[dict]:
    issues: list[dict] = []
    names = {item.name for item in plan.entities.characters if item.name}
    if not plan.entities.characters:
        issues.append(_issue("CHARACTER_MISSING", "warning", "entities.characters", "没有识别到角色"))
    if not plan.entities.scenes:
        issues.append(_issue("SCENE_MISSING", "warning", "entities.scenes", "没有识别到场景"))
    shots = plan.episode_sequence.shots
    if not shots:
        issues.append(_issue("STORYBOARD_GAP", "warning", "episode_sequence.shots", "没有生成分镜"))
        plan.validation = {"status": "warnings", "issues": issues}
        return issues
    ordered = sorted(shots, key=lambda item: (item.time_range.start_ms, item.sequence))
    previous_end: int | None = None
    for shot in ordered:
        path = f"episode_sequence.shots[{shot.shot_id}]"
        action = str(shot.action.get("description") or "").strip()
        if not action:
            issues.append(_issue("ACTION_UNCLEAR", "warning", f"{path}.action", "动作描述不明确"))
        dialogue = str(shot.dialogue_value or "").strip()
        if dialogue and not (shot.speaker or "").strip():
            issues.append(_issue("DIALOGUE_SPEAKER_MISSING", "warning", f"{path}.speaker", "对白没有说话人"))
        if shot.speaker and names and shot.speaker not in names:
            issues.append(
                _issue(
                    "CHARACTER_MISSING",
                    "warning",
                    f"{path}.speaker",
                    f"说话人「{shot.speaker}」不在角色列表中",
                )
            )
        start = shot.time_range.start_ms
        end = shot.time_range.end_ms
        if end <= start:
            issues.append(_issue("TIME_INVALID", "error", f"{path}.time_range", "镜头结束时间不晚于开始时间"))
        if previous_end is not None:
            if start < previous_end:
                issues.append(_issue("TIME_OVERLAP", "error", f"{path}.time_range", "镜头时间与上一镜头重叠"))
            elif start - previous_end > 500:
                issues.append(_issue("STORYBOARD_GAP", "warning", f"{path}.time_range", "镜头之间存在明显断层"))
        previous_end = end
    for item in plan.extensions.get("unrecognized") or []:
        issues.append(
            _issue(
                "UNRECOGNIZED_FIELD",
                "warning",
                str(item.get("path") or "extensions.unrecognized"),
                "模型输出了未映射字段，已保留标记、未执行",
            )
        )
    status = "passed"
    if any(item["severity"] == "error" for item in issues):
        status = "failed"
    elif issues:
        status = "warnings"
    plan.validation = {"status": status, "issues": issues}
    return issues


def _issue(code: str, severity: str, path: str, message: str) -> dict:
    return {"code": code, "severity": severity, "path": path, "message": message}
