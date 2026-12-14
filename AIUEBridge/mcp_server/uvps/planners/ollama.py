"""一次 Ollama 调用的结果。不写数据库。"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from config import AppConfig, get_ollama_model

STORY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "characters": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "appearance": {"type": "string"},
                },
            },
        },
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                },
            },
        },
        "props": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                },
            },
        },
        "shots": {"type": "array"},
    },
}


@dataclass
class LlmResult:
    ok: bool
    content: str = ""
    model: str = ""
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    tokens_known: bool = False
    duration_ms: int = 0
    error: str | None = None
    attempt: int = 0
    raw: dict[str, Any] = field(default_factory=dict)


class OllamaLlmClient:
    """与 Agent 相同的 /api/chat 调用方式。不进入旧聊天会话，也不提交生成任务。"""

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def complete(
        self,
        *,
        messages: list[dict[str, str]],
        schema: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> LlmResult:
        payload: dict[str, Any] = {
            "model": get_ollama_model(),
            "messages": messages,
            "stream": False,
            "options": {"temperature": 0.2},
        }
        if schema is not None:
            payload["format"] = schema
        started = time.perf_counter()
        try:
            with httpx.Client(timeout=timeout or self.config.ollama_timeout, trust_env=False) as client:
                response = client.post(f"{self.config.ollama_url}/api/chat", json=payload)
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPError as exc:
            return LlmResult(
                ok=False,
                error=f"Ollama 不可用: {exc}",
                duration_ms=_elapsed(started),
                model=get_ollama_model(),
            )
        if not isinstance(data, dict):
            return LlmResult(ok=False, error="Ollama 返回不是对象", duration_ms=_elapsed(started))
        message = data.get("message") if isinstance(data.get("message"), dict) else {}
        content = str(message.get("content") or "")
        prompt = data.get("prompt_eval_count")
        output = data.get("eval_count")
        known = prompt is not None or output is not None
        return LlmResult(
            ok=True,
            content=content,
            model=str(data.get("model") or get_ollama_model()),
            prompt_tokens=int(prompt) if prompt is not None else None,
            completion_tokens=int(output) if output is not None else None,
            tokens_known=known,
            duration_ms=_elapsed(started),
            raw=data,
        )


def _elapsed(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)
