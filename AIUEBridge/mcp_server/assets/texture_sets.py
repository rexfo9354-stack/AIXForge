"""Texture Set：一套 PBR 通道，独立于普通资产。"""

from __future__ import annotations

import json
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from assets.hashing import sha256_file
from assets.service import AssetService
from assets.validator import AssetValidationError, validate_asset_bytes
from observability.errors import AppError
from security.paths import ensure_within
from storage.db import Database

CHANNELS = (
    "BaseColor",
    "Normal",
    "Roughness",
    "Metallic",
    "AO",
    "Height",
    "Opacity",
    "Emissive",
)
REQUIRED_CHANNELS = ("BaseColor", "Normal", "Roughness")
WARNING_CHANNELS = ("Metallic",)
MODELS = ("sphere", "plane", "cube", "cylinder")
CHANNEL_VIEWS = ("combined", *CHANNELS)
LIGHTS = ("studio", "outdoor", "dim")
BACKGROUNDS = ("dark", "mid", "light", "grid")
QUALITIES = ("full", "low")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_json(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def _dump_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _png_color_type(data: bytes) -> int | None:
    if len(data) < 26 or data[12:16] != b"IHDR":
        return None
    return int(data[25])


def _jpeg_components(data: bytes) -> int | None:
    index = 2
    total = len(data)
    sof = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
    while index + 8 <= total:
        if data[index] != 0xFF:
            index += 1
            continue
        while index < total and data[index] == 0xFF:
            index += 1
        if index >= total:
            break
        marker = data[index]
        index += 1
        if marker in {0xD8, 0xD9} or 0xD0 <= marker <= 0xD7:
            continue
        if index + 2 > total:
            break
        length = int.from_bytes(data[index : index + 2], "big")
        if marker in sof and index + 8 <= total:
            return int(data[index + 7])
        index += length
    return None


def default_preview(uv_x: float = 1, uv_y: float = 1) -> dict[str, Any]:
    return {
        "model": "sphere",
        "channel_view": "combined",
        "uv_tiling_x": uv_x,
        "uv_tiling_y": uv_y,
        "normal_strength": 1,
        "roughness": 1,
        "metallic": 1,
        "height_scale": 0.05,
        "rotation_x": 0,
        "rotation_y": 0,
        "light": "studio",
        "background": "dark",
        "quality": "full",
        "paused": False,
    }


def normalize_preview(raw: dict[str, Any], *, fallback_uv: tuple[float, float]) -> dict[str, Any]:
    """校验并补齐预览配置。非法值直接拒绝，不静默改掉用户输入。"""
    config = default_preview(*fallback_uv)
    if not isinstance(raw, dict):
        raise AppError(400, "VALIDATION_ERROR", "预览配置必须是对象")
    config.update({key: raw[key] for key in config if key in raw})

    def _number(name: str, low: float, high: float) -> float:
        value = config[name]
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise AppError(400, "VALIDATION_ERROR", f"{name} 必须是数字") from exc
        if not low <= number <= high:
            raise AppError(400, "VALIDATION_ERROR", f"{name} 必须在 {low} 到 {high} 之间")
        return number

    model = str(config["model"])
    if model not in MODELS:
        raise AppError(400, "VALIDATION_ERROR", f"未知预览模型: {model}")
    view = str(config["channel_view"])
    if view not in CHANNEL_VIEWS:
        raise AppError(400, "VALIDATION_ERROR", f"未知通道视图: {view}")
    light = str(config["light"])
    if light not in LIGHTS:
        raise AppError(400, "VALIDATION_ERROR", f"未知灯光预设: {light}")
    background = str(config["background"])
    if background not in BACKGROUNDS:
        raise AppError(400, "VALIDATION_ERROR", f"未知背景: {background}")
    quality = str(config["quality"])
    if quality not in QUALITIES:
        raise AppError(400, "VALIDATION_ERROR", f"未知预览质量: {quality}")
    return {
        "model": model,
        "channel_view": view,
        "uv_tiling_x": _number("uv_tiling_x", 0.01, 64),
        "uv_tiling_y": _number("uv_tiling_y", 0.01, 64),
        "normal_strength": _number("normal_strength", 0, 4),
        "roughness": _number("roughness", 0, 1),
        "metallic": _number("metallic", 0, 1),
        "height_scale": _number("height_scale", 0, 1),
        "rotation_x": _number("rotation_x", -360, 360),
        "rotation_y": _number("rotation_y", -360, 360),
        "light": light,
        "background": background,
        "quality": quality,
        "paused": bool(config["paused"]),
    }


class TextureSetService:
    def __init__(self, db: Database, assets: AssetService) -> None:
        self.db = db
        self.assets = assets
        self._lock = threading.RLock()

    @contextmanager
    def _tx(self) -> Iterator[Any]:
        conn = self.db.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @contextmanager
    def _read(self) -> Iterator[Any]:
        conn = self.db.connect()
        try:
            yield conn
        finally:
            conn.close()

    def _clean_name(self, name: str) -> str:
        text = str(name or "").strip()
        if not text or len(text) > 120:
            raise AppError(400, "VALIDATION_ERROR", "名称不能为空，且最长 120")
        return text

    def _clean_code(self, value: str | None) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        if not text:
            return None
        if len(text) > 64 or any(ch.isspace() for ch in text):
            raise AppError(400, "VALIDATION_ERROR", "project_code 最长 64，且不能包含空白")
        return text

    def _clean_uv(self, value: float, name: str) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise AppError(400, "VALIDATION_ERROR", f"{name} 必须是数字") from exc
        if not 0.01 <= number <= 64:
            raise AppError(400, "VALIDATION_ERROR", f"{name} 必须在 0.01 到 64 之间")
        return number

    def _row(self, conn: Any, texture_set_id: str) -> Any:
        row = conn.execute("SELECT * FROM texture_sets WHERE id = ?", (texture_set_id,)).fetchone()
        if row is None:
            raise AppError(404, "TEXTURE_SET_NOT_FOUND", f"Texture Set 不存在: {texture_set_id}")
        return row

    def _channels(self, conn: Any, texture_set_id: str) -> dict[str, Any]:
        rows = conn.execute(
            """
            SELECT c.channel, c.asset_id, c.asset_version_id, c.created_at,
                   a.logical_name, a.asset_type, a.review_status, a.ue_object_path,
                   v.version, v.sha256, v.format, v.width, v.height, v.stored_path
            FROM texture_set_channels c
            JOIN assets a ON a.id = c.asset_id
            JOIN asset_versions v ON v.id = c.asset_version_id
            WHERE c.texture_set_id = ?
            ORDER BY c.channel
            """,
            (texture_set_id,),
        ).fetchall()
        result: dict[str, Any] = {}
        for row in rows:
            result[row["channel"]] = {
                "channel": row["channel"],
                "asset_id": row["asset_id"],
                "asset_version_id": row["asset_version_id"],
                "logical_name": row["logical_name"],
                "asset_type": row["asset_type"],
                "review_status": row["review_status"],
                "ue_object_path": row["ue_object_path"],
                "version": row["version"],
                "sha256": row["sha256"],
                "format": row["format"],
                "width": row["width"],
                "height": row["height"],
                "stored_path": row["stored_path"],
                "preview_url": f"/api/v1/assets/{row['asset_id']}/preview",
                "created_at": row["created_at"],
            }
        return result

    def _preview(self, conn: Any, row: Any) -> dict[str, Any]:
        saved = conn.execute(
            "SELECT config_json, updated_at FROM texture_set_previews WHERE texture_set_id = ?",
            (row["id"],),
        ).fetchone()
        config = default_preview(float(row["uv_tiling_x"]), float(row["uv_tiling_y"]))
        updated_at = None
        if saved is not None:
            loaded = _load_json(saved["config_json"], {})
            if isinstance(loaded, dict):
                config.update({key: loaded[key] for key in config if key in loaded})
            updated_at = saved["updated_at"]
        return {"config": config, "updated_at": updated_at}

    def _detail(self, conn: Any, texture_set_id: str) -> dict[str, Any]:
        row = self._row(conn, texture_set_id)
        preview = self._preview(conn, row)
        return {
            "texture_set_id": row["id"],
            "id": row["id"],
            "name": row["name"],
            "project_code": row["project_code"],
            "resolution_w": row["resolution_w"],
            "resolution_h": row["resolution_h"],
            "texture_format": row["texture_format"],
            "uv_tiling_x": row["uv_tiling_x"],
            "uv_tiling_y": row["uv_tiling_y"],
            "workflow_id": row["workflow_id"],
            "workflow_version": row["workflow_version"],
            "task_id": row["task_id"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "channels": self._channels(conn, texture_set_id),
            "preview": preview["config"],
            "preview_updated_at": preview["updated_at"],
        }

    def create(
        self,
        *,
        name: str,
        project_code: str | None = None,
        uv_tiling_x: float = 1,
        uv_tiling_y: float = 1,
        workflow_id: str | None = None,
        workflow_version: int | None = None,
        task_id: str | None = None,
        resolution_w: int | None = None,
        resolution_h: int | None = None,
        texture_format: str | None = None,
    ) -> dict[str, Any]:
        resolved_name = self._clean_name(name)
        code = self._clean_code(project_code)
        uv_x = self._clean_uv(uv_tiling_x, "uv_tiling_x")
        uv_y = self._clean_uv(uv_tiling_y, "uv_tiling_y")
        workflow = (workflow_id or "").strip() or None
        if workflow and len(workflow) > 64:
            raise AppError(400, "VALIDATION_ERROR", "workflow_id 最长 64")
        version = workflow_version
        if version is not None and int(version) < 1:
            raise AppError(400, "VALIDATION_ERROR", "workflow_version 必须大于 0")
        if version is not None and not workflow:
            raise AppError(400, "VALIDATION_ERROR", "提供 workflow_version 时必须同时提供 workflow_id")
        task = (task_id or "").strip() or None
        if resolution_w is not None and int(resolution_w) <= 0:
            raise AppError(400, "VALIDATION_ERROR", "resolution_w 必须大于 0")
        if resolution_h is not None and int(resolution_h) <= 0:
            raise AppError(400, "VALIDATION_ERROR", "resolution_h 必须大于 0")
        fmt = (texture_format or "").strip().upper() or None
        texture_set_id = f"TS-{uuid.uuid4().hex[:10].upper()}"
        now = utc_now()
        with self._lock:
            with self._tx() as conn:
                if workflow:
                    found = conn.execute("SELECT 1 FROM workflows WHERE id = ?", (workflow,)).fetchone()
                    if found is None:
                        raise AppError(404, "WORKFLOW_NOT_FOUND", f"工作流未登记: {workflow}")
                if task:
                    found = conn.execute("SELECT 1 FROM tasks WHERE id = ?", (task,)).fetchone()
                    if found is None:
                        raise AppError(404, "TASK_NOT_FOUND", f"任务不存在: {task}")
                conn.execute(
                    """
                    INSERT INTO texture_sets
                        (id, name, project_code, resolution_w, resolution_h, texture_format,
                         uv_tiling_x, uv_tiling_y, workflow_id, workflow_version, task_id,
                         created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        texture_set_id,
                        resolved_name,
                        code,
                        int(resolution_w) if resolution_w else None,
                        int(resolution_h) if resolution_h else None,
                        fmt,
                        uv_x,
                        uv_y,
                        workflow,
                        int(version) if version else None,
                        task,
                        now,
                        now,
                    ),
                )
                return self._detail(conn, texture_set_id)

    def list_sets(
        self,
        *,
        project_code: str | None = None,
        query: str | None = None,
        project_codes: list[str] | None = None,
        include_unscoped: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        limit = max(1, min(int(limit), 200))
        offset = max(0, int(offset))
        clauses: list[str] = []
        params: list[Any] = []
        explicit = self._clean_code(project_code) if project_code else None
        if explicit:
            clauses.append("project_code = ?")
            params.append(explicit)
        if query and query.strip():
            clauses.append("name LIKE ?")
            params.append(f"%{query.strip()}%")
        if project_codes is not None:
            codes = [code for code in project_codes if code]
            unscoped = "(project_code IS NULL OR project_code = '')"
            if codes:
                marks = ", ".join("?" for _ in codes)
                clauses.append(f"(project_code IN ({marks}) OR (? = 1 AND {unscoped}))")
                params.extend(codes)
                params.append(1 if include_unscoped else 0)
            elif include_unscoped:
                clauses.append(unscoped)
            else:
                clauses.append("1 = 0")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._read() as conn:
            total = conn.execute(f"SELECT COUNT(*) AS n FROM texture_sets {where}", params).fetchone()["n"]
            rows = conn.execute(
                f"SELECT id FROM texture_sets {where} ORDER BY updated_at DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
            items = [self._detail(conn, row["id"]) for row in rows]
        return {"items": items, "total": int(total), "limit": limit, "offset": offset}

    def get(self, texture_set_id: str) -> dict[str, Any]:
        with self._read() as conn:
            return self._detail(conn, texture_set_id)

    def update(self, texture_set_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        allowed = {
            "name",
            "project_code",
            "uv_tiling_x",
            "uv_tiling_y",
            "workflow_id",
            "workflow_version",
            "task_id",
            "texture_format",
            "resolution_w",
            "resolution_h",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise AppError(400, "VALIDATION_ERROR", f"不能修改字段: {', '.join(sorted(unknown))}")
        if not fields:
            return self.get(texture_set_id)
        assignments: list[str] = []
        params: list[Any] = []
        with self._lock:
            with self._tx() as conn:
                current = self._detail(conn, texture_set_id)
                if "name" in fields:
                    assignments.append("name = ?")
                    params.append(self._clean_name(fields["name"]))
                if "project_code" in fields:
                    assignments.append("project_code = ?")
                    params.append(self._clean_code(fields.get("project_code")))
                if "uv_tiling_x" in fields:
                    assignments.append("uv_tiling_x = ?")
                    params.append(self._clean_uv(fields["uv_tiling_x"], "uv_tiling_x"))
                if "uv_tiling_y" in fields:
                    assignments.append("uv_tiling_y = ?")
                    params.append(self._clean_uv(fields["uv_tiling_y"], "uv_tiling_y"))
                workflow = current["workflow_id"]
                if "workflow_id" in fields:
                    workflow = (fields.get("workflow_id") or "").strip() or None
                    if workflow:
                        found = conn.execute("SELECT 1 FROM workflows WHERE id = ?", (workflow,)).fetchone()
                        if found is None:
                            raise AppError(404, "WORKFLOW_NOT_FOUND", f"工作流未登记: {workflow}")
                    assignments.append("workflow_id = ?")
                    params.append(workflow)
                if "workflow_version" in fields:
                    version = fields.get("workflow_version")
                    if version is not None and int(version) < 1:
                        raise AppError(400, "VALIDATION_ERROR", "workflow_version 必须大于 0")
                    if version is not None and not workflow:
                        raise AppError(400, "VALIDATION_ERROR", "提供 workflow_version 时必须同时提供 workflow_id")
                    assignments.append("workflow_version = ?")
                    params.append(int(version) if version else None)
                if "task_id" in fields:
                    task = (fields.get("task_id") or "").strip() or None
                    if task:
                        found = conn.execute("SELECT 1 FROM tasks WHERE id = ?", (task,)).fetchone()
                        if found is None:
                            raise AppError(404, "TASK_NOT_FOUND", f"任务不存在: {task}")
                    assignments.append("task_id = ?")
                    params.append(task)
                if "texture_format" in fields:
                    fmt = fields.get("texture_format")
                    assignments.append("texture_format = ?")
                    params.append(str(fmt).strip().upper() if fmt else None)
                for key in ("resolution_w", "resolution_h"):
                    if key in fields:
                        value = fields.get(key)
                        if value is not None and int(value) <= 0:
                            raise AppError(400, "VALIDATION_ERROR", f"{key} 必须大于 0")
                        assignments.append(f"{key} = ?")
                        params.append(int(value) if value else None)
                assignments.append("updated_at = ?")
                params.append(utc_now())
                params.append(texture_set_id)
                conn.execute(
                    f"UPDATE texture_sets SET {', '.join(assignments)} WHERE id = ?",
                    params,
                )
                return self._detail(conn, texture_set_id)

    def bind_channel(
        self,
        texture_set_id: str,
        channel: str,
        *,
        asset_id: str,
        asset_version_id: str | None = None,
    ) -> dict[str, Any]:
        if channel not in CHANNELS:
            raise AppError(400, "VALIDATION_ERROR", f"未知通道: {channel}")
        asset = self.assets.get(asset_id)
        version_id = asset_version_id or asset.get("current_version_id")
        if not version_id:
            raise AppError(409, "ASSET_VERSION_MISSING", "资产没有可绑定的版本")
        version = next((item for item in asset["versions"] if item["version_id"] == version_id), None)
        if version is None:
            raise AppError(404, "VERSION_NOT_FOUND", f"资产版本不存在: {version_id}")
        now = utc_now()
        with self._lock:
            with self._tx() as conn:
                self._row(conn, texture_set_id)
                conn.execute(
                    """
                    INSERT INTO texture_set_channels
                        (texture_set_id, channel, asset_id, asset_version_id, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(texture_set_id, channel) DO UPDATE SET
                        asset_id = excluded.asset_id,
                        asset_version_id = excluded.asset_version_id,
                        created_at = excluded.created_at
                    """,
                    (texture_set_id, channel, asset_id, version_id, now),
                )
                row = self._row(conn, texture_set_id)
                if row["resolution_w"] is None and version.get("width") and version.get("height"):
                    conn.execute(
                        """
                        UPDATE texture_sets
                        SET resolution_w = ?, resolution_h = ?, texture_format = COALESCE(texture_format, ?),
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (version["width"], version["height"], version.get("format"), now, texture_set_id),
                    )
                else:
                    conn.execute(
                        "UPDATE texture_sets SET updated_at = ? WHERE id = ?",
                        (now, texture_set_id),
                    )
                return self._detail(conn, texture_set_id)

    def save_preview(self, texture_set_id: str, raw: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            with self._tx() as conn:
                row = self._row(conn, texture_set_id)
                config = normalize_preview(
                    raw,
                    fallback_uv=(float(row["uv_tiling_x"]), float(row["uv_tiling_y"])),
                )
                now = utc_now()
                conn.execute(
                    """
                    INSERT INTO texture_set_previews (texture_set_id, config_json, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(texture_set_id) DO UPDATE SET
                        config_json = excluded.config_json,
                        updated_at = excluded.updated_at
                    """,
                    (texture_set_id, _dump_json(config), now),
                )
                conn.execute(
                    """
                    UPDATE texture_sets
                    SET uv_tiling_x = ?, uv_tiling_y = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (config["uv_tiling_x"], config["uv_tiling_y"], now, texture_set_id),
                )
                return self._detail(conn, texture_set_id)

    def check(self, texture_set_id: str) -> dict[str, Any]:
        detail = self.get(texture_set_id)
        errors: list[dict[str, str]] = []
        warnings: list[dict[str, str]] = []
        channels: dict[str, Any] = detail["channels"]
        for name in REQUIRED_CHANNELS:
            if name not in channels:
                errors.append({"code": "CHANNEL_MISSING", "channel": name, "message": f"缺少必需通道 {name}"})
        for name in WARNING_CHANNELS:
            if name not in channels:
                warnings.append({"code": "CHANNEL_MISSING", "channel": name, "message": f"建议补齐通道 {name}"})

        sizes: list[tuple[str, int, int]] = []
        reports: dict[str, Any] = {}
        library = self.assets.library_root.resolve()
        for name, binding in channels.items():
            report: dict[str, Any] = {"channel": name, "ok": True}
            stored = binding.get("stored_path")
            path = Path(str(stored or ""))
            try:
                resolved = ensure_within(library, path.resolve())
            except AppError:
                report["ok"] = False
                errors.append({"code": "FILE_OUTSIDE_LIBRARY", "channel": name, "message": "贴图路径不在资产库内"})
                reports[name] = report
                continue
            if not resolved.is_file():
                report["ok"] = False
                errors.append({"code": "FILE_MISSING", "channel": name, "message": "贴图文件不存在"})
                reports[name] = report
                continue
            try:
                digest = sha256_file(resolved)
            except OSError:
                report["ok"] = False
                errors.append({"code": "FILE_UNREADABLE", "channel": name, "message": "贴图文件无法读取"})
                reports[name] = report
                continue
            report["sha256"] = digest
            if digest != binding.get("sha256"):
                report["ok"] = False
                errors.append({"code": "HASH_MISMATCH", "channel": name, "message": "SHA-256 与登记值不一致"})
            try:
                data = resolved.read_bytes()
                info = validate_asset_bytes(resolved.name, data, max_bytes=self.assets.max_bytes)
            except AssetValidationError as exc:
                report["ok"] = False
                errors.append({"code": "NOT_DECODABLE", "channel": name, "message": exc.message})
                reports[name] = report
                continue
            except OSError:
                report["ok"] = False
                errors.append({"code": "FILE_UNREADABLE", "channel": name, "message": "贴图文件无法读取"})
                reports[name] = report
                continue
            report["width"] = info["width"]
            report["height"] = info["height"]
            report["format"] = info["format"]
            if info["width"] != binding.get("width") or info["height"] != binding.get("height"):
                report["ok"] = False
                errors.append(
                    {"code": "DIMENSION_MISMATCH", "channel": name, "message": "解码尺寸与登记尺寸不一致"}
                )
            sizes.append((name, int(info["width"]), int(info["height"])))
            if name == "Normal":
                normal_error = self._normal_error(info["format"], data)
                if normal_error:
                    report["ok"] = False
                    errors.append({"code": "NORMAL_INVALID", "channel": name, "message": normal_error})
                elif info["format"] == "EXR":
                    warnings.append(
                        {
                            "code": "NORMAL_BASIC_ONLY",
                            "channel": name,
                            "message": "EXR 法线只检查了文件、哈希和尺寸",
                        }
                    )
            reports[name] = report

        unique = {(width, height) for _, width, height in sizes}
        if len(unique) > 1:
            errors.append(
                {
                    "code": "RESOLUTION_MISMATCH",
                    "channel": "",
                    "message": "各通道分辨率不一致: "
                    + ", ".join(f"{name} {width}x{height}" for name, width, height in sizes),
                }
            )
        declared_w = detail.get("resolution_w")
        declared_h = detail.get("resolution_h")
        if declared_w and declared_h:
            for name, width, height in sizes:
                if width != int(declared_w) or height != int(declared_h):
                    errors.append(
                        {
                            "code": "RESOLUTION_MISMATCH",
                            "channel": name,
                            "message": f"{name} 为 {width}x{height}，Texture Set 记录为 {declared_w}x{declared_h}",
                        }
                    )
        return {
            "texture_set_id": texture_set_id,
            "ok": not errors,
            "errors": errors,
            "warnings": warnings,
            "channels": reports,
        }

    @staticmethod
    def _normal_error(image_format: str, data: bytes) -> str | None:
        if image_format == "PNG":
            color_type = _png_color_type(data)
            if color_type in {0, 3, 4}:
                return "Normal 不是有效法线贴图（单通道或调色板）"
            if color_type not in {2, 6}:
                return "Normal 颜色类型无法识别"
        elif image_format == "JPEG":
            components = _jpeg_components(data)
            if components == 1:
                return "Normal 不是有效法线贴图（单通道）"
        return None
