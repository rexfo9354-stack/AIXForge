"""AIUEBridge 对话 Agent — CLI 与 Web 共用。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

import httpx

from config import AppConfig, get_config, get_ollama_model, pin_ollama_model, sync_ollama_model, is_ollama_model_pinned
from tools_schema import AGENT_TOOL_DEFINITIONS, BACKEND_TOOL_NAMES
from ue_bridge_client import UEBridgeClient


# 会创建真实任务的工具：同一轮对话内只执行一次，避免模型重复调用导致重复提交。
SUBMIT_TOOL_NAMES = frozenset({"run_production_template", "run_comfyui_workflow", "run_blender_job"})


@dataclass
class ToolExecution:
    tool: str
    params: dict[str, Any]
    result: dict[str, Any]
    success: bool


@dataclass
class ChatResponse:
    reply: str
    tool_executions: list[ToolExecution] = field(default_factory=list)
    error: str | None = None


class ChatSession:
    def __init__(self, session_id: str | None = None, config: AppConfig | None = None):
        self.session_id = session_id or str(uuid4())
        self.config = config or get_config()
        self.ue_client = UEBridgeClient(self.config.ue_bridge_url, self.config.ue_bridge_timeout)
        # 服务端生产能力桥接：由 Web 层注入，把生产请求转成任务（不直接操作 UE）。
        self.production_hook: Any = None
        # ComfyUI / Blender 等后端能力桥接：由 Web 层注入，按工具名分发。
        self.backend_hook: Any = None
        self.messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.config.system_prompt}
        ]

    def reset(self) -> None:
        self.messages = [{"role": "system", "content": self.config.system_prompt}]

    def chat(self, user_message: str) -> ChatResponse:
        self.messages.append({"role": "user", "content": user_message})
        executions: list[ToolExecution] = []

        try:
            reply = self._process_loop(executions)
            self.messages.append({"role": "assistant", "content": reply})
            return ChatResponse(reply=reply, tool_executions=executions)
        except httpx.HTTPError as exc:
            self.messages.pop()
            return ChatResponse(reply="", error=f"Ollama 请求失败: {exc}")

    def _ollama_chat(self, tools: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": get_ollama_model(),
            "messages": self.messages,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools

        with httpx.Client(timeout=self.config.ollama_timeout, trust_env=False) as client:
            resp = client.post(f"{self.config.ollama_url}/api/chat", json=payload)
            resp.raise_for_status()
            data = resp.json()
        self._record_token_usage(data, tools=bool(tools))
        return data

    def _record_token_usage(self, data: dict[str, Any], *, tools: bool) -> None:
        """把 Ollama 返回的 usage 记入 token 台账；失败不影响对话。"""
        try:
            from observability.token_usage import get_token_store

            prompt_tokens = int(data.get("prompt_eval_count") or 0)
            output_tokens = int(data.get("eval_count") or 0)
            if prompt_tokens == 0 and output_tokens == 0:
                return
            get_token_store().record(
                model=data.get("model") or get_ollama_model(),
                source="agent_tools" if tools else "chat",
                session_id=self.session_id,
                round_index=len(self.messages),
                prompt_tokens=prompt_tokens,
                output_tokens=output_tokens,
                prompt_ms=float(data.get("prompt_eval_duration") or 0) / 1e6,
                eval_ms=float(data.get("eval_duration") or 0) / 1e6,
                total_ms=float(data.get("total_duration") or 0) / 1e6,
            )
        except Exception:  # noqa: BLE001 - 台账失败静默降级
            pass

    @staticmethod
    def _normalize_tool_call_obj(obj: Any) -> tuple[str, dict[str, Any]] | None:
        """兼容多种模型伪工具调用 JSON：tool/params、name/arguments、function 包装。"""
        if not isinstance(obj, dict):
            return None

        # {"function": {"name": "...", "arguments": {...}}}
        if isinstance(obj.get("function"), dict):
            obj = obj["function"]

        name = obj.get("name") or obj.get("tool") or obj.get("tool_name")
        if not name or not isinstance(name, str):
            return None

        raw_args = obj.get("arguments", obj.get("params", obj.get("parameters", {})))
        if isinstance(raw_args, str):
            try:
                params = json.loads(raw_args) if raw_args.strip() else {}
            except json.JSONDecodeError:
                params = {}
        elif isinstance(raw_args, dict):
            params = raw_args
        else:
            params = {}
        return name.strip(), params

    @staticmethod
    def _iter_json_objects(text: str) -> list[str]:
        """按括号配对提取文本中的顶层 JSON 对象，支持任意层嵌套。"""
        objects: list[str] = []
        depth = 0
        start = -1
        in_string = False
        escaped = False
        for index, char in enumerate(text):
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == "{":
                if depth == 0:
                    start = index
                depth += 1
            elif char == "}" and depth:
                depth -= 1
                if depth == 0 and start >= 0:
                    objects.append(text[start : index + 1])
                    start = -1
        return objects

    @classmethod
    def _extract_json_tool_call(cls, text: str) -> tuple[str, dict[str, Any]] | None:
        """从模型纯文本回复中提取工具调用（当 Ollama 未返回 structured tool_calls 时）。"""
        if not text or not text.strip():
            return None

        # 优先匹配完整 JSON 对象（含 name/arguments 或 tool/params）
        candidates = cls._iter_json_objects(text)
        fenced = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
        candidates.extend(fenced)

        for raw in candidates:
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue
            parsed = cls._normalize_tool_call_obj(obj)
            if parsed:
                return parsed

        # 兼容：ronics {"name":"scan_blueprint_assets","arguments":{...}}
        loose = re.search(
            r'(?:ronics|tool_call|function_call)?\s*'
            r'\{\s*"name"\s*:\s*"([^"]+)"\s*,\s*"arguments"\s*:\s*(\{.*?\})\s*\}',
            text,
            re.DOTALL | re.IGNORECASE,
        )
        if loose:
            try:
                return loose.group(1).strip(), json.loads(loose.group(2))
            except json.JSONDecodeError:
                pass

        legacy = re.search(
            r'\{\s*"tool"\s*:\s*"([^"]+)"\s*,\s*"params"\s*:\s*(\{.*?\})\s*\}',
            text,
            re.DOTALL,
        )
        if legacy:
            try:
                return legacy.group(1).strip(), json.loads(legacy.group(2))
            except json.JSONDecodeError:
                pass

        return None

    def _run_tool(self, tool_name: str, params: dict[str, Any], executions: list[ToolExecution]) -> dict[str, Any]:
        if tool_name == "run_production_template":
            result = self._run_production(params)
        elif tool_name in BACKEND_TOOL_NAMES:
            result = self._run_backend(tool_name, params)
        else:
            result = self.ue_client.execute(tool_name, params)
        executions.append(
            ToolExecution(
                tool=tool_name,
                params=params,
                result=result,
                success=bool(result.get("success")),
            )
        )
        return result

    def _run_production(self, params: dict[str, Any]) -> dict[str, Any]:
        if self.production_hook is None:
            return {"success": False, "error": "任务系统未启用，无法创建生产任务"}
        try:
            return self.production_hook(params)
        except Exception as exc:  # noqa: BLE001 - 工具边界兜底，返回给模型继续对话
            return {"success": False, "error": str(exc) or exc.__class__.__name__}

    def _run_backend(self, tool_name: str, params: dict[str, Any]) -> dict[str, Any]:
        if self.backend_hook is None:
            return {"success": False, "error": "ComfyUI/Blender 后端能力未启用"}
        try:
            return self.backend_hook(tool_name, params or {})
        except Exception as exc:  # noqa: BLE001 - 工具边界兜底，返回给模型继续对话
            return {"success": False, "error": str(exc) or exc.__class__.__name__}

    @staticmethod
    def _tool_signature(tool_name: str, params: dict[str, Any]) -> str:
        return json.dumps(
            {"tool": tool_name, "params": params or {}},
            sort_keys=True,
            ensure_ascii=False,
            default=str,
        )

    @staticmethod
    def _summarize_tool_result(tool_name: str, result: dict[str, Any]) -> str:
        """工具已执行过时直接给用户结果，避免模型重复调用直到耗尽轮数。"""
        if result.get("success"):
            data = result.get("data") if isinstance(result.get("data"), dict) else {}
            if tool_name == "list_comfyui_workflows":
                items = data.get("workflows") or []
                ids = [str(item.get("workflow_id")) for item in items if item.get("workflow_id")]
                suffix = f"：{', '.join(ids[:8])}" if ids else ""
                return f"已执行 {tool_name}：共 {len(items)} 个工作流{suffix}"
            if tool_name == "blender_live_status":
                if not data.get("ok"):
                    return (
                        "Blender 实时桥不可用："
                        + str(data.get("message") or data.get("error_code") or "未知原因")
                    )
                return (
                    f"Blender 实时桥已连接：Blender {data.get('blender') or '?'}，"
                    f"文件 {data.get('file') or '(未保存)'}"
                )
            if tool_name == "blender_live_scene":
                counts = data.get("counts") if isinstance(data.get("counts"), dict) else {}
                return (
                    f"已读取 Blender 场景：{counts.get('objects', '?')} 个对象，"
                    f"网格 {counts.get('meshes', '?')}，材质 {counts.get('materials', '?')}"
                )
            if tool_name == "blender_live_apply":
                return str(result.get("message") or "已完成 Blender 操作")
            if tool_name == "blender_live_exec":
                stdout = str(data.get("stdout") or "").strip()
                return "已执行 Python 代码" + (f"：{stdout[:200]}" if stdout else "")
            if tool_name == "get_blender_status":
                if not data.get("configured"):
                    return f"已执行 {tool_name}：Blender 未配置"
                state = "可用" if data.get("ok") else "不可用"
                return f"已执行 {tool_name}：Blender {state}，版本 {data.get('version') or '未知'}"
            if tool_name == "get_task_progress":
                return (
                    f"已执行 {tool_name}：状态 {data.get('status')}，"
                    f"进度 {data.get('percent')}%"
                )
            if tool_name in {"get_comfyui_progress", "get_blender_progress"}:
                return (
                    f"已执行 {tool_name}：状态 {data.get('status') or data.get('state')}，"
                    f"进度 {data.get('percent')}%"
                )
            message = str(result.get("message") or "已完成").strip()
            details: list[str] = []
            for key, label in (
                ("actor_label", "Actor"),
                ("material_path", "材质"),
                ("asset_path", "资产"),
                ("task_id", "任务"),
            ):
                value = result.get(key) or data.get(key)
                if value:
                    details.append(f"{label}={value}")
            suffix = f"（{'，'.join(details)}）" if details else ""
            return f"已执行 {tool_name}：{message}{suffix}"
        reason = result.get("message") or result.get("error") or result.get("error_code") or "未知错误"
        return f"{tool_name} 执行失败：{reason}"

    def _process_loop(self, executions: list[ToolExecution]) -> str:
        executed_signatures: dict[str, dict[str, Any]] = {}
        # 同一轮内提交类工具只允许真正执行一次，避免小模型重复调用造成重复任务。
        submitted: dict[str, dict[str, Any]] = {}
        for _ in range(self.config.max_tool_rounds):
            response = self._ollama_chat(tools=AGENT_TOOL_DEFINITIONS)
            message = response.get("message", {})
            tool_calls = message.get("tool_calls") or []

            if tool_calls:
                self.messages.append(message)
                for call in tool_calls:
                    fn = call.get("function", {})
                    tool_name = fn.get("name", "")
                    raw_args = fn.get("arguments", "{}")
                    try:
                        params = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    except json.JSONDecodeError:
                        params = {}
                    signature = self._tool_signature(tool_name, params)
                    if signature in executed_signatures:
                        return self._summarize_tool_result(tool_name, executed_signatures[signature])
                    if tool_name in SUBMIT_TOOL_NAMES and tool_name in submitted:
                        result = {**submitted[tool_name], "note": "本轮已提交过，无需重复提交"}
                    else:
                        result = self._run_tool(tool_name, params, executions)
                    executed_signatures[signature] = result
                    if tool_name in SUBMIT_TOOL_NAMES and result.get("success") and result.get("task_id"):
                        submitted.setdefault(tool_name, result)
                    self.messages.append(
                        {"role": "tool", "content": json.dumps(result, ensure_ascii=False)}
                    )
                continue

            content = message.get("content", "") or ""
            if content:
                parsed = self._extract_json_tool_call(content)
                if parsed:
                    tool_name, params = parsed
                    # 模型把工具调用写进了正文（如 qwen 输出 "ronics {\"name\":...}"）
                    signature = self._tool_signature(tool_name, params)
                    if signature in executed_signatures:
                        return self._summarize_tool_result(tool_name, executed_signatures[signature])
                    if tool_name in SUBMIT_TOOL_NAMES and tool_name in submitted:
                        result = {**submitted[tool_name], "note": "本轮已提交过，无需重复提交"}
                    else:
                        result = self._run_tool(tool_name, params, executions)
                    executed_signatures[signature] = result
                    if tool_name in SUBMIT_TOOL_NAMES and result.get("success") and result.get("task_id"):
                        submitted.setdefault(tool_name, result)
                    self.messages.append(
                        {
                            "role": "assistant",
                            "content": f"调用工具 {tool_name}",
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": tool_name,
                                        "arguments": params,
                                    }
                                }
                            ],
                        }
                    )
                    self.messages.append(
                        {
                            "role": "tool",
                            "content": json.dumps(result, ensure_ascii=False),
                        }
                    )
                    continue
                return content.strip()

            return "（模型未返回内容）"

        return "（达到最大工具调用轮数，请简化请求后重试）"


class SessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, ChatSession] = {}

    def get_or_create(self, session_id: str | None = None) -> ChatSession:
        if session_id and session_id in self._sessions:
            return self._sessions[session_id]
        session = ChatSession(session_id)
        self._sessions[session.session_id] = session
        return session

    def reset(self, session_id: str) -> ChatSession | None:
        session = self._sessions.get(session_id)
        if session:
            session.reset()
        return session

    def clear_all(self) -> None:
        self._sessions.clear()


def check_ollama(config: AppConfig | None = None) -> dict[str, Any]:
    cfg = config or get_config()
    limit = max(0.2, float(cfg.ollama_timeout))
    timeout = httpx.Timeout(
        connect=min(2.0, limit),
        read=min(5.0, limit),
        write=min(2.0, limit),
        pool=min(2.0, limit),
    )
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            tags_resp = client.get(f"{cfg.ollama_url}/api/tags")
            tags_resp.raise_for_status()
            tags_data = tags_resp.json()
            models = [m.get("name", "") for m in tags_data.get("models", []) if m.get("name")]

            running_models: list[str] = []
            try:
                ps_resp = client.get(f"{cfg.ollama_url}/api/ps")
                if ps_resp.status_code == 200:
                    ps_data = ps_resp.json()
                    running_models = [
                        m.get("name", "") for m in ps_data.get("models", []) if m.get("name")
                    ]
            except httpx.HTTPError:
                pass

            active_model = sync_ollama_model(models, running_models)

            return {
                "ok": True,
                "models": models,
                "running_models": running_models,
                "active_model": active_model,
                "configured_model": cfg.ollama_model,
                "pinned": is_ollama_model_pinned(),
            }
    except httpx.HTTPError as exc:
        return {"ok": False, "error": str(exc)}


def load_ollama_model(model: str, config: AppConfig | None = None) -> dict[str, Any]:
    """预加载 Ollama 模型到内存（等效于 ollama run <model> 的加载阶段）。"""
    cfg = config or get_config()
    model = model.strip()
    if not model:
        return {"ok": False, "error": "模型名不能为空"}

    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "ping"}],
        "stream": False,
        "keep_alive": cfg.ollama_keep_alive,
        "options": {"num_predict": 1},
    }

    try:
        with httpx.Client(timeout=cfg.ollama_timeout, trust_env=False) as client:
            resp = client.post(f"{cfg.ollama_url}/api/chat", json=payload)
            resp.raise_for_status()
            data = resp.json()
            try:
                from observability.token_usage import get_token_store

                pt = int(data.get("prompt_eval_count") or 0)
                ot = int(data.get("eval_count") or 0)
                if pt or ot:
                    get_token_store().record(
                        model=model,
                        source="warmup",
                        prompt_tokens=pt,
                        output_tokens=ot,
                        prompt_ms=float(data.get("prompt_eval_duration") or 0) / 1e6,
                        eval_ms=float(data.get("eval_duration") or 0) / 1e6,
                        total_ms=float(data.get("total_duration") or 0) / 1e6,
                    )
            except Exception:  # noqa: BLE001
                pass
            return {
                "ok": True,
                "model": model,
                "loaded": True,
                "keep_alive": cfg.ollama_keep_alive,
                "load_duration_ms": data.get("load_duration"),
                "total_duration_ms": data.get("total_duration"),
            }
    except httpx.HTTPError as exc:
        return {"ok": False, "model": model, "error": str(exc)}


def unload_ollama_model(model: str, config: AppConfig | None = None) -> dict[str, Any]:
    """从 Ollama 内存卸载模型（keep_alive=0）。"""
    cfg = config or get_config()
    model = model.strip()
    if not model:
        return {"ok": False, "error": "模型名不能为空"}

    payload = {
        "model": model,
        "prompt": "",
        "stream": False,
        "keep_alive": 0,
    }

    try:
        with httpx.Client(timeout=cfg.ollama_timeout, trust_env=False) as client:
            resp = client.post(f"{cfg.ollama_url}/api/generate", json=payload)
            resp.raise_for_status()
            return {"ok": True, "model": model, "loaded": False, "unloaded": True}
    except httpx.HTTPError as exc:
        return {"ok": False, "model": model, "error": str(exc)}


def delete_ollama_model(model: str, config: AppConfig | None = None) -> dict[str, Any]:
    """从本机删除 Ollama 模型（等效 ollama rm）。"""
    cfg = config or get_config()
    model = model.strip()
    if not model:
        return {"ok": False, "error": "模型名不能为空"}

    try:
        with httpx.Client(timeout=120.0, trust_env=False) as client:
            resp = client.request(
                "DELETE",
                f"{cfg.ollama_url}/api/delete",
                json={"name": model},
            )
            resp.raise_for_status()
            return {"ok": True, "model": model, "deleted": True}
    except httpx.HTTPError as exc:
        return {"ok": False, "model": model, "error": str(exc)}


def check_ue(config: AppConfig | None = None) -> dict[str, Any]:
    cfg = config or get_config()
    client = UEBridgeClient(cfg.ue_bridge_url, cfg.ue_bridge_timeout)
    try:
        health = client.health()
        return {"ok": client.is_available(), "health": health}
    except httpx.HTTPError as exc:
        return {"ok": False, "error": str(exc)}


async def iter_ollama_pull(model: str, config: AppConfig | None = None):
    """流式转发 Ollama /api/pull 进度（NDJSON 行）。"""
    cfg = config or get_config()
    model = model.strip()
    if not model:
        yield json.dumps({"error": "模型名不能为空"}, ensure_ascii=False) + "\n"
        return

    timeout = httpx.Timeout(
        connect=10.0, read=cfg.ollama_pull_timeout, write=30.0, pool=10.0
    )
    try:
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            async with client.stream(
                "POST",
                f"{cfg.ollama_url}/api/pull",
                json={"name": model, "stream": True},
            ) as resp:
                if resp.status_code != 200:
                    body = (await resp.aread()).decode("utf-8", errors="replace")
                    yield json.dumps(
                        {"error": body or f"Ollama 返回 HTTP {resp.status_code}"},
                        ensure_ascii=False,
                    ) + "\n"
                    return
                async for line in resp.aiter_lines():
                    if line.strip():
                        yield line + "\n"
    except httpx.HTTPError as exc:
        yield json.dumps({"error": str(exc)}, ensure_ascii=False) + "\n"
