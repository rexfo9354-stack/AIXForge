"""Studio 资产浏览：复用资产登记结果，补上来源、项目和预览地址。"""

from __future__ import annotations

import json
from typing import Any

from assets.service import AssetService
from observability.errors import AppError
from storage.db import Database

_PREVIEW_FORMATS = {"PNG", "JPG", "JPEG", "WEBP", "GIF", "BMP"}
_MODEL_FORMATS = {"GLB", "GLTF"}
_VIDEO_FORMATS = {"MP4", "WEBM", "MOV", "MKV"}
_AUDIO_FORMATS = {"MP3", "WAV", "FLAC", "OGG", "M4A", "AAC"}


def _load_json(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    try:
        loaded = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default
    return loaded


class StudioAssets:
    def __init__(self, assets: AssetService, db: Database) -> None:
        self.assets = assets
        self.db = db

    def list_assets(
        self,
        *,
        review_status: str | None = None,
        asset_type: str | None = None,
        tag: str | None = None,
        query: str | None = None,
        category: str | None = None,
        project_code: str | None = None,
        project_codes: list[str] | None = None,
        include_unscoped: bool = False,
        limit: int = 24,
        offset: int = 0,
    ) -> dict[str, Any]:
        codes = project_codes
        unscoped = include_unscoped
        if project_code:
            requested = project_code.strip()
            if codes is not None and requested not in codes:
                return {
                    "items": [],
                    "total": 0,
                    "limit": limit,
                    "offset": offset,
                    "facets": self._facets(project_codes=codes, include_unscoped=unscoped),
                    "category_counts": {},
                }
            codes = [requested]
            unscoped = False
        listed = self.assets.list_assets(
            review_status=review_status,
            asset_type=asset_type,
            tag=tag,
            query=query,
            category=category,
            project_codes=codes,
            include_unscoped=unscoped,
            limit=limit,
            offset=offset,
        )
        task_ids = [item.get("task_id") for item in listed["items"] if item.get("task_id")]
        projects = self._project_codes(task_ids)
        items = [self._card(item, projects.get(item.get("task_id") or "")) for item in listed["items"]]
        categories = self._categories([item["asset_id"] for item in items])
        for item in items:
            item["category"] = categories.get(item["asset_id"])
        scope_codes = codes
        scope_unscoped = unscoped if codes is not None else True
        return {
            "items": items,
            "total": listed["total"],
            "limit": listed["limit"],
            "offset": listed["offset"],
            "facets": self._facets(project_codes=scope_codes, include_unscoped=scope_unscoped),
            "category_counts": self._category_counts(
                project_codes=scope_codes, include_unscoped=scope_unscoped
            ),
        }

    def detail(self, asset_id: str) -> dict[str, Any]:
        asset = self.assets.get(asset_id)
        projects = self._project_codes([asset.get("task_id")] if asset.get("task_id") else [])
        card = self._card(asset, projects.get(asset.get("task_id") or ""))
        card["category"] = self._categories([asset_id]).get(asset_id)
        task = self._task_summary(asset.get("task_id"))
        return {
            "asset": card,
            "versions": asset["versions"],
            "tags": asset["tags"],
            "provenance": self._provenance(asset),
            "task": task,
            "events": self._events(asset.get("task_id")),
            "metadata": asset.get("metadata") or {},
            "source": asset.get("source"),
        }

    def _card(self, detail: dict[str, Any], project_code: str | None) -> dict[str, Any]:
        current = next(
            (item for item in detail.get("versions") or [] if item["version_id"] == detail.get("current_version_id")),
            None,
        )
        image_format = str((current or {}).get("format") or "").upper()
        is_audio = image_format in _AUDIO_FORMATS or str(detail.get("asset_type") or "").upper() == "AUDIO"
        asset_id = detail["asset_id"]
        return {
            "asset_id": asset_id,
            "logical_name": detail["logical_name"],
            "asset_type": detail["asset_type"],
            "review_status": detail["review_status"],
            "lifecycle_stage": detail["lifecycle_stage"],
            "tags": detail.get("tags") or [],
            "version": None if current is None else current["version"],
            "version_id": None if current is None else current["version_id"],
            "width": None if current is None else current["width"],
            "height": None if current is None else current["height"],
            "format": None if current is None else current["format"],
            "sha256": None if current is None else current["sha256"],
            "preview_url": f"/api/v1/assets/{asset_id}/preview" if image_format in _PREVIEW_FORMATS else None,
            "model_url": f"/api/v1/assets/{asset_id}/preview" if image_format in _MODEL_FORMATS else None,
            "video_url": f"/api/v1/assets/{asset_id}/preview" if image_format in _VIDEO_FORMATS and not is_audio else None,
            "audio_url": f"/api/v1/assets/{asset_id}/preview" if is_audio else None,
            "ue_object_path": detail.get("ue_object_path"),
            "task_id": detail.get("task_id"),
            "project_code": project_code,
            "source": detail.get("source"),
            "created_at": detail.get("created_at"),
            "updated_at": detail.get("updated_at"),
        }

    def _provenance(self, detail: dict[str, Any]) -> dict[str, Any]:
        current = next(
            (item for item in detail.get("versions") or [] if item["version_id"] == detail.get("current_version_id")),
            None,
        )
        meta = (current or {}).get("metadata") or {}
        if not isinstance(meta, dict):
            meta = {}
        parameters = meta.get("parameters") if isinstance(meta.get("parameters"), dict) else {}
        return {
            "prompt": meta.get("prompt") if meta.get("prompt") is not None else parameters.get("prompt"),
            "seed": meta.get("seed") if meta.get("seed") is not None else parameters.get("seed"),
            "model": meta.get("model") if meta.get("model") is not None else parameters.get("model"),
            "workflow_id": meta.get("workflow_id"),
            "workflow_version": meta.get("workflow_version"),
            "task_id": detail.get("task_id") or meta.get("task_id"),
            "sha256": None if current is None else current.get("sha256"),
            "format": None if current is None else current.get("format"),
            "width": None if current is None else current.get("width"),
            "height": None if current is None else current.get("height"),
            "generated_at": meta.get("generated_at") or (None if current is None else current.get("created_at")),
            "ue_object_path": detail.get("ue_object_path"),
            "prompt_id": meta.get("prompt_id"),
            "parameters": parameters,
        }

    def _project_codes(self, task_ids: list[str | None]) -> dict[str, str | None]:
        ids = [item for item in task_ids if item]
        if not ids:
            return {}
        marks = ", ".join("?" for _ in ids)
        with self.db.cursor() as conn:
            rows = conn.execute(
                f"SELECT id, enterprise_project_code FROM tasks WHERE id IN ({marks})",
                ids,
            ).fetchall()
        return {row["id"]: row["enterprise_project_code"] for row in rows}

    def _facets(
        self, *, project_codes: list[str] | None, include_unscoped: bool
    ) -> dict[str, list[str]]:
        clauses = ["deleted = 0"]
        params: list[Any] = []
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
        with self.db.cursor() as conn:
            types = [
                row["asset_type"]
                for row in conn.execute(
                    f"SELECT DISTINCT asset_type FROM assets WHERE {where} ORDER BY asset_type",
                    params,
                ).fetchall()
            ]
            tags = [
                row["tag"]
                for row in conn.execute(
                    f"""
                    SELECT DISTINCT tag FROM asset_tags
                    WHERE asset_id IN (SELECT id FROM assets WHERE {where})
                    ORDER BY tag
                    """,
                    params,
                ).fetchall()
            ]
            projects = [
                row["enterprise_project_code"]
                for row in conn.execute(
                    """
                    SELECT DISTINCT enterprise_project_code FROM tasks
                    WHERE enterprise_project_code IS NOT NULL AND enterprise_project_code != ''
                    ORDER BY enterprise_project_code
                    """
                ).fetchall()
                if row["enterprise_project_code"]
            ]
        if project_codes is not None:
            allowed = set(project_codes)
            projects = [code for code in projects if code in allowed]
        return {"asset_types": types, "tags": tags, "project_codes": projects}

    def _categories(self, asset_ids: list[str]) -> dict[str, str]:
        ids = [item for item in asset_ids if item]
        if not ids:
            return {}
        marks = ", ".join("?" for _ in ids)
        with self.db.cursor() as conn:
            rows = conn.execute(
                f"SELECT asset_id, category FROM asset_texture_categories WHERE asset_id IN ({marks})",
                ids,
            ).fetchall()
        return {row["asset_id"]: row["category"] for row in rows}

    def _category_counts(
        self, *, project_codes: list[str] | None, include_unscoped: bool
    ) -> dict[str, int]:
        clauses = ["a.deleted = 0"]
        params: list[Any] = []
        if project_codes is not None:
            codes = [code for code in project_codes if code]
            unscoped = (
                "(a.task_id IS NULL OR a.task_id = '' OR a.task_id IN ("
                "SELECT id FROM tasks WHERE enterprise_project_code IS NULL "
                "OR enterprise_project_code = ''))"
            )
            if codes:
                marks = ", ".join("?" for _ in codes)
                clauses.append(
                    "(a.task_id IN (SELECT id FROM tasks WHERE enterprise_project_code IN ("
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
        with self.db.cursor() as conn:
            rows = conn.execute(
                f"""
                SELECT c.category AS category, COUNT(*) AS n
                FROM asset_texture_categories c
                JOIN assets a ON a.id = c.asset_id
                WHERE {where}
                GROUP BY c.category
                """,
                params,
            ).fetchall()
        return {row["category"]: int(row["n"]) for row in rows}

    def _task_summary(self, task_id: str | None) -> dict[str, Any] | None:
        if not task_id:
            return None
        with self.db.cursor() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if row is None:
                return None
            steps = conn.execute(
                "SELECT id, step_index, step_type, status, error_code, output_json FROM task_steps WHERE task_id = ? ORDER BY step_index",
                (task_id,),
            ).fetchall()
        trimmed_steps = []
        for step in steps:
            output = _load_json(step["output_json"], {})
            kept: dict[str, Any] = {}
            if isinstance(output, dict):
                for key in ("asset_id", "logical_name", "ue_object_path", "asset_path", "stored_path", "workflow_id"):
                    if key in output:
                        kept[key] = output[key]
                result = output.get("result")
                if isinstance(result, dict):
                    for key in ("asset_path", "ue_object_path", "file_path", "package_path"):
                        if key in result:
                            kept[key] = result[key]
            trimmed_steps.append(
                {
                    "step_id": step["id"],
                    "step_index": step["step_index"],
                    "step_type": step["step_type"],
                    "status": step["status"],
                    "error_code": step["error_code"],
                    "output": kept,
                }
            )
        return {
            "task_id": row["id"],
            "status": row["status"],
            "workflow_id": row["workflow_id"],
            "request_text": row["request_text"],
            "enterprise_project_code": row["enterprise_project_code"],
            "error_code": row["error_code"],
            "error_message": row["error_message"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "steps": trimmed_steps,
        }

    def _events(self, task_id: str | None, limit: int = 50) -> list[dict[str, Any]]:
        if not task_id:
            return []
        with self.db.cursor() as conn:
            rows = conn.execute(
                """
                SELECT id, step_id, event_type, level, message, created_at
                FROM task_events WHERE task_id = ?
                ORDER BY id DESC LIMIT ?
                """,
                (task_id, max(1, min(int(limit), 200))),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "step_id": row["step_id"],
                "event_type": row["event_type"],
                "level": row["level"],
                "message": row["message"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]


def guard_project(project_code: str | None, scope: Any) -> None:
    if scope is None:
        return
    from security.enterprise import project_visible

    if not project_visible(project_code, scope):
        raise AppError(404, "ASSET_NOT_FOUND", "资产不存在")
