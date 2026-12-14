"""AIUEBridge Web / CLI 统一配置。"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

_ENV_PATH = Path(__file__).parent / ".env"
load_dotenv(_ENV_PATH)


def _env_bool(key: str, default: bool) -> bool:
    raw = os.environ.get(key)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


class ConfigError(ValueError):
    """集中校验失败。消息只含字段名和约束，不含令牌或密码。"""

    def __init__(self, errors: list[str]) -> None:
        self.errors = list(errors)
        super().__init__("配置校验失败: " + "; ".join(self.errors))


_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})
_USERNAME = re.compile(r"[A-Za-z0-9_.-]{1,32}")


def _check_http_url(value: str, field: str, errors: list[str]) -> None:
    parsed = urlsplit(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        errors.append(f"{field} 必须是 http 或 https 地址")


def _check_positive(value: float, field: str, upper: float, errors: list[str]) -> None:
    if not (0 < value <= upper):
        errors.append(f"{field} 必须是大于 0 且不超过 {upper:g} 的数")


def validate_config(cfg: AppConfig) -> list[str]:
    """返回字段级错误。空列表表示通过。"""
    errors: list[str] = []
    _check_http_url(cfg.ue_bridge_url, "UE_BRIDGE_URL", errors)
    _check_http_url(cfg.ollama_url, "OLLAMA_URL", errors)
    _check_http_url(cfg.comfyui_url, "COMFYUI_URL", errors)
    _check_positive(cfg.ue_bridge_timeout, "UE_BRIDGE_TIMEOUT", 86400, errors)
    _check_positive(cfg.ollama_timeout, "OLLAMA_TIMEOUT", 86400, errors)
    _check_positive(cfg.ollama_pull_timeout, "OLLAMA_PULL_TIMEOUT", 86400, errors)
    _check_positive(cfg.shell_timeout, "SHELL_TIMEOUT", 86400, errors)
    _check_positive(cfg.comfyui_timeout, "COMFYUI_TIMEOUT", 86400, errors)
    _check_positive(cfg.comfyui_ws_timeout, "COMFYUI_WS_TIMEOUT", 86400, errors)
    _check_positive(cfg.blender_timeout, "BLENDER_TIMEOUT", 86400, errors)
    if not (1 <= cfg.blender_max_concurrency <= 8):
        errors.append("BLENDER_MAX_CONCURRENCY 必须在 1 到 8 之间")
    if cfg.blender_min_free_vram_mb < 0:
        errors.append("BLENDER_MIN_FREE_VRAM_MB 不能为负数")
    if not (1 <= cfg.blender_live_port <= 65535):
        errors.append("BLENDER_LIVE_PORT 必须在 1 到 65535 之间")
    _check_positive(cfg.blender_live_timeout, "BLENDER_LIVE_TIMEOUT", 86400, errors)
    if len(cfg.blender_live_token) > 256:
        errors.append("BLENDER_LIVE_TOKEN 不能超过 256 个字符")
    if not cfg.blender_live_host or any(ch.isspace() or ch in "/\\" for ch in cfg.blender_live_host):
        errors.append("BLENDER_LIVE_HOST 必须是不含空格和斜杠的地址")
    if cfg.blender_live_host not in {"127.0.0.1", "localhost", "::1"}:
        errors.append("BLENDER_LIVE_HOST 只能是 127.0.0.1 / localhost / ::1（插件只监听回环地址）")
    if not (1 <= cfg.web_port <= 65535):
        errors.append("WEB_PORT 必须在 1 到 65535 之间")
    if not cfg.web_host or any(ch.isspace() or ch in "/\\" for ch in cfg.web_host):
        errors.append("WEB_HOST 必须是不含空格和斜杠的监听地址")
    if not cfg.ollama_model.strip():
        errors.append("OLLAMA_MODEL 不能为空")
    if not cfg.ollama_keep_alive.strip():
        errors.append("OLLAMA_KEEP_ALIVE 不能为空")
    if not (1 <= cfg.max_tool_rounds <= 32):
        errors.append("MAX_TOOL_ROUNDS 必须在 1 到 32 之间")
    if cfg.log_level not in _LOG_LEVELS:
        errors.append("LOG_LEVEL 必须是 DEBUG、INFO、WARNING、ERROR 或 CRITICAL")
    if cfg.log_max_bytes <= 0:
        errors.append("LOG_MAX_BYTES 必须大于 0")
    if not (1 <= cfg.log_backup_count <= 50):
        errors.append("LOG_BACKUP_COUNT 必须在 1 到 50 之间")
    if not (1 <= cfg.backup_keep <= 100):
        errors.append("BACKUP_KEEP 必须在 1 到 100 之间")
    if cfg.asset_max_bytes <= 0 or cfg.project_max_file_bytes <= 0:
        errors.append("ASSET_MAX_BYTES 和 PROJECT_MAX_FILE_BYTES 必须大于 0")
    if not cfg.data_root or not cfg.db_path or not cfg.log_dir or not cfg.backup_dir:
        errors.append("DATA_ROOT、DB_PATH、LOG_DIR、BACKUP_DIR 不能为空")
    if len(cfg.web_auth_token) > 512 or len(cfg.auth_bootstrap_password) > 256:
        errors.append("WEB_AUTH_TOKEN 或 AUTH_BOOTSTRAP_PASSWORD 超过长度上限")
    if cfg.auth_bootstrap_user:
        if not _USERNAME.fullmatch(cfg.auth_bootstrap_user):
            errors.append("AUTH_BOOTSTRAP_USER 只能包含字母、数字、点、下划线和短横线，最长 32")
        if len(cfg.auth_bootstrap_password) < 8:
            errors.append("设置 AUTH_BOOTSTRAP_USER 时，AUTH_BOOTSTRAP_PASSWORD 至少 8 位")
    if not (300 <= cfg.auth_session_ttl_seconds <= 7 * 24 * 3600):
        errors.append("AUTH_SESSION_TTL_SECONDS 必须在 300 到 604800 之间")
    if cfg.enterprise_jwt_secret and len(cfg.enterprise_jwt_secret) < 16:
        errors.append("ENTERPRISE_JWT_SECRET 至少 16 位")
    if not cfg.enterprise_jwt_issuer or any(ch.isspace() for ch in cfg.enterprise_jwt_issuer):
        errors.append("ENTERPRISE_JWT_ISSUER 不能为空或包含空白")
    for origin in (item.strip() for item in cfg.cors_allow_origins.split(",") if item.strip()):
        _check_http_url(origin, "CORS_ALLOW_ORIGINS", errors)
    return errors


@dataclass(frozen=True)
class AppConfig:
    # UE 插件
    ue_bridge_url: str
    ue_bridge_timeout: float

    # Ollama
    ollama_url: str
    ollama_model: str
    ollama_timeout: float
    ollama_keep_alive: str
    ollama_pull_timeout: float

    # Web GUI
    web_host: str
    web_port: int
    web_debug: bool
    web_auth_token: str
    cors_allow_origins: str

    # Agent
    max_tool_rounds: int
    system_prompt: str

    # Shell（本地 CMD）
    shell_enabled: bool
    shell_cwd: str
    shell_timeout: float
    shell_allow_commands: str

    # 项目浏览器（磁盘扫描）
    ue_project_path: str
    project_allow_roots: str
    project_max_file_bytes: int

    # 数据目录 / v1 API（新增，不影响旧键）
    data_root: str
    db_path: str
    api_v1_enabled: bool
    scheduler_enabled: bool
    comfyui_url: str
    comfyui_timeout: float
    comfyui_ws_timeout: float
    asset_max_bytes: int

    # 日志（新增，不影响旧键）
    log_dir: str
    log_level: str
    log_max_bytes: int
    log_backup_count: int

    # 备份（新增，不影响旧键）
    backup_dir: str
    backup_keep: int

    # 局域网账号（共享令牌仍可用；留空则不引导管理员）
    auth_bootstrap_user: str
    auth_bootstrap_password: str
    auth_session_ttl_seconds: int

    # RuoYi 企业 JWT。空密钥表示不接受企业令牌。
    enterprise_jwt_secret: str
    enterprise_jwt_issuer: str

    # Blender 桥接（headless 子进程）。blender_path 留空时启动自动探测。
    blender_path: str = ""
    blender_timeout: float = 900.0
    blender_max_concurrency: int = 1
    blender_gpu_enabled: bool = False
    blender_min_free_vram_mb: int = 2048
    blender_keep_workdir: bool = False

    # Blender 实时会话桥（连接用户已经打开的 GUI，插件监听 127.0.0.1）。
    blender_live_host: str = "127.0.0.1"
    blender_live_port: int = 9877
    blender_live_token: str = ""
    blender_live_timeout: float = 30.0
    blender_live_allow_exec: bool = False

    @classmethod
    def load(cls) -> AppConfig:
        web_host = os.environ.get("WEB_HOST", "127.0.0.1")
        mcp_root = str(Path(__file__).parent.resolve())
        repo_root = Path(__file__).parent.parent.resolve()

        data_root_raw = os.environ.get("DATA_ROOT", "").strip()
        if data_root_raw:
            data_path = Path(data_root_raw).expanduser()
            if not data_path.is_absolute():
                data_path = repo_root / data_path
        else:
            data_path = repo_root / "Saved" / "AIUEBridgeData"
        data_root = str(data_path.resolve())

        db_path_raw = os.environ.get("DB_PATH", "").strip()
        if db_path_raw:
            db_path = Path(db_path_raw).expanduser()
            if not db_path.is_absolute():
                db_path = repo_root / db_path
        else:
            db_path = Path(data_root) / "database" / "aiuebridge.db"

        try:
            loaded = cls(
            ue_bridge_url=os.environ.get("UE_BRIDGE_URL", "http://127.0.0.1:8765").rstrip("/"),
            ue_bridge_timeout=float(os.environ.get("UE_BRIDGE_TIMEOUT", "60")),
            ollama_url=os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"),
            ollama_model=os.environ.get("OLLAMA_MODEL", "qwen2.5:7b"),
            ollama_timeout=float(os.environ.get("OLLAMA_TIMEOUT", "120")),
            ollama_keep_alive=os.environ.get("OLLAMA_KEEP_ALIVE", "24h"),
            ollama_pull_timeout=float(os.environ.get("OLLAMA_PULL_TIMEOUT", "1800")),
            web_host=web_host,
            web_port=int(os.environ.get("WEB_PORT", "8080")),
            web_debug=_env_bool("WEB_DEBUG", False),
            web_auth_token=os.environ.get("WEB_AUTH_TOKEN", "").strip(),
            cors_allow_origins=os.environ.get("CORS_ALLOW_ORIGINS", "").strip(),
            max_tool_rounds=int(os.environ.get("MAX_TOOL_ROUNDS", "8")),
            system_prompt=os.environ.get(
                "SYSTEM_PROMPT",
                """你是 AIUEBridge 助手，负责将用户的自然语言请求转化为 Unreal Engine、ComfyUI 与 Blender 操作。

规则：
1. 使用提供的工具函数来操作 UE，不要假装已经执行。
2. 创建蓝图后，记住返回的 asset_path，后续操作使用完整路径。
3. 路径使用 /Game/... 格式。
4. 若用户请求不明确，先询问必要信息（名称、路径、类型）。
5. 操作完成后，用简洁中文总结结果。
6. 若无法连接 UE 或工具失败，如实告知用户。
7. 用户要求「列出 /Game 下蓝图/资产」时，必须调用 scan_blueprint_assets（不要用 list_assets 的 Blueprint 过滤），并在回复中按类别完整列出：Blueprint 类、Blueprint Interface、Widget Blueprint、Input Action、Input Mapping Context、Enum、Struct、DataTable 等，不要只列 BP_ 开头的蓝图类。
8. 纹理生成、蓝图搭建、Widget 搭建、Gameplay 配置这类「生产请求」，一律调用 run_production_template 创建任务（异步执行），不要直接调用单个 UE 工具硬做；参数不全时先向用户追问，补齐后再调用。创建成功后把 task_id 告诉用户，并提示在「任务」面板查看进度。用户明确要求导入纹理、建材质、保存资产、截图或查看项目信息时，可以调用对应的 import_texture、create_material_from_texture、set_material_texture_parameter、save_asset、capture_editor_screenshot、get_project_info。
9. 用户要求把纹理/材质设为场景 Actor（如 Cube）的材质时，必须调用 set_actor_material：actor_label 用关卡中的 Actor 标签，material_path 用已有材质路径；若只有纹理还没有材质，先调用 create_material_from_texture 建材质，再用它返回的 asset_path 调用 set_actor_material。set_material_texture_parameter 只改材质资产参数，不会赋给场景 Actor，不能替代本步骤。
10. 控制 ComfyUI：先用 list_comfyui_workflows 查看可用工作流，再调用 run_comfyui_workflow 提交（异步任务）。workflow_id 必须来自该列表中真实存在的项，参数键名需匹配工作流 schema；不要编造 workflow_id。
11. 控制 Blender：先调用 get_blender_status 确认可用（返回支持的 op），再调用 run_blender_job。op 取 import/uv/lod/optimize/preview/export，source_path 必须是磁盘上的真实模型文件路径；缺少路径时先向用户追问。
12. 查询进度：统一进度用 get_task_progress，ComfyUI/Blender 原生进度用 get_comfyui_progress / get_blender_progress。提交类工具返回 task_id 后，务必把 task_id 告诉用户，并提示在「任务」面板查看实时进度。task_id 只能取自提交类工具的返回值（T- 开头）；没有真实 task_id 时禁止调用进度查询，严禁使用文档示例或占位符（如 T-XXXX）。
13. 上述提交类工具都是异步的：不要在工具返回后声称「已完成渲染/渲染成功」，只说明已提交及 task_id。
14. 视频生成（聊天框上传的参考图会以「[已上传参考图: 文件名, ...]」附在用户消息末尾，文件名必须原样用作 image/first_image/keyframes 参数值）：
    a. 单段 8 秒：有首帧图用 img2vid_minimax_h3（参数 image），纯文字用 text2vid_minimax_h3，通过 run_comfyui_workflow 提交。
    b. 三段串联 24 秒成片（剧本用单独一行 --- 分成正好 3 段）：用 run_comfyui_workflow 且 workflow_id="video_chain24"。parameters 必填：chain_mode、prompts（3 段提示词数组，去掉 --- 分隔符）、以及图片参数——上传 1 张图时 chain_mode="auto"、first_image=该图文件名；上传 4 张图时 chain_mode="keyframe"、keyframes=4 个文件名（相邻段共享接缝）；上传 6 张图时 chain_mode="keyframe"、keyframes=6 个文件名（按顺序两两配对：每段独立首尾帧）。可选 width/height/steps/seed。
    c. 提交前参数不全（缺图片或剧本分节不对）时，先向用户说明缺什么，不要调用工具，更不要猜测 task_id。
15. 控制「用户已经打开的 Blender 界面」用实时工具：先调用 blender_live_status 探测是否已连通；用 blender_live_scene 查看对象名与场景状态；用 blender_live_apply 执行结构化操作（create_object/delete_object/transform_object/duplicate_object/rename_object/assign_material/add_light/set_camera/select_objects/set_frame/render_preview/save_blend/import_file/export_scene），旋转参数 rotation 使用角度制。实时工具直接修改用户当前场景：对象名不确定时先查询，不要猜；每次成功后简要说明改了哪些对象。blender_live_exec 会执行任意 Python，只有在用户明确要求且服务端允许时才可调用，并且必须显式传 confirm=true。

可用工具涵盖：资产扫描、蓝图创建/读取/修改、GameMode 类默认配置、Widget、Input、DataTable、GameplayTag、ComfyUI 工作流生成、Blender 模型处理，以及任务化的生产模板。""",
            ),
            shell_enabled=_env_bool("ENABLE_SHELL", False),
            shell_cwd=os.environ.get("SHELL_CWD", mcp_root),
            shell_timeout=float(os.environ.get("SHELL_TIMEOUT", "120")),
            shell_allow_commands=os.environ.get("SHELL_ALLOW_COMMANDS", "").strip(),
            ue_project_path=os.environ.get("UE_PROJECT_PATH", "").strip(),
            project_allow_roots=os.environ.get("PROJECT_ALLOW_ROOTS", "").strip(),
            project_max_file_bytes=int(os.environ.get("PROJECT_MAX_FILE_BYTES", "524288")),
            data_root=data_root,
            db_path=str(db_path.resolve()),
            api_v1_enabled=_env_bool("API_V1_ENABLED", True),
            scheduler_enabled=_env_bool("SCHEDULER_ENABLED", True),
            comfyui_url=os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188").rstrip("/"),
            comfyui_timeout=float(os.environ.get("COMFYUI_TIMEOUT", "30")),
            comfyui_ws_timeout=float(os.environ.get("COMFYUI_WS_TIMEOUT", "300")),
            # 3D 生成的 GLB 常见 70~120MB，默认上限需要容纳模型资产。
            asset_max_bytes=int(os.environ.get("ASSET_MAX_BYTES", str(512 * 1024 * 1024))),
            log_dir=os.environ.get("LOG_DIR", str(Path(data_root) / "logs")),
            log_level=os.environ.get("LOG_LEVEL", "INFO").strip().upper() or "INFO",
            log_max_bytes=int(os.environ.get("LOG_MAX_BYTES", str(10 * 1024 * 1024))),
            log_backup_count=int(os.environ.get("LOG_BACKUP_COUNT", "5")),
            backup_dir=os.environ.get("BACKUP_DIR", str(Path(data_root) / "backups")),
            backup_keep=int(os.environ.get("BACKUP_KEEP", "7")),
            auth_bootstrap_user=os.environ.get("AUTH_BOOTSTRAP_USER", "").strip(),
            auth_bootstrap_password=os.environ.get("AUTH_BOOTSTRAP_PASSWORD", ""),
            auth_session_ttl_seconds=int(os.environ.get("AUTH_SESSION_TTL_SECONDS", "43200")),
            enterprise_jwt_secret=os.environ.get("ENTERPRISE_JWT_SECRET", "").strip(),
            enterprise_jwt_issuer=os.environ.get("ENTERPRISE_JWT_ISSUER", "ruoyi-enterprise").strip()
            or "ruoyi-enterprise",
            blender_path=os.environ.get("BLENDER_PATH", "").strip(),
            blender_timeout=float(os.environ.get("BLENDER_TIMEOUT", "900")),
            blender_max_concurrency=int(os.environ.get("BLENDER_MAX_CONCURRENCY", "1")),
            blender_gpu_enabled=_env_bool("BLENDER_GPU_ENABLED", False),
            blender_min_free_vram_mb=int(os.environ.get("BLENDER_MIN_FREE_VRAM_MB", "2048")),
            blender_keep_workdir=_env_bool("BLENDER_KEEP_WORKDIR", False),
            blender_live_host=os.environ.get("BLENDER_LIVE_HOST", "127.0.0.1").strip()
            or "127.0.0.1",
            blender_live_port=int(os.environ.get("BLENDER_LIVE_PORT", "9877")),
            blender_live_token=os.environ.get("BLENDER_LIVE_TOKEN", "").strip(),
            blender_live_timeout=float(os.environ.get("BLENDER_LIVE_TIMEOUT", "30")),
            blender_live_allow_exec=_env_bool("BLENDER_LIVE_ALLOW_EXEC", False),
            )
        except ConfigError:
            raise
        except (TypeError, ValueError) as exc:
            raise ConfigError(["配置项类型无法解析，请检查端口、超时和整数项"]) from exc
        errors = validate_config(loaded)
        if errors:
            raise ConfigError(errors)
        return loaded

    def public_dict(self) -> dict:
        """返回可暴露给前端的非敏感配置。"""
        return {
            "ue_bridge_url": self.ue_bridge_url,
            "ollama_url": self.ollama_url,
            "ollama_model": self.ollama_model,
            "web_host": self.web_host,
            "web_port": self.web_port,
            "auth_enabled": bool(self.web_auth_token),
            "cors_allow_origins": self.cors_allow_origins,
            "max_tool_rounds": self.max_tool_rounds,
            "shell_enabled": self.shell_enabled,
            "shell_cwd": self.shell_cwd,
            "ue_project_path": self.ue_project_path,
            # 新增字段（只追加，旧前端可忽略）
            "data_root": self.data_root,
            "api_v1_enabled": self.api_v1_enabled,
            "comfyui_url": self.comfyui_url,
        }


_cached_config: AppConfig | None = None
_runtime_ollama_model: str | None = None
_model_pinned: bool = False


def get_ollama_model() -> str:
    """返回当前用于对话的 Ollama 模型名。"""
    if _runtime_ollama_model:
        return _runtime_ollama_model
    return get_config().ollama_model


def pin_ollama_model(model: str) -> str:
    """用户手动指定模型（不再自动跟随 Ollama 运行中的模型）。"""
    global _runtime_ollama_model, _model_pinned
    _runtime_ollama_model = model.strip()
    _model_pinned = True
    return _runtime_ollama_model


def sync_ollama_model(installed: list[str], running: list[str]) -> str:
    """根据 Ollama 状态同步活跃模型；未手动锁定时跟随运行中的模型。"""
    global _runtime_ollama_model
    cfg_model = get_config().ollama_model

    if not _model_pinned and running:
        _runtime_ollama_model = running[0]
    elif _runtime_ollama_model is None:
        if cfg_model in installed:
            _runtime_ollama_model = cfg_model
        elif installed:
            _runtime_ollama_model = installed[0]

    if _runtime_ollama_model and installed and _runtime_ollama_model not in installed:
        _runtime_ollama_model = installed[0]

    return get_ollama_model()


def is_ollama_model_pinned() -> bool:
    return _model_pinned


def clear_ollama_model_override() -> None:
    global _runtime_ollama_model, _model_pinned
    _runtime_ollama_model = None
    _model_pinned = False


def get_config() -> AppConfig:
    """返回当前配置（首次调用时从 .env 加载）。"""
    global _cached_config
    if _cached_config is None:
        load_dotenv(_ENV_PATH)
        _cached_config = AppConfig.load()
    return _cached_config


def reload_config() -> AppConfig:
    """重新读取 mcp_server/.env 并更新运行时配置。"""
    global _cached_config
    load_dotenv(_ENV_PATH, override=True)
    _cached_config = AppConfig.load()
    clear_ollama_model_override()
    return _cached_config


CONFIG = get_config()
