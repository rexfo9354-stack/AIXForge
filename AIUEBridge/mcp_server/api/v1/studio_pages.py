"""Studio 页面。静态文件由现有 FastAPI 提供。"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import FileResponse, RedirectResponse

from api.v1.services import V1Services

STATIC_ROOT = __import__("pathlib").Path(__file__).resolve().parents[2] / "static"
STATIC_STUDIO = STATIC_ROOT / "studio"
STATIC_DRAMA_PAGES = STATIC_STUDIO / "drama_pages"
INDEX_HTML = STATIC_ROOT / "index.html"

# 短剧平台页面：干净路由 -> 静态文件
DRAMA_PAGE_ROUTES = {
    "dashboard": "dashboard.html",
    "script": "01_script_creation.html",
    "characters": "02_characters_scenes.html",
    "storyboard": "02b_storyboard_design.html",
    "image": "03_image_generation.html",
    "video": "04_video_generation.html",
    "audio": "05_audio_generation.html",
    "finished": "06_finished_works.html",
    "assets": "07_asset_library.html",
    "tasks": "08_task_center.html",
    "settings": "09_system_settings.html",
    "prompt-spec": "10_prompt_spec.html",
    "prompt-template": "11_ref2va_template.html",
    "script-bible": "12_script_bible.html",
    "script-world": "13_script_world.html",
}


def build_router(services: V1Services) -> APIRouter:
    del services
    router = APIRouter(tags=["studio-pages"])
    index_headers = {"Cache-Control": "no-cache"}

    @router.get("/studio/assets")
    async def assets_page() -> FileResponse:
        return FileResponse(STATIC_STUDIO / "assets.html")

    @router.get("/studio/workflows")
    async def workflows_page() -> FileResponse:
        return FileResponse(INDEX_HTML, headers=index_headers)

    @router.get("/studio/models")
    async def models_page() -> FileResponse:
        return FileResponse(INDEX_HTML, headers=index_headers)

    @router.get("/studio/ops")
    async def ops_page() -> FileResponse:
        return FileResponse(INDEX_HTML, headers=index_headers)

    @router.get("/studio/monitor")
    async def monitor_page() -> FileResponse:
        return FileResponse(INDEX_HTML, headers=index_headers)

    @router.get("/studio/comfyui")
    async def comfyui_page() -> FileResponse:
        return FileResponse(STATIC_STUDIO / "comfyui.html")

    @router.get("/studio/drama")
    async def drama_page() -> RedirectResponse:
        # 总览页已下线，旧链接统一落到剧本创作页，避免书签失效
        return RedirectResponse(url="/studio/drama/script", status_code=307)

    def _drama_page_endpoint(filename: str):
        async def _endpoint() -> FileResponse:
            # HTML 页面禁用启发式缓存：浏览器每次需回源校验，改动即刻可见
            return FileResponse(
                STATIC_DRAMA_PAGES / filename,
                headers={"Cache-Control": "no-cache"},
            )

        return _endpoint

    for _slug, _filename in DRAMA_PAGE_ROUTES.items():
        router.add_api_route(
            f"/studio/drama/{_slug}",
            _drama_page_endpoint(_filename),
            methods=["GET"],
            name=f"drama-page-{_slug}",
        )

    @router.get("/studio/assets/{asset_id}")
    async def asset_page(asset_id: str) -> FileResponse:
        del asset_id
        return FileResponse(STATIC_STUDIO / "asset.html")

    @router.get("/studio/texture-sets/{texture_set_id}")
    async def texture_set_page(texture_set_id: str) -> FileResponse:
        del texture_set_id
        return FileResponse(STATIC_STUDIO / "texture-set.html")

    return router
