"""从剧本正文做确定性解析。不调用模型。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_SCENE_RE = re.compile(r"^(?:场景|地点)\s*[:：]\s*(.+)$")
_CAST_RE = re.compile(r"^(?:人物|角色)\s*[:：]\s*(.+)$")
_PROP_RE = re.compile(r"^道具\s*[:：]\s*(.+)$")
_SHOT_RE = re.compile(
    r"^镜头\s*([0-9]+(?:-[0-9]+)?)\s*[|｜]\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)秒?"
    r"\s*[|｜]\s*([^|｜]+?)\s*[|｜]\s*(.+)$"
)
_FIELD_RE = re.compile(r"^(描述|动作|情绪|对白|台词|说话人|环境|音效)\s*[:：]\s*(.*)$")
_SPEAKER_RE = re.compile(r"^(.{1,12}?)\s*[:：]\s*(.+)$")
_SPLIT_RE = re.compile(r"[、,，/]|和")
_FIELD_LABELS = {"描述", "动作", "情绪", "对白", "台词", "说话人", "环境", "音效", "场景", "地点", "人物", "角色", "道具", "镜头"}


@dataclass
class StoryDraft:
    characters: list[dict] = field(default_factory=list)
    scenes: list[dict] = field(default_factory=list)
    props: list[dict] = field(default_factory=list)
    shots: list[dict] = field(default_factory=list)
    unrecognized: list[dict] = field(default_factory=list)


def has_shot_headers(text: str) -> bool:
    return any(_SHOT_RE.match(line.strip()) for line in (text or "").splitlines())


def parse_script(text: str) -> StoryDraft:
    draft = StoryDraft()
    current: dict | None = None
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("---"):
            continue
        shot = _SHOT_RE.match(line)
        if shot:
            if current is not None:
                draft.shots.append(current)
            current = {
                "sequence_label": shot.group(1),
                "start_seconds": float(shot.group(2)),
                "end_seconds": float(shot.group(3)),
                "size": shot.group(4).strip(),
                "camera": shot.group(5).strip(),
                "description": "",
                "action": "",
                "emotion": "",
                "dialogue": "",
                "speaker": "",
                "environment": "",
                "sfx": "",
            }
            continue
        field_match = _FIELD_RE.match(line)
        if current is not None and field_match:
            _apply_field(current, field_match.group(1), field_match.group(2).strip())
            continue
        if current is None and _SCENE_RE.match(line):
            draft.scenes.append({"name": _SCENE_RE.match(line).group(1).strip(), "description": ""})
            continue
        if current is None and _CAST_RE.match(line):
            for name in _names(_CAST_RE.match(line).group(1)):
                draft.characters.append({"name": name, "appearance": ""})
            continue
        if current is None and _PROP_RE.match(line):
            for name in _names(_PROP_RE.match(line).group(1)):
                draft.props.append({"name": name, "description": ""})
            continue
        spoken = _SPEAKER_RE.match(line)
        if spoken and spoken.group(1) not in _FIELD_LABELS:
            name = spoken.group(1).strip()
            if not any(item["name"] == name for item in draft.characters):
                draft.characters.append({"name": name, "appearance": ""})
            if current is not None and not current.get("dialogue"):
                current["speaker"] = name
                current["dialogue"] = spoken.group(2).strip()
    if current is not None:
        draft.shots.append(current)
    if not draft.shots:
        draft.shots = _paragraph_shots(text)
    return draft


def _apply_field(shot: dict, label: str, value: str) -> None:
    if label == "描述":
        shot["description"] = value
    elif label == "动作":
        shot["action"] = value
    elif label == "情绪":
        shot["emotion"] = value
    elif label in {"对白", "台词"}:
        speaker, dialogue = _split_speaker(value)
        shot["dialogue"] = dialogue
        if speaker and not shot.get("speaker"):
            shot["speaker"] = speaker
    elif label == "说话人":
        shot["speaker"] = value
    elif label == "环境":
        shot["environment"] = value
    elif label == "音效":
        shot["sfx"] = value


def _split_speaker(value: str) -> tuple[str, str]:
    match = _SPEAKER_RE.match(value)
    if not match or match.group(1) in _FIELD_LABELS:
        return "", value
    return match.group(1).strip(), match.group(2).strip()


def _names(text: str) -> list[str]:
    return [item.strip() for item in _SPLIT_RE.split(text) if item.strip()]


def _paragraph_shots(text: str) -> list[dict]:
    chunks = [chunk.strip() for chunk in re.split(r"\n\s*\n", text or "") if chunk.strip()]
    shots: list[dict] = []
    shot_index = 0
    for chunk in chunks:
        if chunk.startswith(("场景", "人物", "角色", "道具", "地点")):
            continue
        start = shot_index * 4
        shot_index += 1
        shots.append(
            {
                "sequence_label": f"1-{shot_index}",
                "start_seconds": start,
                "end_seconds": start + 4,
                "size": "",
                "camera": "",
                "description": chunk,
                "action": "",
                "emotion": "",
                "dialogue": "",
                "speaker": "",
                "environment": "",
                "sfx": "",
            }
        )
    return shots
