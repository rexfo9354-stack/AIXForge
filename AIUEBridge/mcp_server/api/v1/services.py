"""v1 服务聚合与初始化。"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from assets.service import AssetService
from assets.texture_sets import TextureSetService
from config import AppConfig
from storage.db import Database, init_database
from tasks.compensation import CompensationRegistry, register_builtin_compensators
from tasks.reconciliation import ReconciliationRegistry, register_builtin_reconcilers
from tasks.scheduler import Scheduler
from tasks.service import TaskService
from workflows.batch import BatchService
from workflows.service import WorkflowService

logger = logging.getLogger("aiuebridge.api.v1")


@dataclass
class V1Services:
    config: AppConfig
    db: Database
    tasks: TaskService
    assets: AssetService
    workflows: WorkflowService
    texture_sets: TextureSetService
    scheduler: Scheduler
    batches: BatchService | None = None
    comfyui: Any = None  # ComfyUIAdapter | None
    ue: Any = None  # UnrealBridgeClient | None
    blender: Any = None  # BlenderClient | None
    blender_live: Any = None  # LiveBlenderClient | None
    accounts: Any = None  # AccountService | None
    compensation: CompensationRegistry | None = None
    reconciliation: ReconciliationRegistry | None = None
    recovery: dict[str, Any] = field(default_factory=dict)
    started: bool = False


def _register_builtin_workflows(workflows: WorkflowService) -> None:
    """启动时把 `mcp_server/workflows/comfyui/*.json` 模板登记到 DB（幂等）。

    只补登缺失的内置模板，不覆盖用户已有工作流的版本和默认设置。
    """
    template_dir = Path(__file__).resolve().parents[2] / "workflows" / "comfyui"
    if not template_dir.is_dir():
        return
    existing_ids = {
        str(item.get("workflow_id"))
        for item in (workflows.list_workflows().get("items") or [])
        if item.get("workflow_id")
    }
    schema_by_stem: dict[str, Path] = {}
    for schema in sorted(template_dir.glob("*.schema.json")):
        stem = schema.name.replace(".schema.json", "")
        schema_by_stem[stem] = schema
    for workflow_file in sorted(template_dir.glob("*.json")):
        if workflow_file.name.endswith(".schema.json"):
            continue
        stem = workflow_file.stem
        if stem in existing_ids:
            continue
        schema_file = schema_by_stem.get(stem)
        workflow_id = stem
        try:
            workflows.register(
                workflow_bytes=workflow_file.read_bytes(),
                schema_bytes=schema_file.read_bytes() if schema_file else None,
                workflow_id=workflow_id,
                name=f"内置模板 / {stem}",
            )
        except Exception as exc:  # noqa: BLE001 - 内置模板不应阻塞服务启动
            logger.warning("跳过内置工作流 %s: %s", workflow_id, exc)


def build_services(config: AppConfig) -> V1Services:
    db = init_database(config)
    # 短剧项目种子：仅空库时写入，幂等，失败不阻塞启动
    try:
        from drama.seed import ensure_seed

        ensure_seed(db)
    except Exception as exc:  # noqa: BLE001 - 种子失败不应阻塞服务
        logger.warning("短剧种子数据写入失败：%s", exc)
    task_service = TaskService(db, config.data_root)
    asset_service = AssetService(db, config.data_root, max_bytes=config.asset_max_bytes)
    workflow_service = WorkflowService(db, config.data_root)
    texture_sets = TextureSetService(db, asset_service)
    compensation = register_builtin_compensators(
        CompensationRegistry(), assets=asset_service
    )
    reconciliation = ReconciliationRegistry()
    scheduler = Scheduler(
        task_service,
        compensation=compensation,
        reconciliation=reconciliation,
    )
    task_service.scheduler = scheduler
    task_service.workflow_validator = workflow_service.validate_parameters_for_task
    batch_service = BatchService(db, task_service)

    services = V1Services(
        config=config,
        db=db,
        tasks=task_service,
        assets=asset_service,
        workflows=workflow_service,
        texture_sets=texture_sets,
        scheduler=scheduler,
        batches=batch_service,
        compensation=compensation,
        reconciliation=reconciliation,
    )

    # ---- ComfyUI Adapter + Executor ----
    try:
        from adapters.comfyui import ComfyUIAdapter, ComfyUIClient, ComfyUIExecutor, ComfyWorkflowRegistry

        client = ComfyUIClient(config.comfyui_url, timeout=config.comfyui_timeout)
        registry = ComfyWorkflowRegistry(db)
        staging = Path(config.data_root) / "assets" / "staging"
        adapter = ComfyUIAdapter(
            registry=registry,
            client=client,
            staging_root=staging,
            max_bytes=config.asset_max_bytes,
            track_timeout=config.comfyui_ws_timeout,
        )
        executor = ComfyUIExecutor(adapter)
        # 覆盖默认 step_type="workflow" 以及常见 ComfyUI 变体
        for step_type in executor.STEP_TYPES:
            scheduler.register_executor(step_type, executor)

        # ---- 三段串联执行器（3×8s 尾帧接缝 + ffmpeg 拼接 24s 成片）----
        from adapters.comfyui.chain_executor import ChainExecutor

        chain_executor = ChainExecutor(
            adapter,
            cancel_check=lambda task_id: task_service.cancel_if_requested(str(task_id)),
        )
        for step_type in chain_executor.STEP_TYPES:
            scheduler.register_executor(step_type, chain_executor)

        services.comfyui = adapter
    except Exception as exc:  # noqa: BLE001 - Adapter 不可用不阻塞服务
        logger.warning("ComfyUI Adapter 初始化失败（将继续服务，未注册执行器）: %s", exc)

    # ---- 资产登记执行器（编排步骤 asset_register，无外部依赖）----
    from assets.executor import AssetRegisterExecutor

    asset_register_executor = AssetRegisterExecutor(asset_service)
    for step_type in asset_register_executor.STEP_TYPES:
        scheduler.register_executor(step_type, asset_register_executor)

    # ---- Unreal Executor（UE 侧 120s 同步上限，timeout 至少 150s）----
    try:
        from adapters.unreal import UnrealBridgeClient, UnrealExecutor

        ue_client = UnrealBridgeClient(
            config.ue_bridge_url,
            timeout=max(float(config.ue_bridge_timeout), 150.0),
        )
        ue_executor = UnrealExecutor(ue_client, assets=asset_service)
        for step_type in ue_executor.STEP_TYPES:
            scheduler.register_executor(step_type, ue_executor)
        services.ue = ue_client
    except Exception as exc:  # noqa: BLE001 - UE Adapter 不可用不阻塞服务
        logger.warning("Unreal Executor 初始化失败（将继续服务，未注册执行器）: %s", exc)

    # ---- Blender Executor（headless 子进程，单槽串行，不占显存）----
    try:
        from adapters.blender.client import BlenderClient, discover_blender_path
        from adapters.blender.executor import BlenderExecutor

        blender_path = config.blender_path or discover_blender_path() or ""
        if not blender_path:
            logger.warning("未找到 Blender（BLENDER_PATH 未配置），跳过 Blender 执行器注册")
        else:
            blender_client = BlenderClient(
                blender_path,
                Path(config.data_root) / "blender",
                timeout=config.blender_timeout,
                max_concurrency=config.blender_max_concurrency,
                keep_workdir=config.blender_keep_workdir,
            )
            blender_executor = BlenderExecutor(blender_client, config=config)
            for step_type in blender_executor.STEP_TYPES:
                scheduler.register_executor(step_type, blender_executor)
            services.blender = blender_client
            logger.info("Blender Executor 已注册: %s", blender_path)
    except Exception as exc:  # noqa: BLE001 - Blender 不可用不阻塞服务
        logger.warning("Blender Executor 初始化失败（将继续服务，未注册执行器）: %s", exc)

    # ---- Blender 实时会话客户端（连接已打开的 Blender GUI；不依赖安装路径）----
    try:
        from adapters.blender.live_client import LiveBlenderClient

        services.blender_live = LiveBlenderClient(
            host=config.blender_live_host,
            port=config.blender_live_port,
            token=config.blender_live_token,
            timeout=config.blender_live_timeout,
            allow_exec=config.blender_live_allow_exec,
        )
        logger.info(
            "Blender 实时桥客户端已注册: %s（需在 Blender 中启用 AIUEBridge Live 插件）",
            services.blender_live.address,
        )
    except Exception as exc:  # noqa: BLE001 - 实时桥不可用不阻塞服务
        logger.warning("Blender 实时桥客户端初始化失败: %s", exc)

    # ---- 自动对账：UE operation / ComfyUI history（独立短超时客户端）----
    try:
        ue_recon_client = None
        if services.ue is not None:
            from adapters.unreal import UnrealBridgeClient as ReconUEClient

            ue_recon_client = ReconUEClient(
                config.ue_bridge_url,
                timeout=min(float(config.ue_bridge_timeout), 10.0),
            )
        comfy_recon_client = (
            services.comfyui.client if services.comfyui is not None else None
        )
        register_builtin_reconcilers(
            reconciliation,
            ue_client=ue_recon_client,
            comfyui_client=comfy_recon_client,
            staging_root=Path(config.data_root) / "assets" / "staging",
        )
    except Exception as exc:  # noqa: BLE001 - 对账器不可用不阻塞服务
        logger.warning("自动对账器初始化失败（将保留人工核对）: %s", exc)

    # ---- Plan 模板（versioned plan schema + validator）----
    from plans import build_plan

    task_service.plan_builder = build_plan

    from security.accounts import AccountService

    accounts = AccountService(db, session_ttl_seconds=config.auth_session_ttl_seconds)
    accounts.ensure_bootstrap(config.auth_bootstrap_user, config.auth_bootstrap_password)
    services.accounts = accounts

    return services
