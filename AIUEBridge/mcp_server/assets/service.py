"""资产服务：登记、版本、审核与软删除。"""

from __future__ import annotations

import errno
import json
import os
import re
import shutil
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from assets.validator import AssetValidationError, validate_asset_bytes
from observability.errors import AppError
from security.paths import ensure_within, safe_filename, write_bytes_atomic
from storage.db import Database

REVIEW_STATUSES = ("PENDING_REVIEW", "APPROVED", "REJECTED", "SUPERSEDED")
# 资产标签：小写字母数字开头，允许 _ 与 -，单个最长 32，单资产最多 20 个。
TAG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
MAX_TAGS_PER_ASSET = 20
# 贴图类目路径：ceramic、ground-terrain、ceramic/glazed-tiles。不含标签不允许的斜杠以外的符号。
CATEGORY_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*(?:/[a-z0-9]+(?:-[a-z0-9]+)*)*$")
# 未显式指定 asset_type 时按已识别的文件格式归类。
_TYPE_BY_FORMAT = {
    "GLB": "MODEL",
    "MP4": "VIDEO",
    "WEBM": "VIDEO",
    "MOV": "VIDEO",
    "MKV": "VIDEO",
    "MP3": "AUDIO",
    "WAV": "AUDIO",
    "FLAC": "AUDIO",
    "OGG": "AUDIO",
    "M4A": "AUDIO",
    "AAC": "AUDIO",
}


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


def _lifecycle_stage(review_status: str, ue_object_path: str | None) -> str:
    """派生流水线阶段（不落库）。

    `docs/architecture/02_ASSET_MODEL.md` 定义的顺序为
    `GENERATED_TEMP → VALIDATED → REGISTERED → IMPORTED_TO_UE → APPROVED`；
    当前流程先审核后导入 UE，因此：
    - 已导入 UE 且已批准 → APPROVED（终点）
    - 已导入 UE 未批准 → IMPORTED_TO_UE
    - 已批准未导入 → APPROVED
    - 审核拒绝 → VALIDATED（停在验证阶段）
    - 其余 → REGISTERED
    """

    if ue_object_path:
        return "APPROVED" if review_status == "APPROVED" else "IMPORTED_TO_UE"
    if review_status == "APPROVED":
        return "APPROVED"
    if review_status == "REJECTED":
        return "VALIDATED"
    return "REGISTERED"


class AssetService:
    def __init__(self, db: Database, data_root: str | Path, *, max_bytes: int = 50 * 1024 * 1024) -> None:
        self.db = db
        self.data_root = Path(data_root)
        self.max_bytes = int(max_bytes)
        self.assets_root = self.data_root / "assets"
        self.library_root = self.assets_root / "library"
        self.staging_root = self.assets_root / "staging"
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

    # ------------------------------------------------------------------ 序列化
    def _version_dict(self, row: Any) -> dict[str, Any]:
        return {
            "version_id": row["id"],
            "asset_id": row["asset_id"],
            "version": row["version"],
            "task_id": row["task_id"],
            "source_path": row["source_path"],
            "stored_path": row["stored_path"],
            "sha256": row["sha256"],
            "size_bytes": row["size_bytes"],
            "format": row["format"],
            "width": row["width"],
            "height": row["height"],
            "metadata": _load_json(row["metadata_json"], {}),
            "created_at": row["created_at"],
        }

    def _detail(self, conn: Any, asset_id: str) -> dict[str, Any]:
        row = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
        if row is None or int(row["deleted"]):
            raise AppError(404, "ASSET_NOT_FOUND", f"资产不存在: {asset_id}")
        versions = conn.execute(
            "SELECT * FROM asset_versions WHERE asset_id = ? ORDER BY version ASC",
            (asset_id,),
        ).fetchall()
        tags = [
            row["tag"]
            for row in conn.execute(
                "SELECT tag FROM asset_tags WHERE asset_id = ? ORDER BY tag ASC",
                (asset_id,),
            ).fetchall()
        ]
        return {
            "asset_id": row["id"],
            "id": row["id"],
            "logical_name": row["logical_name"],
            "asset_type": row["asset_type"],
            "current_version_id": row["current_version_id"],
            "ue_object_path": row["ue_object_path"],
            "review_status": row["review_status"],
            "lifecycle_stage": _lifecycle_stage(row["review_status"], row["ue_object_path"]),
            "tags": tags,
            "task_id": row["task_id"],
            "source": row["source"],
            "metadata": _load_json(row["metadata_json"], {}),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "versions": [self._version_dict(item) for item in versions],
        }

    # ------------------------------------------------------------------ 预览
    _PREVIEW_MEDIA_TYPES = {
        "PNG": "image/png",
        "JPG": "image/jpeg",
        "JPEG": "image/jpeg",
        "WEBP": "image/webp",
        "GIF": "image/gif",
        "BMP": "image/bmp",
        "GLB": "model/gltf-binary",
        "MP4": "video/mp4",
        "WEBM": "video/webm",
        "MOV": "video/quicktime",
        "MKV": "video/x-matroska",
        "MP3": "audio/mpeg",
        "WAV": "audio/wav",
        "FLAC": "audio/flac",
        "OGG": "audio/ogg",
        "M4A": "audio/mp4",
        "AAC": "audio/aac",
    }

    def preview_file(self, asset_id: str) -> tuple[Path, str]:
        """返回当前版本的磁盘路径与媒体类型。图片给缩略图，GLB/视频/音频给原始预览。"""
        with self._read() as conn:
            detail = self._detail(conn, asset_id)
        current = next(
            (item for item in detail["versions"] if item["version_id"] == detail["current_version_id"]),
            None,
        )
        if current is None:
            raise AppError(404, "ASSET_VERSION_NOT_FOUND", "资产缺少当前版本")
        media_type = self._PREVIEW_MEDIA_TYPES.get(str(current["format"] or "").upper())
        if media_type is None:
            raise AppError(415, "PREVIEW_NOT_SUPPORTED", f"格式不支持预览: {current['format']}")
        path = self._library_file(detail["asset_id"], int(current["version"]), str(current["stored_path"]))
        return path, media_type

    def current_import_file(self, asset_id: str) -> tuple[Path, dict[str, Any]]:
        """返回当前版本在资产库中的规范文件路径，供 UE 导入使用。

        历史记录里的 stored_path 可能带旧目录前缀（例如少一层 AIUEBridge），
        直接传给 UE 会报 "Source file not found"。这里复用预览的容错解析逻辑：
        先按 asset_id/version/文件名定位当前库，再回退到记录中的绝对路径。
        """
        with self._read() as conn:
            detail = self._detail(conn, asset_id)
        current = next(
            (item for item in detail["versions"] if item["version_id"] == detail["current_version_id"]),
            None,
        )
        if current is None or not current.get("stored_path"):
            raise AppError(
                409,
                "ASSET_VERSION_MISSING",
                "资产缺少可导入的版本文件",
                details={"asset_id": asset_id},
            )
        path = self._library_file(
            detail["asset_id"], int(current["version"]), str(current["stored_path"])
        )
        return path, current

    def _library_file(self, asset_id: str, version: int, stored_path: str) -> Path:
        """定位当前库中的文件。记录里的绝对路径可能来自另一层目录前缀。"""
        name = Path(stored_path).name
        if not name or name in {".", ".."}:
            raise AppError(404, "ASSET_FILE_MISSING", "资产文件缺失")
        canonical = ensure_within(
            self.library_root,
            self.library_root / asset_id / f"v{version}" / name,
        )
        if canonical.is_file():
            return canonical
        recorded = Path(stored_path)
        if recorded.is_file():
            return ensure_within(self.library_root, recorded.resolve())
        raise AppError(404, "ASSET_FILE_MISSING", "资产文件缺失")

    # ------------------------------------------------------------------ 导入
    def import_bytes(
        self,
        *,
        filename: str,
        data: bytes,
        asset_type: str | None = None,
        logical_name: str | None = None,
        task_id: str | None = None,
        source: str = "UPLOAD",
        metadata: dict[str, Any] | None = None,
        max_bytes: int | None = None,
    ) -> dict[str, Any]:
        info = validate_asset_bytes(
            filename,
            data,
            max_bytes=self.max_bytes if max_bytes is None else int(max_bytes),
        )
        asset_type = (asset_type or "").strip().upper()[:50]
        if not asset_type:
            asset_type = _TYPE_BY_FORMAT.get(info["format"], "TEXTURE")
        logical = (logical_name or Path(filename).stem).strip()[:200] or "asset"
        safe_name = safe_filename(filename, fallback="asset")

        with self._lock:
            with self._tx() as conn:
                asset_metadata = dict(metadata or {})
                existing = conn.execute(
                    "SELECT * FROM assets WHERE logical_name = ? AND asset_type = ? AND deleted = 0",
                    (logical, asset_type),
                ).fetchone()
                if existing is not None:
                    duplicate = conn.execute(
                        "SELECT * FROM asset_versions WHERE asset_id = ? AND sha256 = ?",
                        (existing["id"], info["sha256"]),
                    ).fetchone()
                    if duplicate is not None:
                        detail = self._detail(conn, existing["id"])
                        detail.update(
                            {
                                "duplicate": True,
                                "version": duplicate["version"],
                                "version_id": duplicate["id"],
                                "sha256": duplicate["sha256"],
                                "format": duplicate["format"],
                                "width": duplicate["width"],
                                "height": duplicate["height"],
                                "size_bytes": duplicate["size_bytes"],
                            }
                        )
                        return detail
                    asset_id = existing["id"]
                    asset_metadata = {
                        **_load_json(existing["metadata_json"], {}),
                        **(metadata or {}),
                    }
                    max_version = conn.execute(
                        "SELECT COALESCE(MAX(version), 0) AS n FROM asset_versions WHERE asset_id = ?",
                        (asset_id,),
                    ).fetchone()["n"]
                    version = int(max_version) + 1
                else:
                    # 表级 UNIQUE(logical_name, asset_type) 不区分软删状态：只按
                    # deleted = 0 查重会漏掉已软删的同名资产，INSERT 时直接抛
                    # "UNIQUE constraint failed: assets.logical_name, assets.asset_type"。
                    # ComfyUI 输出计数器重启后会复用文件名（如 *_00001_），因此这类
                    # 冲突会反复出现。同名产物重新出现时复用并复活该软删记录，
                    # 保留其版本历史，避免该逻辑名永久无法登记。
                    dormant = conn.execute(
                        "SELECT * FROM assets WHERE logical_name = ? AND asset_type = ? "
                        "AND deleted = 1 ORDER BY created_at DESC LIMIT 1",
                        (logical, asset_type),
                    ).fetchone()
                    if dormant is not None:
                        asset_id = dormant["id"]
                        asset_metadata = {
                            **_load_json(dormant["metadata_json"], {}),
                            **(metadata or {}),
                        }
                        conn.execute(
                            "UPDATE assets SET deleted = 0, updated_at = ? WHERE id = ?",
                            (utc_now(), asset_id),
                        )
                        max_version = conn.execute(
                            "SELECT COALESCE(MAX(version), 0) AS n FROM asset_versions WHERE asset_id = ?",
                            (asset_id,),
                        ).fetchone()["n"]
                        version = int(max_version) + 1
                    else:
                        asset_id = f"A-{uuid.uuid4().hex[:10].upper()}"
                        version = 1
                        now = utc_now()
                        conn.execute(
                            """
                            INSERT INTO assets
                                (id, logical_name, asset_type, current_version_id, ue_object_path,
                                 review_status, task_id, source, metadata_json, deleted, created_at, updated_at)
                            VALUES (?, ?, ?, NULL, NULL, 'PENDING_REVIEW', ?, ?, ?, 0, ?, ?)
                            """,
                            (
                                asset_id,
                                logical,
                                asset_type,
                                task_id,
                                source,
                                _dump_json(asset_metadata),
                                now,
                                now,
                            ),
                        )

                version_id = f"V-{uuid.uuid4().hex[:10].upper()}"
                stored_path = self._persist(asset_id, version, safe_name, data, task_id)
                now = utc_now()
                conn.execute(
                    """
                    INSERT INTO asset_versions
                        (id, asset_id, version, task_id, source_path, stored_path, sha256,
                         size_bytes, format, width, height, metadata_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        version_id,
                        asset_id,
                        version,
                        task_id,
                        filename,
                        str(stored_path),
                        info["sha256"],
                        info["size_bytes"],
                        info["format"],
                        info["width"],
                        info["height"],
                        _dump_json(metadata or {}),
                        now,
                    ),
                )
                conn.execute(
                    """
                    UPDATE assets
                    SET current_version_id = ?, review_status = 'PENDING_REVIEW',
                        task_id = COALESCE(task_id, ?),
                        metadata_json = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (version_id, task_id, _dump_json(asset_metadata), now, asset_id),
                )
                self._append_task_event(
                    conn,
                    task_id,
                    "ASSET_REGISTERED",
                    f"资产 {logical} v{version} 已登记",
                    details={"asset_id": asset_id, "version": version, "sha256": info["sha256"]},
                )
                detail = self._detail(conn, asset_id)
                detail.update(
                    {
                        "version": version,
                        "version_id": version_id,
                        "sha256": info["sha256"],
                        "format": info["format"],
                        "width": info["width"],
                        "height": info["height"],
                        "size_bytes": info["size_bytes"],
                    }
                )
                return detail

    def _persist(self, asset_id: str, version: int, safe_name: str, data: bytes, task_id: str | None) -> Path:
        staging_dir = self.staging_root / safe_filename(task_id or "manual", fallback="manual") / uuid.uuid4().hex[:8]
        staging_path = ensure_within(self.staging_root, staging_dir / safe_name)
        try:
            write_bytes_atomic(staging_path, data)
        except OSError as exc:
            if exc.errno == errno.ENOSPC:
                raise AppError(
                    507,
                    "INSUFFICIENT_STORAGE",
                    "磁盘空间不足，资产写入失败，请清理空间后重试",
                    details={"staging_path": str(staging_path)},
                ) from exc
            raise
        target = ensure_within(self.library_root, self.library_root / asset_id / f"v{version}" / safe_name)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.replace(staging_path, target)
        except OSError:
            shutil.move(str(staging_path), str(target))
        try:
            staging_path.parent.rmdir()
        except OSError:
            pass
        return target

    def _append_task_event(
        self,
        conn: Any,
        task_id: str | None,
        event_type: str,
        message: str,
        *,
        level: str = "INFO",
        details: dict[str, Any] | None = None,
    ) -> None:
        if not task_id:
            return
        exists = conn.execute("SELECT 1 FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not exists:
            return
        conn.execute(
            """
            INSERT INTO task_events (task_id, step_id, event_type, level, message, details_json, request_id, created_at)
            VALUES (?, NULL, ?, ?, ?, ?, NULL, ?)
            """,
            (task_id, event_type, level, message, _dump_json(details) if details else None, utc_now()),
        )

    # ------------------------------------------------------------------ 查询
    def list_assets(
        self,
        *,
        review_status: str | None = None,
        task_id: str | None = None,
        asset_type: str | None = None,
        tag: str | None = None,
        query: str | None = None,
        category: str | None = None,
        project_codes: list[str] | None = None,
        include_unscoped: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        limit = max(1, min(int(limit), 200))
        offset = max(0, int(offset))
        clauses = ["deleted = 0"]
        params: list[Any] = []
        if review_status:
            status = review_status.strip().upper()
            if status not in REVIEW_STATUSES:
                raise AppError(400, "INVALID_FILTER", f"未知审核状态: {review_status}")
            clauses.append("review_status = ?")
            params.append(status)
        if task_id:
            clauses.append("task_id = ?")
            params.append(task_id)
        if asset_type:
            clauses.append("asset_type = ?")
            params.append(asset_type.strip().upper())
        if tag:
            normalized = tag.strip().lower()
            if not TAG_RE.match(normalized):
                raise AppError(400, "INVALID_FILTER", f"非法标签: {tag}")
            clauses.append("id IN (SELECT asset_id FROM asset_tags WHERE tag = ?)")
            params.append(normalized)
        if category:
            path = category.strip().strip("/")
            if not path or len(path) > 160 or not CATEGORY_RE.fullmatch(path):
                raise AppError(400, "INVALID_FILTER", f"非法类目: {category}")
            clauses.append(
                "id IN (SELECT asset_id FROM asset_texture_categories "
                "WHERE category = ? OR category LIKE ?)"
            )
            params.append(path)
            params.append(path + "/%")
        if query:
            keyword = query.strip()
            if keyword:
                clauses.append("logical_name LIKE ?")
                params.append(f"%{keyword}%")
        if project_codes is not None:
            codes = [code for code in project_codes if code]
            unscoped = (
                "(task_id IS NULL OR task_id = '' OR task_id IN ("
                "SELECT id FROM tasks WHERE enterprise_project_code IS NULL "
                "OR enterprise_project_code = ''))"
            )
            if codes:
                marks = ", ".join("?" for _ in codes)
                clauses.append(
                    "(task_id IN (SELECT id FROM tasks WHERE enterprise_project_code IN ("
                    + marks
                    + ")) OR (? = 1 AND "
                    + unscoped
                    + "))"
                )
                params.extend(codes)
                params.append(1 if include_unscoped else 0)
            elif include_unscoped:
                clauses.append(unscoped)
            else:
                clauses.append("1 = 0")
        where = " AND ".join(clauses)
        with self._read() as conn:
            total = conn.execute(f"SELECT COUNT(*) AS n FROM assets WHERE {where}", params).fetchone()["n"]
            rows = conn.execute(
                f"SELECT id FROM assets WHERE {where} ORDER BY updated_at DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
            items = [self._detail(conn, row["id"]) for row in rows]
        return {"items": items, "total": int(total), "limit": limit, "offset": offset}

    def get(self, asset_id: str) -> dict[str, Any]:
        with self._read() as conn:
            return self._detail(conn, asset_id)

    def versions(self, asset_id: str) -> dict[str, Any]:
        detail = self.get(asset_id)
        return {"asset_id": asset_id, "items": detail["versions"], "total": len(detail["versions"])}

    def compare_versions(
        self, asset_id: str, from_version: int, to_version: int
    ) -> dict[str, Any]:
        """比较两个版本的元数据差异（不读取文件内容，仅比对登记信息）。"""
        detail = self.get(asset_id)
        by_number = {item["version"]: item for item in detail["versions"]}
        for number in (from_version, to_version):
            if number not in by_number:
                raise AppError(
                    404,
                    "VERSION_NOT_FOUND",
                    f"资产 {asset_id} 不存在版本 v{number}",
                    details={"available": sorted(by_number)},
                )
        left = by_number[from_version]
        right = by_number[to_version]
        left_meta = set(left["metadata"])
        right_meta = set(right["metadata"])
        return {
            "asset_id": asset_id,
            "from": left,
            "to": right,
            "same_content": left["sha256"] == right["sha256"],
            "changes": {
                "sha256": left["sha256"] != right["sha256"],
                "size_bytes_delta": right["size_bytes"] - left["size_bytes"],
                "width_delta": (right["width"] or 0) - (left["width"] or 0),
                "height_delta": (right["height"] or 0) - (left["height"] or 0),
                "format": (
                    None if left["format"] == right["format"] else [left["format"], right["format"]]
                ),
                "metadata_keys_added": sorted(right_meta - left_meta),
                "metadata_keys_removed": sorted(left_meta - right_meta),
            },
        }

    def set_tags(self, asset_id: str, tags: list[str]) -> dict[str, Any]:
        """覆盖设置资产标签（全量替换）。"""
        normalized: list[str] = []
        for raw in tags or []:
            value = str(raw).strip().lower()
            if not value:
                continue
            if not TAG_RE.match(value):
                raise AppError(
                    400,
                    "VALIDATION_ERROR",
                    f"非法标签: {raw}（小写字母数字开头，可含 _ 与 -，最长 32）",
                )
            if value not in normalized:
                normalized.append(value)
        if len(normalized) > MAX_TAGS_PER_ASSET:
            raise AppError(
                400, "VALIDATION_ERROR", f"单资产最多 {MAX_TAGS_PER_ASSET} 个标签"
            )
        with self._lock:
            with self._tx() as conn:
                detail = self._detail(conn, asset_id)
                now = utc_now()
                conn.execute("DELETE FROM asset_tags WHERE asset_id = ?", (asset_id,))
                for tag in normalized:
                    conn.execute(
                        "INSERT INTO asset_tags (asset_id, tag, created_at) VALUES (?, ?, ?)",
                        (asset_id, tag, now),
                    )
                conn.execute("UPDATE assets SET updated_at = ? WHERE id = ?", (now, asset_id))
                self._append_task_event(
                    conn,
                    detail["task_id"],
                    "ASSET_TAGS_UPDATED",
                    f"资产 {detail['logical_name']} 标签更新: {', '.join(normalized) or '(空)'}",
                    details={"asset_id": asset_id, "tags": normalized},
                )
                return self._detail(conn, asset_id)

    def summary_for_task(self, task_id: str, *, limit: int = 200) -> list[dict[str, Any]]:
        """任务报告引用：只返回可追溯摘要，避免报告膨胀。"""
        data = self.list_assets(task_id=task_id, limit=limit)
        items: list[dict[str, Any]] = []
        for item in data["items"]:
            current = next(
                (
                    version
                    for version in item["versions"]
                    if version["version_id"] == item["current_version_id"]
                ),
                None,
            )
            items.append(
                {
                    "asset_id": item["asset_id"],
                    "logical_name": item["logical_name"],
                    "asset_type": item["asset_type"],
                    "review_status": item["review_status"],
                    "lifecycle_stage": item["lifecycle_stage"],
                    "ue_object_path": item["ue_object_path"],
                    "current_version": current["version"] if current else None,
                    "current_sha256": current["sha256"] if current else None,
                    "versions_total": len(item["versions"]),
                }
            )
        return items

    # ------------------------------------------------------------------ 版本/审核
    def add_version(
        self,
        asset_id: str,
        *,
        filename: str,
        data: bytes,
        task_id: str | None = None,
        source: str = "UPLOAD",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        info = validate_asset_bytes(filename, data, max_bytes=self.max_bytes)
        safe_name = safe_filename(filename, fallback="asset")
        with self._lock:
            with self._tx() as conn:
                detail = self._detail(conn, asset_id)
                duplicate = next(
                    (item for item in detail["versions"] if item["sha256"] == info["sha256"]),
                    None,
                )
                if duplicate is not None:
                    detail["duplicate"] = True
                    detail["version"] = duplicate["version"]
                    detail["version_id"] = duplicate["version_id"]
                    return detail
                version = max((item["version"] for item in detail["versions"]), default=0) + 1
                version_id = f"V-{uuid.uuid4().hex[:10].upper()}"
                stored_path = self._persist(asset_id, version, safe_name, data, task_id)
                now = utc_now()
                conn.execute(
                    """
                    INSERT INTO asset_versions
                        (id, asset_id, version, task_id, source_path, stored_path, sha256,
                         size_bytes, format, width, height, metadata_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        version_id,
                        asset_id,
                        version,
                        task_id,
                        filename,
                        str(stored_path),
                        info["sha256"],
                        info["size_bytes"],
                        info["format"],
                        info["width"],
                        info["height"],
                        _dump_json(metadata or {}),
                        now,
                    ),
                )
                conn.execute(
                    """
                    UPDATE assets
                    SET current_version_id = ?, review_status = 'PENDING_REVIEW', updated_at = ?
                    WHERE id = ?
                    """,
                    (version_id, now, asset_id),
                )
                self._append_task_event(
                    conn,
                    task_id or detail["task_id"],
                    "ASSET_VERSION_ADDED",
                    f"资产 {detail['logical_name']} 新增 v{version}",
                    details={"asset_id": asset_id, "version": version},
                )
                updated = self._detail(conn, asset_id)
                updated.update(
                    {
                        "version": version,
                        "version_id": version_id,
                        "sha256": info["sha256"],
                        "format": info["format"],
                        "width": info["width"],
                        "height": info["height"],
                        "size_bytes": info["size_bytes"],
                    }
                )
                return updated

    def review(
        self,
        asset_id: str,
        *,
        decision: str,
        reason: str | None = None,
        reviewer: str | None = None,
    ) -> dict[str, Any]:
        normalized = (decision or "").strip().upper()
        if normalized in {"APPROVE", "ACCEPT"}:
            normalized = "APPROVED"
        if normalized in {"REJECT", "DENY"}:
            normalized = "REJECTED"
        if normalized in {"SUPERSEDE", "SUPERSEDED"}:
            normalized = "SUPERSEDED"
        if normalized not in {"APPROVED", "REJECTED", "SUPERSEDED"}:
            raise AppError(400, "VALIDATION_ERROR", f"未知审核决定: {decision}")
        with self._lock:
            with self._tx() as conn:
                detail = self._detail(conn, asset_id)
                if normalized == "SUPERSEDED":
                    if detail["review_status"] not in {"PENDING_REVIEW", "APPROVED"}:
                        raise AppError(
                            409,
                            "INVALID_REVIEW_STATE",
                            f"当前状态不能标记为已替代: {detail['review_status']}",
                        )
                elif detail["review_status"] != "PENDING_REVIEW":
                    raise AppError(409, "ALREADY_REVIEWED", f"资产已审核: {detail['review_status']}")
                now = utc_now()
                metadata = dict(detail["metadata"])
                metadata["review"] = {
                    "decision": normalized,
                    "reason": reason,
                    "reviewer": reviewer,
                    "reviewed_at": now,
                }
                conn.execute(
                    "UPDATE assets SET review_status = ?, metadata_json = ?, updated_at = ? WHERE id = ?",
                    (normalized, _dump_json(metadata), now, asset_id),
                )
                event_name = {
                    "APPROVED": "ASSET_APPROVED",
                    "REJECTED": "ASSET_REJECTED",
                    "SUPERSEDED": "ASSET_SUPERSEDED",
                }[normalized]
                self._append_task_event(
                    conn,
                    detail["task_id"],
                    event_name,
                    f"资产 {detail['logical_name']} 审核结果: {normalized}",
                    details={"asset_id": asset_id, "reason": reason},
                )
                return self._detail(conn, asset_id)

    def set_ue_object_path(
        self, asset_id: str, ue_object_path: str, *, task_id: str | None = None
    ) -> dict[str, Any]:
        with self._lock:
            with self._tx() as conn:
                detail = self._detail(conn, asset_id)
                now = utc_now()
                conn.execute(
                    "UPDATE assets SET ue_object_path = ?, updated_at = ? WHERE id = ?",
                    (ue_object_path, now, asset_id),
                )
                self._append_task_event(
                    conn,
                    task_id or detail["task_id"],
                    "ASSET_IMPORTED_TO_UE",
                    f"资产 {detail['logical_name']} 已导入 UE: {ue_object_path}",
                    details={"asset_id": asset_id, "ue_object_path": ue_object_path},
                )
                return self._detail(conn, asset_id)

    def delete(self, asset_id: str, *, reason: str | None = None) -> dict[str, Any]:
        with self._lock:
            with self._tx() as conn:
                detail = self._detail(conn, asset_id)
                if detail["ue_object_path"]:
                    raise AppError(409, "ASSET_IN_USE", "资产已导入 UE，禁止删除")
                now = utc_now()
                conn.execute(
                    "UPDATE assets SET deleted = 1, updated_at = ? WHERE id = ?",
                    (now, asset_id),
                )
                self._append_task_event(
                    conn,
                    detail["task_id"],
                    "ASSET_DELETED",
                    f"资产 {detail['logical_name']} 已标记删除",
                    details={"asset_id": asset_id, "reason": reason},
                )
        return {"asset_id": asset_id, "deleted": True}


__all__ = ["AssetService", "AssetValidationError"]
