"""v1 API 安装入口。"""

from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path

from fastapi import FastAPI

from api.v1.errors import install_error_handlers, request_id_middleware
from api.v1.router import build_router
from api.v1.services import V1Services, build_services
from assets.comfy_ingest import ComfyOutputIngestor, default_output_dir
from config import AppConfig

logger = logging.getLogger("aiuebridge.api.v1")

__all__ = ["V1Services", "build_services", "install_v1"]


def install_v1(app: FastAPI, config: AppConfig) -> V1Services:
    """初始化持久化层与服务，并把 /api/v1 挂到现有 app。"""
    services = build_services(config)
    app.state.v1 = services
    request_id_middleware(app)
    install_error_handlers(app)
    app.include_router(build_router(services))

    def _startup() -> None:
        if services.started:
            return
        services.started = True
        services.recovery = services.tasks.recover()
        if config.scheduler_enabled:
            services.scheduler.start()
            services.recovery["reconciliation"] = services.scheduler.reconcile_once()
        _start_comfy_ingest(services, config)

    app.add_event_handler("startup", _startup)
    app.add_event_handler("shutdown", services.scheduler.stop)
    return services


def _start_comfy_ingest(services: V1Services, config: AppConfig) -> None:
    """测试进程不扫描本机 ComfyUI 输出，避免把真实文件写进临时库。"""
    if "pytest" in sys.modules:
        return
    output_dir = default_output_dir()
    if output_dir is None:
        return
    ingestor = ComfyOutputIngestor(
        services.assets,
        output_dir,
        Path(config.data_root) / "comfyui_ingest_state.json",
    )
    stop = threading.Event()

    def _run() -> None:
        while not stop.is_set():
            try:
                ingestor.scan_once()
            except Exception:
                logger.exception("ComfyUI 产出入库失败")
            stop.wait(15)

    threading.Thread(target=_run, name="comfy-output-ingest", daemon=True).start()
    services.recovery["comfy_output"] = str(output_dir)
