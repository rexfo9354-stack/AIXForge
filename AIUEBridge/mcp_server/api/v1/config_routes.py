"""v1 配置与存储目录路由（仅本机可写）。"""

from __future__ import annotations

import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from api.v1.http_utils import ok, require_loopback
from api.v1.services import V1Services
from config import get_ollama_model, reload_config
from observability.errors import AppError
from security.paths import write_bytes_atomic

ENV_PATH = Path(__file__).resolve().parents[2] / ".env"


class ConfigUpdateRequest(BaseModel):
    ue_url: str | None = Field(default=None, max_length=300)
    comfyui_url: str | None = Field(default=None, max_length=300)
    ollama_url: str | None = Field(default=None, max_length=300)
    ollama_model: str | None = Field(default=None, max_length=200)
    data_root: str | None = Field(default=None, max_length=1024)


def _validate_url(value: str, label: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise AppError(400, "CONFIG_INVALID", f"{label} 必须是 http(s) URL")
    return value.rstrip("/")


def _update_env(path: Path, updates: dict[str, str]) -> None:
    lines: list[str] = []
    if path.exists():
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    seen: set[str] = set()
    output: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            output.append(line)
            continue
        key = stripped.split("=", 1)[0].strip()
        if key in updates:
            output.append(f"{key}={updates[key]}")
            seen.add(key)
        else:
            output.append(line)
    for key, value in updates.items():
        if key not in seen:
            output.append(f"{key}={value}")
    content = "\n".join(output).rstrip("\n") + "\n"
    if path.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        shutil.copy2(path, path.with_name(f".env.bak-{stamp}"))
    write_bytes_atomic(path, content.encode("utf-8"))


def build_router(services: V1Services) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["config"])

    @router.get("/config")
    async def get_public_config():
        cfg = services.config
        payload = cfg.public_dict()
        payload["ollama_model_active"] = get_ollama_model()
        payload["db_path"] = cfg.db_path
        payload["scheduler_enabled"] = cfg.scheduler_enabled
        return ok(payload)

    @router.put("/config")
    async def update_config(body: ConfigUpdateRequest, request: Request):
        require_loopback(request)
        updates: dict[str, str] = {}
        restart_required = False
        if body.ue_url is not None:
            updates["UE_BRIDGE_URL"] = _validate_url(body.ue_url.strip(), "UE_BRIDGE_URL")
        if body.comfyui_url is not None:
            updates["COMFYUI_URL"] = _validate_url(body.comfyui_url.strip(), "COMFYUI_URL")
        if body.ollama_url is not None:
            updates["OLLAMA_URL"] = _validate_url(body.ollama_url.strip(), "OLLAMA_URL")
        if body.ollama_model is not None:
            model = body.ollama_model.strip()
            if not model:
                raise AppError(400, "CONFIG_INVALID", "OLLAMA_MODEL 不能为空")
            updates["OLLAMA_MODEL"] = model
        if body.data_root is not None:
            root = Path(body.data_root.strip()).expanduser()
            if not root.is_absolute():
                root = ENV_PATH.parent.parent / root
            root = root.resolve()
            updates["DATA_ROOT"] = str(root)
            restart_required = True
        if not updates:
            raise AppError(400, "CONFIG_INVALID", "没有需要更新的配置项")
        _update_env(ENV_PATH, updates)
        new_cfg = reload_config()
        payload = new_cfg.public_dict()
        payload["restart_required"] = restart_required
        return ok(payload)

    @router.post("/storage/open")
    async def open_storage(request: Request):
        require_loopback(request)
        root = Path(services.config.data_root)
        root.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(root))  # noqa: S606 - 仅本机 GUI 使用
        else:
            raise AppError(400, "UNSUPPORTED", "当前平台不支持自动打开目录")
        return ok({"path": str(root), "opened": True})

    return router
