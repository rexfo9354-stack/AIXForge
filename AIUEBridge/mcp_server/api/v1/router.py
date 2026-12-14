"""v1 路由聚合。"""

from __future__ import annotations

from fastapi import APIRouter

from . import (
    assets,
    auth_routes,
    blender_routes,
    comfyui_routes,
    config_routes,
    cpp_routes,
    drama_routes,
    generate,
    health,
    ops_routes,
    studio_assets,
    studio_pages,
    tasks,
    texture_sets,
    uvps_routes,
    workflows,
)
from .services import V1Services


def build_router(services: V1Services) -> APIRouter:
    root = APIRouter()
    root.include_router(tasks.build_router(services))
    root.include_router(assets.build_router(services))
    root.include_router(workflows.build_router(services))
    root.include_router(generate.build_router(services))
    root.include_router(health.build_router(services))
    root.include_router(config_routes.build_router(services))
    root.include_router(ops_routes.build_router(services))
    root.include_router(auth_routes.build_router(services))
    root.include_router(cpp_routes.build_router(services))
    root.include_router(studio_assets.build_router(services))
    root.include_router(texture_sets.build_router(services))
    root.include_router(comfyui_routes.build_router(services))
    root.include_router(blender_routes.build_router(services))
    root.include_router(drama_routes.build_router(services))
    root.include_router(uvps_routes.build_router(services))
    root.include_router(studio_pages.build_router(services))
    return root
