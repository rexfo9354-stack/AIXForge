"""v1 健康检查路由。"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from agent import check_ollama, check_ue
from api.v1.services import V1Services
from observability.errors import AppError

# 健康检查只做快速探测。离线端口应在连接超时内返回，不能把业务超时套过来。
_PROBE_TIMEOUT = 0.5


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _comfyui_status(url: str, timeout: float) -> dict[str, Any]:
    effective = min(5.0, max(0.2, timeout))
    try:
        with httpx.Client(timeout=effective, trust_env=False) as client:
            stats = client.get(f"{url}/system_stats")
            stats.raise_for_status()
            data = stats.json()
            system = data.get("system", {}) if isinstance(data, dict) else {}
            version = system.get("comfyui_version") or system.get("version")
            queue_depth = None
            try:
                queue_resp = client.get(f"{url}/queue")
                if queue_resp.status_code == 200:
                    queue_data = queue_resp.json()
                    running = len(queue_data.get("queue_running", []) or [])
                    pending = len(queue_data.get("queue_pending", []) or [])
                    queue_depth = running + pending
            except (httpx.HTTPError, ValueError):
                queue_depth = None
            return {"ok": True, "version": version, "queue_depth": queue_depth}
    except (httpx.HTTPError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}


def _storage_status(data_root: str) -> dict[str, Any]:
    try:
        root = Path(data_root)
        root.mkdir(parents=True, exist_ok=True)
        probe = root / ".healthcheck"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return {"ok": True, "path": str(root)}
    except OSError as exc:
        return {"ok": False, "path": data_root, "error": str(exc)}


def build_router(services: V1Services) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["health"])
    config = services.config

    @router.get("/health")
    async def health():
        probe_config = replace(
            config,
            ue_bridge_timeout=_PROBE_TIMEOUT,
            ollama_timeout=_PROBE_TIMEOUT,
        )
        # 各组件并行探测，整体耗时取决于最慢的一项，且不阻塞事件循环
        db_ok, storage, ue, ollama, comfyui = await asyncio.gather(
            asyncio.to_thread(services.db.ping),
            asyncio.to_thread(_storage_status, config.data_root),
            asyncio.to_thread(check_ue, probe_config),
            asyncio.to_thread(check_ollama, probe_config),
            asyncio.to_thread(_comfyui_status, config.comfyui_url, _PROBE_TIMEOUT),
        )
        components = {
            "db": {"ok": db_ok, "path": config.db_path},
            "storage": storage,
            "ue": {"ok": bool(ue.get("ok")), "url": config.ue_bridge_url, "detail": ue},
            "ollama": {"ok": bool(ollama.get("ok")), "url": config.ollama_url, "detail": ollama},
            "comfyui": {"ok": bool(comfyui.get("ok")), "url": config.comfyui_url, **comfyui},
            "blender": {
                "ok": services.blender is not None,
                "configured": services.blender is not None,
                "path": getattr(services.blender, "blender_path", None) or None,
                "detail_url": "/api/v1/blender/status",
            },
            "scheduler": {
                "ok": bool(config.scheduler_enabled),
                "enabled": bool(config.scheduler_enabled),
                "recovery": services.recovery,
            },
        }
        healthy = all(bool(item.get("ok")) for item in components.values())
        body = {
            "success": healthy,
            "status": "ok" if healthy else "degraded",
            "checked_at": _utc_now(),
            "components": components,
        }
        return JSONResponse(status_code=200 if healthy else 207, content=body)

    @router.get("/health/comfyui")
    async def comfyui_health():
        status = _comfyui_status(config.comfyui_url, config.comfyui_timeout)
        if not status.get("ok"):
            raise AppError(
                503,
                "COMFYUI_UNREACHABLE",
                "ComfyUI 不可达",
                details={"url": config.comfyui_url, "error": status.get("error")},
            )
        return {
            "success": True,
            "status": "ok",
            "url": config.comfyui_url,
            "version": status.get("version"),
            "queue_depth": status.get("queue_depth"),
            "checked_at": _utc_now(),
        }

    return router
