"""v1 运维路由：数据备份/恢复 + 日志查看。

安全约束：
- 备份创建/恢复仅允许本机（loopback）调用，恢复前自动做安全备份。
- 日志仅允许读取 ``{log_dir}/aiuebridge.log`` 及其轮转文件，返回行数受限。
- 备份/日志文件名均做白名单校验，杜绝路径穿越。
"""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, Query, Request

from api.v1.http_utils import ok, require_loopback
from api.v1.services import V1Services
from observability.errors import AppError
from observability.resources import collect_resources
from storage import backup as backup_mod
from storage.backup import BACKUP_PREFIX, BACKUP_SUFFIX

BACKUP_NAME_RE = re.compile(r"^aiuebridge_backup_\d{8}_\d{6}\.zip$")
LOG_NAME_RE = re.compile(r"^aiuebridge\.log(\.\d+)?$")
MAX_LOG_LINES = 1000
_TAIL_CHUNK = 64 * 1024


def _resolve_backup(backup_dir: Path, name: str) -> Path:
    """把 URL 里的备份名解析为 backup_dir 内的文件，拒绝越界/不存在。"""
    if not BACKUP_NAME_RE.match(name):
        raise AppError(400, "INVALID_BACKUP_NAME", "非法备份文件名", details={"name": name})
    candidate = (backup_dir / name).resolve()
    if candidate.parent != backup_dir.resolve():
        raise AppError(400, "INVALID_BACKUP_NAME", "备份路径越界", details={"name": name})
    if not candidate.is_file():
        raise AppError(404, "BACKUP_NOT_FOUND", f"备份不存在: {name}")
    return candidate


def _tail_lines(path: Path, max_lines: int) -> list[str]:
    """读取文件末尾 max_lines 行（按块倒读，避免大文件全量加载）。"""
    size = path.stat().st_size
    buffer = b""
    with path.open("rb") as fh:
        pos = size
        while pos > 0 and buffer.count(b"\n") <= max_lines:
            step = min(_TAIL_CHUNK, pos)
            pos -= step
            fh.seek(pos)
            buffer = fh.read(step) + buffer
    lines = buffer.decode("utf-8", errors="replace").splitlines()
    return lines[-max_lines:]


def build_router(services: V1Services) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["ops"])
    config = services.config

    @router.get("/backups")
    def list_all_backups():
        items = backup_mod.list_backups(config.backup_dir)
        return ok({"items": items, "backup_dir": str(config.backup_dir), "prefix": BACKUP_PREFIX, "suffix": BACKUP_SUFFIX})

    @router.post("/backups")
    def create_backup(request: Request):
        require_loopback(request)
        try:
            info = backup_mod.create_backup(
                config.data_root,
                config.db_path,
                config.backup_dir,
                keep=config.backup_keep,
            )
        except backup_mod.BackupError as exc:
            raise AppError(500, "BACKUP_FAILED", str(exc)) from exc
        return ok(info, status_code=201)

    @router.post("/backups/{name}/restore")
    def restore_backup(name: str, request: Request):
        require_loopback(request)
        zip_path = _resolve_backup(Path(config.backup_dir), name)
        try:
            info = backup_mod.restore_backup(
                zip_path,
                config.data_root,
                config.db_path,
                config.backup_dir,
            )
        except backup_mod.BackupError as exc:
            raise AppError(500, "RESTORE_FAILED", str(exc)) from exc
        # 数据库文件已被整体替换，运行中的连接仍指向旧句柄，建议重启服务
        info["restart_required"] = True
        return ok(info)

    @router.delete("/backups/{name}")
    def delete_backup(name: str, request: Request):
        require_loopback(request)
        target = _resolve_backup(Path(config.backup_dir), name)
        target.unlink()
        return ok({"deleted": name})

    @router.get("/system/resources")
    def system_resources():
        return ok(collect_resources(config.data_root))

    @router.get("/system/token-usage")
    def system_token_usage(days: int = Query(default=30, ge=1, le=365)):
        """模型用量总览：LLM token（按 Ollama 模型精确统计）+ ComfyUI 生成（按工作流/模型计任务数）。

        扩散模型不消耗 token，故 generation 段以任务数/成功数计量。
        """
        from observability.token_usage import get_token_store

        llm = get_token_store().summary(days=days)

        # ComfyUI / 生成侧：按 workflow_id 聚合任务量（tasks 表持久化于主库）。
        generation: dict[str, Any] = {"items": [], "total_tasks": 0}
        try:
            import sqlite3

            conn = sqlite3.connect(config.db_path, timeout=10)
            conn.row_factory = sqlite3.Row
            try:
                rows = conn.execute(
                    "SELECT workflow_id,"
                    " COUNT(*) AS tasks,"
                    " SUM(CASE WHEN status = 'SUCCEEDED' THEN 1 ELSE 0 END) AS succeeded,"
                    " SUM(CASE WHEN status = 'FAILED' THEN 1 ELSE 0 END) AS failed,"
                    " MAX(finished_at) AS last_used"
                    " FROM tasks"
                    " WHERE workflow_id IS NOT NULL AND workflow_id != ''"
                    " GROUP BY workflow_id"
                    " ORDER BY tasks DESC"
                ).fetchall()
                generation["items"] = [dict(r) for r in rows]
                generation["total_tasks"] = sum(int(r["tasks"] or 0) for r in rows)
            finally:
                conn.close()
        except Exception:  # noqa: BLE001 - 生成侧统计失败不影响 token 段
            generation["error"] = "生成任务统计不可用"

        return ok({"llm": llm, "generation": generation, "days": days})

    @router.get("/logs/tail")
    def tail_log(
        lines: int = Query(default=200, ge=1, le=MAX_LOG_LINES),
        file: str = Query(default="aiuebridge.log", max_length=64),
    ):
        if not LOG_NAME_RE.match(file):
            raise AppError(400, "INVALID_LOG_FILE", "仅允许读取 aiuebridge.log 及其轮转文件")
        log_dir = Path(config.log_dir)
        target = (log_dir / file).resolve()
        if target.parent != log_dir.resolve():
            raise AppError(400, "INVALID_LOG_FILE", "日志路径越界")
        if not target.is_file():
            return ok({"file": file, "lines": [], "returned": 0})
        content = _tail_lines(target, lines)
        return ok({"file": file, "lines": content, "returned": len(content)})

    return router
