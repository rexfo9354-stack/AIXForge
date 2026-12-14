"""对话 → 生产任务桥接（确定性意图识别）。

只识别「创建/生成 + 实体关键词」的明确生产请求，其余消息仍交给 LLM 闲聊：

- 参数齐全：返回计划，由 Web 层创建任务（会话与任务分离，FR-002）。
- 缺少关键参数：返回追问文案，不创建任务（FR-010）。

该模块不访问数据库，也不执行 UE 操作，便于单测。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

TEMPLATE_TEXTURE = "texture_to_ue_material_v1"
TEMPLATE_BLUEPRINT = "blueprint_setup_v1"
TEMPLATE_WIDGET = "widget_setup_v1"
TEMPLATE_GAMEPLAY = "gameplay_setup_v1"

DEFAULT_TEXTURE_WORKFLOW = "text2img_zimage"

_CREATE_VERBS = ("创建", "新建", "生成", "搭建", "制作", "做一个", "建一个", "帮我做", "帮我建")
_PATH_RE = re.compile(r"(/Game/[A-Za-z0-9_\-/]+)")
_QUOTED_RE = re.compile(r"[「“\"']([^」”\"']{1,64})[」”\"']")
_NAMED_RE = re.compile(r"(?:名为|名字叫|叫作|叫做)\s*[「“\"']?([A-Za-z0-9_]+)")
_BLUEPRINT_NAME_RE = re.compile(r"\b(BP_[A-Za-z0-9_]+)\b")
_WIDGET_NAME_RE = re.compile(r"\b(WBP_[A-Za-z0-9_]+)\b")
_ACTION_RE = re.compile(r"\b(IA_[A-Za-z0-9_]+)\b")
_MAPPING_RE = re.compile(r"\b(IMC_[A-Za-z0-9_]+)\b")
_DATATABLE_RE = re.compile(r"\b(DT_[A-Za-z0-9_]+)\b")
# GameplayTag 形如 Character.State.Dead（至少两段）
_TAG_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9]*(?:\.[A-Za-z0-9]+){1,})\b")

# ---- 三段串联视频识别 ----
# 聊天框上传参考图后，前端会把文件名以 [已上传参考图: a.png, b.png] 附加在消息末尾。
_UPLOAD_MARKER_RE = re.compile(r"\[已上传参考图[:：]\s*([^\]]*)\]")
# 分节符：单独一行的 ---，或行内以空格包围的 ---（如「。 --- 第二段」）
_SEGMENT_SPLIT_RE = re.compile(r"\n[ \t]*-{3,}[ \t]*\n|\s+-{3,}\s+")
# 首段里的指令性文字（说明/请求语句），不属于剧本本身
_INSTRUCTION_KEYWORDS = (
    "生成", "请用", "请将", "帮我", "提交", "剧本", "串联",
    "24秒", "24 秒", "参考图", "首帧用", "首帧用上传", "请把",
)
_SEGMENT_PREFIX_RE = re.compile(r"^第[一二三]段[:：,，\s]*|^段[123一二三][:：,，\s]*")
_VIDEO_INTENT_KEYWORDS = (
    "视频", "串联", "24秒", "24 秒", "三段", "8秒", "8 秒",
    "生成", "制作", "做一个", "帮我做", "成片", "镜头",
)


@dataclass
class ChatPlan:
    template: str
    parameters: dict[str, Any] = field(default_factory=dict)
    ue_target: dict[str, Any] = field(default_factory=dict)
    goal: str = ""


@dataclass
class ChatPlanDecision:
    plan: ChatPlan | None = None
    follow_up: str | None = None


def _has_create_verb(text: str) -> bool:
    lowered = text.lower()
    return any(verb in text or verb in lowered for verb in _CREATE_VERBS)


def _first_name(
    text: str, prefixed: re.Pattern[str], *, quoted: bool = True
) -> str | None:
    match = prefixed.search(text) or _NAMED_RE.search(text)
    if match:
        return match.group(1).strip()
    if quoted:
        for candidate in _QUOTED_RE.findall(text):
            value = candidate.strip()
            if value and not value.startswith("/") and " " not in value:
                return value
    return None


def _path_of(text: str) -> str | None:
    match = _PATH_RE.search(text)
    return match.group(1).rstrip("/") if match else None


def _blueprint(text: str) -> ChatPlanDecision:
    name = _first_name(text, _BLUEPRINT_NAME_RE)
    path = _path_of(text)
    if not name:
        return ChatPlanDecision(
            follow_up=(
                "创建蓝图还需要资产名称。请补充名称（例如 BP_Demo），"
                "也可以顺带说明父类（默认 Actor）和保存路径（默认 /Game/Generated/Blueprints）。"
            )
        )
    parameters: dict[str, Any] = {"name": name}
    if path:
        parameters["path"] = path
    return ChatPlanDecision(
        plan=ChatPlan(
            template=TEMPLATE_BLUEPRINT,
            parameters=parameters,
            ue_target={"content_path": path} if path else {},
            goal=f"搭建蓝图 {name}",
        )
    )


def _widget(text: str) -> ChatPlanDecision:
    name = _first_name(text, _WIDGET_NAME_RE)
    path = _path_of(text)
    if not name:
        return ChatPlanDecision(
            follow_up=(
                "创建 Widget 还需要资产名称。请补充名称（例如 WBP_HUD），"
                "默认保存到 /Game/Generated/UI。"
            )
        )
    parameters: dict[str, Any] = {"name": name}
    if path:
        parameters["path"] = path
    return ChatPlanDecision(
        plan=ChatPlan(
            template=TEMPLATE_WIDGET,
            parameters=parameters,
            ue_target={"content_path": path} if path else {},
            goal=f"搭建 Widget {name}",
        )
    )


def _gameplay(text: str) -> ChatPlanDecision:
    tags = _TAG_RE.findall(text)
    actions = _ACTION_RE.findall(text)
    mappings = _MAPPING_RE.findall(text)
    datatables = _DATATABLE_RE.findall(text)
    parameters: dict[str, Any] = {}
    if tags:
        parameters["tags"] = [{"name": tag} for tag in dict.fromkeys(tags)]
    if actions:
        parameters["input_actions"] = [{"name": name} for name in dict.fromkeys(actions)]
    if mappings:
        parameters["input_mappings"] = [{"name": name} for name in dict.fromkeys(mappings)]
    if datatables:
        parameters["datatables"] = [{"name": name} for name in dict.fromkeys(datatables)]
    if not parameters:
        return ChatPlanDecision(
            follow_up=(
                "配置 Gameplay 还需要具体条目。请给出名称，例如："
                "Tag `Character.State.Dead`、InputAction `IA_Jump`、"
                "InputMapping `IMC_Default` 或 DataTable `DT_Items`。"
            )
        )
    return ChatPlanDecision(
        plan=ChatPlan(
            template=TEMPLATE_GAMEPLAY,
            parameters=parameters,
            goal="配置 Gameplay 资产",
        )
    )


def _texture(text: str) -> ChatPlanDecision:
    prompt = next(
        (
            item.strip()
            for item in _QUOTED_RE.findall(text)
            if len(item.strip()) >= 4 and not item.strip().startswith("/")
        ),
        None,
    )
    workflow = next(
        (
            item
            for item in (
                "texture_seamless_v1",
                "roughness_map_v1",
                "height_map_v1",
                "normal_map_v1",
                DEFAULT_TEXTURE_WORKFLOW,
            )
            if item in text
        ),
        DEFAULT_TEXTURE_WORKFLOW,
    )
    if not prompt:
        return ChatPlanDecision(
            follow_up=(
                "生成纹理还需要画面描述（提示词）。请补充，例如："
                "「潮湿的灰色石砖，无缝平铺」；也可指定工作流（默认 "
                f"{DEFAULT_TEXTURE_WORKFLOW}）。"
            )
        )
    path = _path_of(text) or "/Game/Generated"
    return ChatPlanDecision(
        plan=ChatPlan(
            template=TEMPLATE_TEXTURE,
            parameters={"prompt": prompt},
            ue_target={"content_path": path},
            goal=f"生成纹理并创建材质（{workflow}）",
        )
    )


def _is_howto_question(text: str) -> bool:
    lowered = text.lower()
    return any(
        marker in text or marker in lowered
        for marker in ("怎么", "如何", "为什么", "教程", "是什么", "怎么用", "how to", "what is")
    )


def plan_video_chain(text: str) -> dict[str, Any] | None:
    """识别「参考图 + --- 三段分节剧本」的 24 秒串联请求（确定性，不依赖 LLM）。

    返回:
      None               — 不是串联请求，走后续规划 / LLM 对话
      {"error": msg}     — 是串联请求但参数不齐，msg 为追问文案
      {"parameters": …}  — 参数齐全，可直接创建 video_chain24 任务
    """
    raw = (text or "").strip()
    if not raw or not _UPLOAD_MARKER_RE.search(raw):
        return None
    if _is_howto_question(raw):
        return None
    lowered = raw.lower()
    if not any(k in raw or k in lowered for k in _VIDEO_INTENT_KEYWORDS):
        return None

    marker = _UPLOAD_MARKER_RE.search(raw)
    names = [
        n.strip()
        for n in re.split(r"[,，;；\s]+", marker.group(1))
        if n.strip()
    ]
    if len(names) not in (1, 4, 6):
        return {
            "error": (
                "三段串联的参考图数量应为 1 张（开场首帧，自动尾帧接缝）、"
                "4 张（K0-K3 相邻段共享接缝）或 6 张（每段独立首尾帧），"
                f"当前 {len(names)} 张。请调整创作框里的参考图后重新发送。"
            )
        }

    body = _UPLOAD_MARKER_RE.sub("", raw)
    parts = [p for p in _SEGMENT_SPLIT_RE.split(body) if p.strip()]
    if len(parts) != 3:
        return {
            "error": (
                "串联剧本需要用单独一行 --- 分成正好 3 段"
                f"（当前识别到 {len(parts)} 段）。请调整后重新发送。"
            )
        }

    def _clean(chunk: str) -> str:
        kept: list[str] = []
        for line in chunk.splitlines():
            t = _SEGMENT_PREFIX_RE.sub("", line.strip())
            if not t:
                continue
            # 首段常混入「请生成…」之类的指令语句，剔除；剧本正文保留
            if any(k in t for k in _INSTRUCTION_KEYWORDS):
                continue
            kept.append(t)
        return "，".join(kept) if kept else chunk.strip()

    prompts = [_clean(p) for p in parts]
    if not all(prompts):
        return {"error": "串联剧本存在空段落，请补全三段描述后重新发送。"}

    parameters: dict[str, Any] = {
        "chain_mode": "auto" if len(names) == 1 else "keyframe",
        "prompts": prompts,
    }
    if len(names) == 1:
        parameters["first_image"] = names[0]
    else:
        parameters["keyframes"] = names
    return {"parameters": parameters}


def plan_from_message(text: str) -> ChatPlanDecision | None:
    """识别生产意图；返回 None 表示交给 LLM 自由对话。"""
    raw = (text or "").strip()
    if not raw or not _has_create_verb(raw):
        return None
    if _is_howto_question(raw):
        return None
    lowered = raw.lower()

    if any(
        key in lowered
        for key in (
            "gameplay tag",
            "gameplaytag",
            "datatable",
            "data table",
            "数据表",
            "input action",
            "inputaction",
            "输入动作",
            "input mapping",
            "inputmapping",
            "输入映射",
        )
    ):
        return _gameplay(raw)
    if "蓝图" in raw or "blueprint" in lowered:
        return _blueprint(raw)
    if any(key in lowered for key in ("widget", "umg")) or "控件" in raw:
        return _widget(raw)
    if any(key in raw for key in ("纹理", "贴图", "材质")):
        return _texture(raw)
    return None


def resolve_workflow(decision: ChatPlanDecision) -> tuple[ChatPlan, str | None]:
    """返回 (计划, workflow_id)；仅纹理模板携带 workflow。"""
    assert decision.plan is not None
    workflow = DEFAULT_TEXTURE_WORKFLOW if decision.plan.template == TEMPLATE_TEXTURE else None
    for candidate in (
        "texture_seamless_v1",
        "roughness_map_v1",
        "height_map_v1",
        "normal_map_v1",
        DEFAULT_TEXTURE_WORKFLOW,
    ):
        if candidate in decision.plan.goal:
            workflow = candidate
            break
    return decision.plan, workflow
