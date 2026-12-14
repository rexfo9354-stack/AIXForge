#!/usr/bin/env python3
"""
AIUEBridge Web GUI — 浏览器聊天界面

用法:
  python web_app.py
  浏览器打开 http://127.0.0.1:8080
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import mimetypes
import os
import subprocess
import sys
from pathlib import Path

# Windows 会把 .js 登记成 text/plain，浏览器因此拒绝 ES Module。
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
from typing import Any
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agent import SessionStore, check_ollama, check_ue, delete_ollama_model, iter_ollama_pull, load_ollama_model, unload_ollama_model
from chat_history import ChatHistoryStore
from chat_planner import plan_from_message, resolve_workflow
from config import AppConfig, get_config, get_ollama_model, pin_ollama_model, reload_config
from project_scanner import (
    ProjectScannerError,
    read_project_text_file,
    scan_project_tree,
    scanner_config_from_env,
    validate_project_root,
)
from logging_setup import bind_log_context
from observability.errors import AppError
from security.access import lan_guard
from shell_runner import parse_allow_commands, run_shell_command
from tools_schema import PRODUCTION_TEMPLATES
from ue_bridge_client import UEBridgeClient

STATIC_DIR = Path(__file__).parent / "static"
THREE_R186_DIR = Path(r"D:\AIUEBridge_Build\AIUEBridge_Studio\three.js-r186")
session_store = SessionStore()
logger = logging.getLogger("aiuebridge.web")
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", ""})
_blender_probe_cache: dict[str, Any] = {"at": 0.0, "value": None}
# 实时桥探测会连 TCP；页面每隔几秒轮询一次，必须缓存，避免并发探测把客户端锁堆满。
_live_probe_cache: dict[str, Any] = {"at": 0.0, "value": None}


def _live_probe(client: Any) -> dict[str, Any]:
    """Blender 实时桥状态（5 秒缓存）。探测失败一律返回 ok=False，不抛异常。"""
    import time

    now = time.monotonic()
    cached = _live_probe_cache["value"]
    if cached is not None and now - _live_probe_cache["at"] < 5:
        return cached
    try:
        value = client.probe(timeout=1.0)
    except Exception as exc:  # noqa: BLE001 - 状态接口永远不能因探测失败报错
        value = {
            "configured": True,
            "ok": False,
            "error_code": "BLENDER_LIVE_PROBE_FAILED",
            "message": str(exc) or exc.__class__.__name__,
        }
    _live_probe_cache["at"] = now
    _live_probe_cache["value"] = value
    return value


def _blender_probe(current: AppConfig) -> dict[str, Any]:
    """Blender 状态：可执行文件是否可用 + 进程是否在运行（5 秒缓存，避免反复扫盘）。"""
    import time

    now = time.monotonic()
    cached = _blender_probe_cache["value"]
    if cached is not None and now - _blender_probe_cache["at"] < 5:
        return cached

    from adapters.blender.client import discover_blender_path

    path = (current.blender_path or "").strip() or (discover_blender_path() or "")
    installed = bool(path) and Path(path).is_file()
    running = False
    try:
        import psutil

        for proc in psutil.process_iter(["name"]):
            if (proc.info.get("name") or "").lower().startswith("blender"):
                running = True
                break
    except (ImportError, OSError):
        running = False

    value = {"ok": installed, "installed": installed, "running": running, "path": path or None}
    _blender_probe_cache["at"] = now
    _blender_probe_cache["value"] = value
    return value


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    session_id: str | None = None
    scope: str = "ue"


class ChatResponseModel(BaseModel):
    session_id: str
    reply: str
    tool_executions: list[dict[str, Any]]
    error: str | None = None


class ResetRequest(BaseModel):
    session_id: str


class AppendMessageRequest(BaseModel):
    """把界面上的消息（如生成对话）存档进历史库。"""

    session_id: str | None = Field(default=None, max_length=200)
    role: str = Field(default="assistant", pattern="^(user|assistant|system)$")
    content: str = ""
    scope: str = "ue"
    kind: str = Field(default="text", max_length=40)
    meta: dict[str, Any] | None = None
    uid: str | None = Field(default=None, max_length=120)


class SetOllamaModelRequest(BaseModel):
    model: str = Field(..., min_length=1)


class ShellRunRequest(BaseModel):
    command: str = Field(..., min_length=1, max_length=4000)


class OllamaPullRequest(BaseModel):
    model: str = Field(..., min_length=1, max_length=200)


class OllamaDeleteRequest(BaseModel):
    model: str = Field(..., min_length=1, max_length=200)


class ToolExecuteRequest(BaseModel):
    tool: str = Field(..., min_length=1, max_length=100)
    params: dict[str, Any] = Field(default_factory=dict)


class ProjectOpenRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=1024)


class BlueprintExportRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    content: str = Field(..., min_length=1)
    asset_path: str = Field(default="", max_length=1024)


class BlueprintExportBatchRequest(BaseModel):
    items: list[BlueprintExportRequest] = Field(..., min_length=1)
    # 来自「项目」页打开输入框，保存到 {project_root}/Content
    project_root: str = Field(..., min_length=1, max_length=1024)


def _safe_blueprint_filename(name: str) -> str:
    """卡片名称 → 安全的 .txt 文件名（始终以 .txt 结尾）。"""
    cleaned = "".join(ch if ch not in '<>:"/\\|?*' else "_" for ch in name.strip())
    cleaned = cleaned.strip(". ") or "blueprint"
    stem = Path(cleaned).stem or cleaned
    return f"{stem}.txt"


def _is_under(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _resolve_content_export_dir(project_root: str) -> Path:
    root = Path(project_root.strip()).expanduser().resolve()
    if not root.is_dir():
        raise HTTPException(status_code=400, detail=f"项目目录不存在: {root}")
    uprojects = list(root.glob("*.uproject"))
    if not uprojects:
        raise HTTPException(status_code=400, detail="请先在打开输入框填入有效的 UE 项目根目录")
    content_dir = (root / "Content" / "BP_Code").resolve()
    if not _is_under(content_dir, root):
        raise HTTPException(status_code=400, detail="非法项目路径")
    content_dir.mkdir(parents=True, exist_ok=True)
    return content_dir


def export_blueprint_code(
    name: str,
    content: str,
    asset_path: str = "",
    export_dir: Path | None = None,
) -> dict[str, Any]:
    if export_dir is None:
        raise HTTPException(status_code=400, detail="缺少导出目录")
    filename = _safe_blueprint_filename(name)
    target = (export_dir / filename).resolve()
    if not _is_under(target, export_dir):
        raise HTTPException(status_code=400, detail="非法文件名")
    header = ""
    if asset_path:
        header = f"// asset_path: {asset_path}\n// name: {name}\n\n"
    target.write_text(header + content, encoding="utf-8")
    return {
        "ok": True,
        "path": str(target),
        "dir": str(export_dir),
        "filename": filename,
    }


def export_blueprint_code_batch(
    items: list[BlueprintExportRequest],
    project_root: str,
) -> dict[str, Any]:
    export_dir = _resolve_content_export_dir(project_root)
    saved: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for item in items:
        try:
            saved.append(
                export_blueprint_code(item.name, item.content, item.asset_path, export_dir)
            )
        except HTTPException as exc:
            errors.append({"name": item.name, "error": str(exc.detail)})
        except OSError as exc:
            errors.append({"name": item.name, "error": str(exc)})
    if not saved and errors:
        raise HTTPException(status_code=500, detail=errors[0]["error"])
    return {
        "ok": True,
        "count": len(saved),
        "saved": saved,
        "errors": errors,
        "dir": str(export_dir),
    }


class _ProjectSession:
    def __init__(self) -> None:
        self.root: Path | None = None
        self.tree: dict[str, Any] | None = None

    def open(self, path: str, cfg: AppConfig) -> dict[str, Any]:
        scanner_cfg = scanner_config_from_env(
            cfg.project_allow_roots,
            cfg.project_max_file_bytes,
        )
        root = validate_project_root(path, scanner_cfg)
        tree = scan_project_tree(root)
        self.root = root
        self.tree = tree
        return tree

    def close(self) -> None:
        self.root = None
        self.tree = None

    def current(self) -> dict[str, Any]:
        if not self.tree:
            raise HTTPException(status_code=404, detail="尚未打开 UE 项目")
        return self.tree

    def read_file(self, rel: str, cfg: AppConfig) -> dict[str, Any]:
        if not self.root:
            raise HTTPException(status_code=404, detail="尚未打开 UE 项目")
        scanner_cfg = scanner_config_from_env(
            cfg.project_allow_roots,
            cfg.project_max_file_bytes,
        )
        try:
            return read_project_text_file(self.root, rel, scanner_cfg)
        except ProjectScannerError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


project_session = _ProjectSession()


OLLAMA_LIBRARY_URL = "https://ollama.com/library"
POPULAR_OLLAMA_MODELS: list[dict[str, str]] = [
    {"name": "qwen2.5", "label": "Qwen 2.5", "desc": "工具调用", "pull_tag": "qwen2.5:7b"},
    {"name": "llama3.1", "label": "Llama 3.1", "desc": "通用", "pull_tag": "llama3.1:8b"},
    {"name": "mistral", "label": "Mistral", "desc": "轻量", "pull_tag": "mistral:latest"},
    {"name": "deepseek-r1", "label": "DeepSeek R1", "desc": "推理", "pull_tag": "deepseek-r1:latest"},
    {"name": "codellama", "label": "Code Llama", "desc": "代码", "pull_tag": "codellama:latest"},
    {"name": "gemma2", "label": "Gemma 2", "desc": "Google", "pull_tag": "gemma2:latest"},
    {"name": "phi3", "label": "Phi-3", "desc": "小型", "pull_tag": "phi3:latest"},
    {"name": "llava", "label": "LLaVA", "desc": "多模态", "pull_tag": "llava:latest"},
]


def _restart_passthrough_args() -> list[str]:
    """保留原启动参数（去掉脚本路径本身）。"""
    script_file = Path(__file__).resolve()
    args: list[str] = []
    for arg in sys.argv[1:]:
        try:
            if Path(arg).resolve() == script_file:
                continue
        except OSError:
            pass
        args.append(arg)
    return args


def _spawn_process_restart() -> None:
    """先退出当前进程释放端口，再延迟执行 python web_app.py。"""
    script_dir = Path(__file__).parent.resolve()
    script_file = Path(__file__).resolve()
    python = sys.executable
    passthrough = _restart_passthrough_args()
    env = os.environ.copy()

    if sys.platform == "win32":
        # 写临时 bat：等待旧进程退出 → cd → python web_app.py
        bat_path = script_dir / "_restart_web_tmp.bat"
        args_line = subprocess.list2cmdline(passthrough)
        bat_body = "\r\n".join(
            [
                "@echo off",
                "rem AIUEBridge Web 自动重启脚本",
                "ping -n 3 127.0.0.1 >nul",
                f'cd /d "{script_dir}"',
                f'"{python}" "{script_file}"' + (f" {args_line}" if args_line else ""),
                f'del /f /q "{bat_path}" >nul 2>&1',
                "",
            ]
        )
        bat_path.write_text(bat_body, encoding="gbk", errors="replace")
        # start 新窗口运行 bat，避免 DETACHED 子进程静默失败
        # 语法: start "窗口标题" cmd /c bat
        subprocess.Popen(
            f'start "AIUEBridge-Web" cmd /c "{bat_path}"',
            cwd=str(script_dir),
            env=env,
            shell=True,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        cmd = [python, str(script_file), *passthrough]
        subprocess.Popen(
            ["bash", "-c", f"sleep 1.5 && exec \"$0\" \"$@\"", python, *cmd[1:]],
            cwd=str(script_dir),
            env=env,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    os._exit(0)


def create_app(config: AppConfig | None = None) -> FastAPI:
    fixed_config = config

    def cfg() -> AppConfig:
        return fixed_config or get_config()

    app = FastAPI(title="AIUEBridge Web GUI", version="1.0.0")

    current = cfg()
    origins = [
        item.strip()
        for item in current.cors_allow_origins.split(",")
        if item.strip()
    ] or [
        f"http://{current.web_host}:{current.web_port}",
        "http://127.0.0.1:8080",
        "http://localhost:8080",
    ]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "X-Auth-Token", "X-Request-ID"],
    )

    if (
        current.web_host not in _LOOPBACK_HOSTS
        and not current.web_auth_token
        and not current.auth_bootstrap_user
    ):
        logger.warning(
            "WEB_HOST=%s 非本机地址，且未配置 WEB_AUTH_TOKEN 或引导账号，外部请求将被拒绝",
            current.web_host,
        )

    @app.middleware("http")
    async def _guard(request: Request, call_next: Any) -> Any:
        """request_id 注入 + LAN 访问认证（本机请求始终放行）。"""
        if not getattr(request.state, "request_id", ""):
            incoming = request.headers.get("x-request-id", "").strip()
            request.state.request_id = incoming[:128] or f"R-{uuid4().hex[:12].upper()}"

        v1 = getattr(request.app.state, "v1", None)
        blocked = lan_guard(request, current, getattr(v1, "accounts", None) if v1 else None)
        if blocked is not None:
            return blocked

        with bind_log_context(request_id=request.state.request_id):
            response = await call_next(request)
        response.headers.setdefault("X-Request-ID", request.state.request_id)
        return response

    @app.get("/")
    async def index() -> FileResponse:
        # 控制台 HTML 承载模式/模型下拉等结构，禁用启发式缓存，避免改版后用户看到旧选项。
        return FileResponse(
            STATIC_DIR / "index.html",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/api/status")
    async def status() -> dict[str, Any]:
        current = cfg()
        # 后端探测是同步阻塞调用（UE/Ollama 不可达时会等满超时），放到线程池避免卡住事件循环。
        ue, ollama, blender = await asyncio.gather(
            asyncio.to_thread(check_ue, current),
            asyncio.to_thread(check_ollama, current),
            asyncio.to_thread(_blender_probe, current),
        )
        live = None
        live_client = getattr(getattr(app.state, "v1", None), "blender_live", None)
        if live_client is not None:
            # 状态栏轮询：走 5 秒缓存 + 硬超时，绝不让 UI 等待 TCP 连接
            try:
                live = await asyncio.wait_for(
                    asyncio.to_thread(_live_probe, live_client), timeout=2.0
                )
            except asyncio.TimeoutError:
                live = {
                    "configured": True,
                    "ok": False,
                    "error_code": "BLENDER_LIVE_TIMEOUT",
                    "message": "实时桥探测超时",
                }
        return {
            "ue": ue,
            "ollama": ollama,
            "blender": {**blender, "live": live},
            "ready": ue.get("ok") and ollama.get("ok"),
        }

    @app.get("/api/config")
    async def get_config_api() -> dict[str, Any]:
        current = cfg()
        data = current.public_dict()
        data["active_model"] = get_ollama_model()
        return data

    @app.get("/api/ollama/library")
    async def ollama_library_links() -> dict[str, Any]:
        return {
            "library_url": OLLAMA_LIBRARY_URL,
            "popular": [
                {
                    "name": item["name"],
                    "label": item["label"],
                    "desc": item["desc"],
                    "url": f"{OLLAMA_LIBRARY_URL}/{item['name']}",
                    "pull_tag": item.get("pull_tag", f"{item['name']}:latest"),
                }
                for item in POPULAR_OLLAMA_MODELS
            ],
        }

    @app.post("/api/shell/run")
    async def shell_run(body: ShellRunRequest) -> dict[str, Any]:
        current = cfg()
        if not current.shell_enabled:
            raise HTTPException(
                status_code=403,
                detail="Shell 已禁用。在 .env 中设置 ENABLE_SHELL=true（仅建议在本地 127.0.0.1 使用）",
            )
        result = run_shell_command(
            body.command,
            current.shell_cwd,
            current.shell_timeout,
            allowed_commands=parse_allow_commands(current.shell_allow_commands),
        )
        if result.get("error") and "exit_code" not in result:
            raise HTTPException(status_code=400, detail=result["error"])
        return result

    @app.post("/api/ollama/pull")
    async def ollama_pull(body: OllamaPullRequest) -> StreamingResponse:
        current = cfg()

        async def stream_pull():
            async for line in iter_ollama_pull(body.model, current):
                yield line

        return StreamingResponse(stream_pull(), media_type="application/x-ndjson")

    @app.post("/api/ollama/delete")
    async def ollama_delete(body: OllamaDeleteRequest) -> dict[str, Any]:
        current = cfg()
        result = delete_ollama_model(body.model, current)
        if not result.get("ok"):
            raise HTTPException(status_code=400, detail=result.get("error", "删除失败"))
        return result

    @app.post("/api/ollama/unload")
    async def ollama_unload(body: OllamaDeleteRequest) -> dict[str, Any]:
        current = cfg()
        result = unload_ollama_model(body.model, current)
        if not result.get("ok"):
            raise HTTPException(status_code=400, detail=result.get("error", "停止失败"))
        return result

    @app.post("/api/tool/execute")
    async def execute_tool(body: ToolExecuteRequest) -> dict[str, Any]:
        current = cfg()
        client = UEBridgeClient(current.ue_bridge_url, current.ue_bridge_timeout)
        if not client.is_available():
            raise HTTPException(status_code=503, detail="UE 插件未连接，请确认编辑器已启动")
        return client.execute(body.tool, body.params)

    @app.post("/api/backend/tool/execute")
    async def execute_backend_tool(body: ToolExecuteRequest, request: Request) -> dict[str, Any]:
        """服务端后端工具入口（ComfyUI / Blender / 实时桥）。

        供 stdio MCP 服务转发；只允许本机调用，避免局域网直接操作 Blender 场景。
        """
        from api.v1.http_utils import require_loopback

        require_loopback(request)
        from tools_schema import BACKEND_TOOL_NAMES

        if body.tool not in BACKEND_TOOL_NAMES:
            raise HTTPException(status_code=404, detail=f"未知后端工具: {body.tool}")
        services = getattr(app.state, "v1", None)
        if services is None:
            raise HTTPException(status_code=503, detail="v1 服务未初始化（见 /api/v1/health）")
        hook = _backend_hook(services, "mcp", f"外部工具调用 {body.tool}")
        return hook(body.tool, body.params)

    @app.post("/api/project/open")
    async def project_open(body: ProjectOpenRequest) -> dict[str, Any]:
        current = cfg()
        try:
            return project_session.open(body.path.strip(), current)
        except ProjectScannerError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/project/current")
    async def project_current() -> dict[str, Any]:
        return project_session.current()

    @app.get("/api/project/file")
    async def project_file(rel: str) -> dict[str, Any]:
        return project_session.read_file(rel, cfg())

    @app.post("/api/project/close")
    async def project_close() -> dict[str, str]:
        project_session.close()
        return {"status": "ok"}

    @app.post("/api/blueprint/export-batch")
    async def blueprint_export_batch(body: BlueprintExportBatchRequest) -> dict[str, Any]:
        try:
            return export_blueprint_code_batch(body.items, body.project_root)
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"保存失败: {exc}") from exc

    @app.post("/api/ollama/model")
    async def set_ollama_model_api(body: SetOllamaModelRequest) -> dict[str, Any]:
        current = cfg()
        model = body.model.strip()
        active = pin_ollama_model(model)
        load_result = load_ollama_model(model, current)
        session_store.clear_all()

        if not load_result.get("ok"):
            return {
                "status": "partial",
                "active_model": active,
                "load": load_result,
                "message": (
                    f"已选定 {active}，但 Ollama 加载失败（等效 ollama run {active}）："
                    f" {load_result.get('error', '未知错误')}"
                ),
            }

        load_ms = load_result.get("load_duration_ms")
        timing = f"（加载 {load_ms}ms）" if load_ms is not None else ""
        return {
            "status": "ok",
            "active_model": active,
            "load": load_result,
            "message": f"已切换并加载模型 {active}{timing}，对话会话已清空",
        }

    @app.post("/api/reload")
    async def reload_env_config() -> dict[str, Any]:
        """重新读取 mcp_server/.env，使 Ollama / UE 等配置立即生效。"""
        if fixed_config is not None:
            raise HTTPException(status_code=400, detail="测试模式下不支持热重载")
        new_cfg = reload_config()
        session_store.clear_all()
        return {
            "status": "ok",
            "message": "已重新加载 .env，对话会话已清空",
            "config": new_cfg.public_dict(),
        }

    @app.post("/api/restart")
    async def restart_web_service() -> dict[str, str]:
        """完全重启 Web 进程（修改 WEB_PORT 等需此项）。"""
        if fixed_config is not None:
            raise HTTPException(status_code=400, detail="测试模式下不支持重启")
        asyncio.create_task(_delayed_process_restart())
        return {"status": "restarting", "message": "Web 服务正在重启…"}

    async def _delayed_process_restart() -> None:
        # 先让 HTTP 响应发出去，再拉起重启脚本并退出
        await asyncio.sleep(0.6)
        _spawn_process_restart()

    @app.get("/api/tools")
    async def list_tools() -> dict[str, Any]:
        current = cfg()
        client = UEBridgeClient(current.ue_bridge_url, current.ue_bridge_timeout)
        if not client.is_available():
            raise HTTPException(status_code=503, detail="UE 插件未连接")
        return client.list_tools()

    history_store = ChatHistoryStore(Path(cfg().data_root) / "chat_history.db")

    def _record_chat(
        session_id: str,
        role: str,
        content: str,
        scope: str = "ue",
        *,
        kind: str = "text",
        meta: dict[str, Any] | None = None,
        uid: str | None = None,
    ) -> None:
        try:
            history_store.append(
                session_id, role, content, scope, kind=kind, meta=meta, uid=uid
            )
        except Exception:
            logger.warning("chat history append failed", exc_info=True)

    def _create_production_task(
        services: Any,
        session_id: str,
        text: str,
        template: str,
        workflow_id: str | None,
        parameters: dict[str, Any],
        ue_target: dict[str, Any],
    ) -> dict[str, Any]:
        """对话产生的生产请求统一走任务系统（会话与任务分离）。"""
        from tasks.models import TaskCreateRequest

        request = TaskCreateRequest(
            request_text=text,
            session_id=session_id,
            workflow_id=workflow_id,
            parameters=parameters,
            ue_target=ue_target,
            plan_template=template,
            auto_approve=True,
        )
        task, deduplicated = services.tasks.create(request)
        task_id = task.get("task_id")
        return {
            "success": True,
            "task_id": task_id,
            "status": task.get("status"),
            "plan_template": template,
            "deduplicated": deduplicated,
            "message": f"已创建任务 {task_id}，可在任务面板查看进度。",
        }

    def _production_hook(services: Any, session_id: str, text: str):
        def hook(params: dict[str, Any]) -> dict[str, Any]:
            template = str(params.get("template") or "").strip()
            if template not in PRODUCTION_TEMPLATES:
                return {"success": False, "error": f"未知生产模板: {template}"}
            return _create_production_task(
                services,
                session_id,
                text,
                template,
                params.get("workflow_id"),
                params.get("parameters") or {},
                params.get("ue_target") or {},
            )

        return hook

    _BLENDER_OPS = frozenset({"import", "uv", "lod", "optimize", "preview", "export"})

    def _backend_hook(services: Any, session_id: str, text: str):
        """ComfyUI / Blender 控制：统一转成任务，进度查询直接读后端状态。"""

        def _task_id_of(params: dict[str, Any]) -> str:
            return str(params.get("task_id") or "").strip()

        def _run_comfyui(params: dict[str, Any]) -> dict[str, Any]:
            from tasks.models import StepSpec, TaskCreateRequest

            workflow_id = str(params.get("workflow_id") or "").strip()
            if not workflow_id:
                return {
                    "success": False,
                    "error": "workflow_id 不能为空，请先调用 list_comfyui_workflows",
                }
            parameters = params.get("parameters")
            if not isinstance(parameters, dict):
                parameters = {}

            # 三段串联 24s 成片：不绑定单一模板，走 video_chain 专用执行器
            if workflow_id == "video_chain24":
                from api.v1.generate import _build_chain_steps, _validate_chain_parameters

                try:
                    _validate_chain_parameters(parameters)
                except AppError as exc:
                    return {"success": False, "error": exc.message}
                steps = _build_chain_steps(parameters)
                task, deduplicated = services.tasks.create(
                    TaskCreateRequest(
                        request_text=text or "三段串联24秒",
                        session_id=session_id,
                        parameters=parameters,
                        steps=steps,
                        auto_approve=True,
                    )
                )
                task_id = task.get("task_id")
                return {
                    "success": True,
                    "task_id": task_id,
                    "status": task.get("status"),
                    "workflow_id": workflow_id,
                    "deduplicated": deduplicated,
                    "message": (
                        f"已提交三段串联任务 {task_id}（3×8s 自动抽尾帧接缝+拼接，"
                        "全程约 30-60 分钟），可在「任务」面板查看进度。"
                    ),
                }

            steps = [
                StepSpec(
                    step_type="workflow",
                    resource_class="GPU_HEAVY",
                    input={"workflow_id": workflow_id, "parameters": parameters},
                    timeout_seconds=1800,
                    max_attempts=2,
                )
            ]
            if params.get("register_asset", True) is not False:
                asset_type = str(params.get("asset_type") or "AUTO").upper()
                if asset_type in {"", "AUTO"}:
                    asset_type = "VIDEO" if "vid" in workflow_id.lower() else "TEXTURE"
                steps.append(
                    StepSpec(
                        step_type="asset_register",
                        resource_class="CPU_IO",
                        depends_on=[0],
                        input={"asset_type": asset_type, "source": "COMFYUI"},
                        timeout_seconds=300,
                        max_attempts=2,
                    )
                )
            task, deduplicated = services.tasks.create(
                TaskCreateRequest(
                    request_text=text or f"ComfyUI 工作流 {workflow_id}",
                    session_id=session_id,
                    workflow_id=workflow_id,
                    parameters=parameters,
                    steps=steps,
                    auto_approve=True,
                )
            )
            task_id = task.get("task_id")
            return {
                "success": True,
                "task_id": task_id,
                "status": task.get("status"),
                "workflow_id": workflow_id,
                "deduplicated": deduplicated,
                "message": f"已提交 ComfyUI 工作流 {workflow_id}，任务 {task_id}。",
            }

        def _run_blender(params: dict[str, Any]) -> dict[str, Any]:
            from tasks.models import StepSpec, TaskCreateRequest

            op = str(params.get("op") or "").strip().lower()
            if op not in _BLENDER_OPS:
                return {"success": False, "error": f"不支持的 Blender op: {op or '(空)'}"}
            step_input: dict[str, Any] = {"op": op}
            source_path = str(params.get("source_path") or "").strip()
            if source_path:
                step_input["source_path"] = source_path
            extra = params.get("parameters")
            if isinstance(extra, dict):
                step_input.update(extra)
            steps = [
                StepSpec(
                    step_type=f"blender_{op}",
                    resource_class="BLENDER",
                    input=step_input,
                    timeout_seconds=1800,
                    max_attempts=2,
                )
            ]
            if params.get("register_asset") is True:
                steps.append(
                    StepSpec(
                        step_type="asset_register",
                        resource_class="CPU_IO",
                        depends_on=[0],
                        input={"asset_type": "MODEL", "source": "BLENDER"},
                        timeout_seconds=300,
                        max_attempts=2,
                    )
                )
            task, deduplicated = services.tasks.create(
                TaskCreateRequest(
                    request_text=text or f"Blender {op}",
                    session_id=session_id,
                    parameters=step_input,
                    steps=steps,
                    auto_approve=True,
                )
            )
            task_id = task.get("task_id")
            return {
                "success": True,
                "task_id": task_id,
                "status": task.get("status"),
                "op": op,
                "deduplicated": deduplicated,
                "message": f"已提交 Blender {op} 作业，任务 {task_id}。",
            }

        def hook(tool_name: str, params: dict[str, Any]) -> dict[str, Any]:
            if tool_name == "list_comfyui_workflows":
                listing = services.workflows.list_workflows(
                    enabled=None if params.get("include_disabled") else True
                )
                items = listing.get("items") or []
                return {
                    "success": True,
                    "data": {
                        "count": len(items),
                        "workflows": [
                            {
                                "workflow_id": item.get("workflow_id") or item.get("id"),
                                "name": item.get("name"),
                                "description": item.get("description"),
                                "category": item.get("category"),
                                "enabled": item.get("enabled"),
                            }
                            for item in items
                        ],
                    },
                }

            if tool_name == "run_comfyui_workflow":
                return _run_comfyui(params)

            if tool_name == "run_blender_job":
                return _run_blender(params)

            if tool_name == "get_task_progress":
                task_id = _task_id_of(params)
                if not task_id:
                    return {"success": False, "error": "task_id 不能为空"}
                from api.v1.tasks import _progress_payload

                return {"success": True, "data": _progress_payload(services.tasks.get(task_id), services)}

            if tool_name == "get_comfyui_progress":
                task_id = _task_id_of(params)
                if not task_id:
                    return {"success": False, "error": "task_id 不能为空"}
                adapter = getattr(services, "comfyui", None)
                if adapter is None:
                    return {"success": False, "error": "ComfyUI 适配器未初始化"}
                progress = adapter.progress_for_task(task_id)
                if progress is None:
                    return {
                        "success": False,
                        "error": f"未找到任务 {task_id} 的 ComfyUI prompt（仅能查询当前进程内提交过的任务）",
                    }
                return {"success": True, "data": progress}

            if tool_name == "get_blender_progress":
                task_id = _task_id_of(params)
                if not task_id:
                    return {"success": False, "error": "task_id 不能为空"}
                client = getattr(services, "blender", None)
                if client is None:
                    return {"success": False, "error": "Blender 执行器未注册（检查 BLENDER_PATH）"}
                progress = client.job_progress(task_id)
                if progress is None:
                    return {
                        "success": False,
                        "error": f"未找到 Blender 作业 {task_id}（作业记录仅存在于当前进程内）",
                    }
                return {"success": True, "data": progress}

            if tool_name == "get_blender_status":
                client = getattr(services, "blender", None)
                if client is None:
                    return {
                        "success": True,
                        "data": {"configured": False, "ok": False, "path": None},
                    }
                return {
                    "success": True,
                    "data": {"configured": True, "path": client.blender_path, **client.probe()},
                }

            if tool_name.startswith("blender_live_"):
                client = getattr(services, "blender_live", None)
                if client is None:
                    return {
                        "success": False,
                        "error_code": "LIVE_NOT_CONFIGURED",
                        "error": "Blender 实时桥客户端未初始化（检查 BLENDER_LIVE_* 配置）",
                    }
                from adapters.blender import live_contract
                from adapters.blender.live_client import LiveBlenderError
                from adapters.blender.live_contract import LiveContractError

                try:
                    if tool_name == "blender_live_status":
                        return {"success": True, "data": client.probe()}

                    if tool_name == "blender_live_scene":
                        object_name = str(params.get("object_name") or "").strip()
                        if object_name:
                            data = client.object_info(object_name)
                        else:
                            data = client.scene_info(
                                name_filter=str(params.get("name_filter") or ""),
                                limit=int(params.get("limit") or 200),
                                include_materials=bool(params.get("include_materials", True)),
                            )
                        return {"success": True, "data": data}

                    if tool_name == "blender_live_apply":
                        op = str(params.get("op") or "").strip().lower()
                        if not op:
                            return {
                                "success": False,
                                "error_code": "LIVE_PARAM_MISSING",
                                "error": "op 不能为空",
                            }
                        raw_params = params.get("params")
                        if not isinstance(raw_params, dict):
                            raw_params = {}
                        data = client.apply(op, raw_params)
                        return {
                            "success": True,
                            "data": data,
                            "message": "已在 Blender 中" + live_contract.describe_apply(op, raw_params),
                        }

                    if tool_name == "blender_live_exec":
                        data = client.exec_python(
                            str(params.get("code") or ""),
                            confirm=params.get("confirm") is True,
                        )
                        return {
                            "success": True,
                            "data": data,
                            "message": "已在 Blender 中执行 Python 代码",
                        }
                except LiveContractError as exc:
                    return {
                        "success": False,
                        "error_code": exc.code,
                        "error": exc.message,
                        "details": exc.details,
                    }
                except LiveBlenderError as exc:
                    return {
                        "success": False,
                        "error_code": exc.code,
                        "error": exc.message,
                        "retryable": exc.retryable,
                        "details": exc.details,
                    }
                except (TypeError, ValueError) as exc:
                    return {
                        "success": False,
                        "error_code": "LIVE_PARAM_INVALID",
                        "error": f"参数类型不正确: {exc}",
                    }

            return {"success": False, "error": f"未知后端工具: {tool_name}"}

        return hook

    @app.post("/api/chat", response_model=ChatResponseModel)
    async def chat(body: ChatRequest) -> ChatResponseModel:
        session = session_store.get_or_create(body.session_id)
        text = body.message.strip()
        scope = body.scope or "ue"
        services = getattr(app.state, "v1", None)

        if services is not None:
            session.production_hook = _production_hook(services, session.session_id, text)
            session.backend_hook = _backend_hook(services, session.session_id, text)

            # 三段串联 24s 视频：参考图标记 + --- 三段分节剧本，确定性拦截，
            # 不依赖对话 LLM（小模型无法可靠编排此类请求）。
            from chat_planner import plan_video_chain

            chain = plan_video_chain(text)
            if chain is not None:
                if chain.get("error"):
                    reply = chain["error"]
                    error = "VALIDATION_ERROR"
                else:
                    from api.v1.generate import _build_chain_steps, _validate_chain_parameters
                    from tasks.models import TaskCreateRequest

                    try:
                        params = chain["parameters"]
                        _validate_chain_parameters(params)
                        task, _dedup = services.tasks.create(
                            TaskCreateRequest(
                                request_text=(
                                    "三段串联24秒: "
                                    + str(params["prompts"][0])[:100]
                                ),
                                session_id=session.session_id,
                                parameters=params,
                                steps=_build_chain_steps(params),
                                auto_approve=True,
                            )
                        )
                        reply = (
                            f"已提交三段串联任务 {task.get('task_id')}"
                            "（3×8s 自动抽尾帧接缝并拼接 24 秒成片，全程约 30-60 分钟），"
                            "可在「任务」面板查看实时进度。"
                        )
                        error = None
                    except AppError as exc:
                        reply = f"创建串联任务失败：{exc.message}"
                        error = exc.error_code
                _record_chat(session.session_id, "user", text, scope)
                _record_chat(session.session_id, "assistant", reply, scope)
                return ChatResponseModel(
                    session_id=session.session_id,
                    reply=reply,
                    tool_executions=[],
                    error=error,
                )

            decision = plan_from_message(text)
            if decision is not None:
                if decision.follow_up:
                    reply = decision.follow_up
                    error = None
                else:
                    plan, workflow = resolve_workflow(decision)
                    try:
                        result = _create_production_task(
                            services,
                            session.session_id,
                            text,
                            plan.template,
                            workflow,
                            plan.parameters,
                            plan.ue_target,
                        )
                        reply = (
                            f"已把请求提交为生产任务 {result['task_id']}（{plan.goal}），"
                            "可在「任务」面板查看进度和报告。"
                        )
                        error = None
                    except AppError as exc:
                        reply = f"创建任务失败：{exc.message}"
                        error = exc.error_code
                _record_chat(session.session_id, "user", text, scope)
                _record_chat(session.session_id, "assistant", reply, scope)
                return ChatResponseModel(
                    session_id=session.session_id,
                    reply=reply,
                    tool_executions=[],
                    error=error,
                )

        result = session.chat(text)
        reply = result.reply or result.error or "（无回复）"
        _record_chat(session.session_id, "user", text, scope)
        _record_chat(session.session_id, "assistant", reply, scope)
        return ChatResponseModel(
            session_id=session.session_id,
            reply=reply,
            tool_executions=[
                {
                    "tool": ex.tool,
                    "params": ex.params,
                    "success": ex.success,
                    "result": ex.result,
                }
                for ex in result.tool_executions
            ],
            error=result.error,
        )

    @app.post("/api/chat/reset")
    async def reset_chat(body: ResetRequest) -> dict[str, str]:
        session_store.reset(body.session_id)
        return {"status": "ok"}

    @app.post("/api/chat/append")
    async def append_chat(body: AppendMessageRequest) -> dict[str, Any]:
        """界面消息存档：生成对话（参考图 / 进度 / 结果）统一写进聊天历史。"""
        session_id = (body.session_id or "").strip() or f"chat-{uuid4().hex[:12]}"
        _record_chat(
            session_id,
            body.role,
            body.content or "",
            body.scope or "ue",
            kind=body.kind or "text",
            meta=body.meta,
            uid=body.uid,
        )
        return {"status": "ok", "session_id": session_id}

    @app.get("/api/chat/sessions")
    async def chat_sessions(limit: int = 20, scope: str | None = None) -> dict[str, Any]:
        return {"items": history_store.sessions(scope=scope, limit=max(1, min(limit, 100)))}

    @app.get("/api/chat/history")
    async def chat_history(session_id: str, limit: int = 200, scope: str | None = None) -> dict[str, Any]:
        return {
            "session_id": session_id,
            "items": history_store.history(session_id, scope=scope, limit=max(1, min(limit, 500))),
        }

    # 短剧平台前端文件禁用启发式缓存：迭代期改动刷新即可见
    @app.middleware("http")
    async def _no_cache_drama_pages(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/static/studio/drama_pages/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    if THREE_R186_DIR.is_dir():
        app.mount("/three-r186", StaticFiles(directory=str(THREE_R186_DIR)), name="three-r186")

    # 新增 v1 API：独立挂载，失败时不影响旧路由
    current = cfg()
    if current.api_v1_enabled:
        try:
            from api.v1 import install_v1

            install_v1(app, current)
        except Exception as exc:  # noqa: BLE001 - 旧 GUI 必须继续可用
            logger.exception("v1 API 初始化失败，旧路由继续运行: %s", exc)
            app.state.v1 = None
            app.state.v1_error = str(exc)

    return app


app = create_app()


def main() -> None:
    startup = get_config()
    parser = argparse.ArgumentParser(description="AIUEBridge Web GUI")
    parser.add_argument("--host", default=startup.web_host)
    parser.add_argument("--port", type=int, default=startup.web_port)
    parser.add_argument("--reload", action="store_true", default=startup.web_debug)
    args = parser.parse_args()

    from logging_setup import setup_logging

    log_file = setup_logging(
        startup.log_dir,
        level=startup.log_level,
        max_bytes=startup.log_max_bytes,
        backup_count=startup.log_backup_count,
    )

    print("=" * 56)
    print("  AIUEBridge Web GUI")
    print("=" * 56)
    print(f"  打开浏览器: http://{args.host}:{args.port}")
    print(f"  UE Bridge  : {startup.ue_bridge_url}")
    print(f"  Ollama     : {startup.ollama_url}  模型: {startup.ollama_model}")
    print(f"  日志文件   : {log_file}")
    print("=" * 56)

    uvicorn.run("web_app:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
