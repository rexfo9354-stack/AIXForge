"""七张 UVPS 表的持久化。

版本行只插入、不更新。一次保存把 Plan 行、版本快照和资产绑定放在同一个事务里。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from storage.db import Database
from uvps.exceptions import UvpsError
from uvps.schemas.plan import UvpsPlan


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10].upper()}"


def canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def content_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


class UvpsRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create_plan(
        self,
        plan: UvpsPlan,
        *,
        created_by: str | None,
    ) -> dict[str, Any]:
        plan_id = plan.metadata.plan_id or new_id("UVP")
        version_id = new_id("UPV")
        stamp = plan.metadata.created_at or utc_now()
        plan.metadata.plan_id = plan_id
        plan.metadata.version = 1
        plan.metadata.created_at = stamp
        plan.metadata.updated_at = stamp
        payload = plan.model_dump(mode="json")
        try:
            with self.db.cursor() as conn:
                conn.execute(
                    """
                    INSERT INTO uvps_plans (
                        plan_id, project_id, episode_id, status, current_version,
                        title, source_type, created_by, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
                    """,
                    (
                        plan_id,
                        plan.metadata.project_id,
                        plan.metadata.episode_id,
                        plan.metadata.status,
                        plan.metadata.title,
                        plan.metadata.source_type,
                        created_by,
                        stamp,
                        stamp,
                    ),
                )
                self._insert_version(conn, version_id, plan_id, payload, created_by, stamp)
                self._insert_bindings(conn, version_id, plan, stamp)
                conn.commit()
        except sqlite3.IntegrityError as exc:
            raise UvpsError(409, "VERSION_CONFLICT", "Plan 已存在，不能覆盖") from exc
        return self.get_plan(plan_id)

    def append_version(
        self,
        plan_id: str,
        plan: UvpsPlan,
        *,
        created_by: str | None,
    ) -> dict[str, Any]:
        stamp = utc_now()
        try:
            with self.db.cursor() as conn:
                row = conn.execute(
                    "SELECT current_version, project_id, status FROM uvps_plans WHERE plan_id = ?",
                    (plan_id,),
                ).fetchone()
                if row is None:
                    raise UvpsError(404, "PLAN_NOT_FOUND", "Plan 不存在")
                if row["status"] == "archived":
                    raise UvpsError(409, "VERSION_CONFLICT", "已归档的 Plan 不能再修改")
                version = int(row["current_version"]) + 1
                version_id = new_id("UPV")
                plan.metadata.plan_id = plan_id
                plan.metadata.project_id = row["project_id"]
                plan.metadata.version = version
                plan.metadata.updated_at = stamp
                if not plan.metadata.created_at:
                    plan.metadata.created_at = stamp
                payload = plan.model_dump(mode="json")
                self._insert_version(conn, version_id, plan_id, payload, created_by, stamp)
                conn.execute(
                    """
                    UPDATE uvps_plans
                    SET current_version = ?, status = ?, title = ?, source_type = ?,
                        episode_id = ?, updated_at = ?
                    WHERE plan_id = ?
                    """,
                    (
                        version,
                        plan.metadata.status,
                        plan.metadata.title,
                        plan.metadata.source_type,
                        plan.metadata.episode_id,
                        stamp,
                        plan_id,
                    ),
                )
                self._insert_bindings(conn, version_id, plan, stamp)
                conn.commit()
        except UvpsError:
            raise
        except sqlite3.IntegrityError as exc:
            raise UvpsError(409, "VERSION_CONFLICT", "Plan 版本已存在，不能覆盖") from exc
        return self.get_plan(plan_id)

    def get_plan(self, plan_id: str) -> dict[str, Any]:
        with self.db.cursor() as conn:
            row = conn.execute("SELECT * FROM uvps_plans WHERE plan_id = ?", (plan_id,)).fetchone()
            if row is None:
                raise UvpsError(404, "PLAN_NOT_FOUND", "Plan 不存在")
            version = self._version_row(conn, plan_id, int(row["current_version"]))
        return self._pack(row, version)

    def get_version(self, plan_id: str, version: int) -> dict[str, Any]:
        with self.db.cursor() as conn:
            row = conn.execute("SELECT * FROM uvps_plans WHERE plan_id = ?", (plan_id,)).fetchone()
            if row is None:
                raise UvpsError(404, "PLAN_NOT_FOUND", "Plan 不存在")
            version_row = self._version_row(conn, plan_id, version)
        return self._pack(row, version_row, version_status=True)

    def list_plans(self, project_id: str | None = None) -> list[dict[str, Any]]:
        sql = (
            "SELECT plan_id, project_id, episode_id, status, current_version, title,"
            " source_type, created_at, updated_at FROM uvps_plans"
        )
        params: tuple[Any, ...] = ()
        if project_id:
            sql += " WHERE project_id = ?"
            params = (project_id,)
        sql += " ORDER BY updated_at DESC"
        with self.db.cursor() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def list_versions(self, plan_id: str) -> list[dict[str, Any]]:
        with self.db.cursor() as conn:
            exists = conn.execute(
                "SELECT 1 FROM uvps_plans WHERE plan_id = ?", (plan_id,)
            ).fetchone()
            if exists is None:
                raise UvpsError(404, "PLAN_NOT_FOUND", "Plan 不存在")
            rows = conn.execute(
                """
                SELECT version_id, plan_id, version, spec_version, content_hash, created_at, created_by
                FROM uvps_plan_versions
                WHERE plan_id = ?
                ORDER BY version ASC
                """,
                (plan_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def version_payload(self, plan_id: str, version: int) -> dict[str, Any]:
        with self.db.cursor() as conn:
            row = self._version_row(conn, plan_id, version)
        return json.loads(row["plan_json"])

    def add_validation(
        self,
        *,
        plan_id: str,
        plan_version: int,
        status: str,
        result: dict[str, Any],
        validator_version: str | None = None,
    ) -> str:
        validation_id = new_id("VAL")
        stamp = utc_now()
        with self.db.cursor() as conn:
            conn.execute(
                """
                INSERT INTO uvps_validation_records (
                    validation_id, plan_id, plan_version, status, result_json,
                    validator_version, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    validation_id,
                    plan_id,
                    plan_version,
                    status,
                    json.dumps(result, ensure_ascii=False),
                    validator_version,
                    stamp,
                ),
            )
            conn.commit()
        return validation_id

    def list_validations(self, plan_id: str) -> list[dict[str, Any]]:
        with self.db.cursor() as conn:
            rows = conn.execute(
                """
                SELECT validation_id, plan_id, plan_version, status, result_json,
                       validator_version, created_at
                FROM uvps_validation_records
                WHERE plan_id = ?
                ORDER BY created_at ASC
                """,
                (plan_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_validation(self, validation_id: str) -> dict[str, Any]:
        with self.db.cursor() as conn:
            row = conn.execute(
                """
                SELECT validation_id, plan_id, plan_version, status, result_json,
                       validator_version, created_at
                FROM uvps_validation_records
                WHERE validation_id = ?
                """,
                (validation_id,),
            ).fetchone()
        if row is None:
            raise UvpsError(404, "VALIDATION_NOT_FOUND", "校验记录不存在")
        return dict(row)

    def set_plan_status(self, plan_id: str, status: str) -> str:
        """只改 Plan 行状态。不改版本快照，也不能标成 confirmed。"""
        if status not in {"draft", "validated"}:
            raise UvpsError(409, "VERSION_CONFLICT", "校验不能把 Plan 标为已确认")
        with self.db.cursor() as conn:
            row = conn.execute(
                "SELECT status FROM uvps_plans WHERE plan_id = ?",
                (plan_id,),
            ).fetchone()
            if row is None:
                raise UvpsError(404, "PLAN_NOT_FOUND", "Plan 不存在")
            if row["status"] == "archived":
                return "archived"
            conn.execute(
                "UPDATE uvps_plans SET status = ?, updated_at = ? WHERE plan_id = ?",
                (status, utc_now(), plan_id),
            )
            conn.commit()
        return status

    def add_compile(
        self,
        *,
        plan_id: str,
        version_id: str,
        adapter_id: str,
        output: dict[str, Any],
        status: str,
        workflow_id: str | None = None,
        workflow_version: str | None = None,
    ) -> str:
        compile_id = new_id("CMP")
        stamp = utc_now()
        encoded = canonical_json(output)
        with self.db.cursor() as conn:
            conn.execute(
                """
                INSERT INTO uvps_compile_records (
                    compile_id, plan_id, version_id, adapter_id, workflow_id,
                    workflow_version, output_json, output_hash, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    compile_id,
                    plan_id,
                    version_id,
                    adapter_id,
                    workflow_id,
                    workflow_version,
                    encoded,
                    hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
                    status,
                    stamp,
                ),
            )
            conn.commit()
        return compile_id

    def list_compiles(self, plan_id: str) -> list[dict[str, Any]]:
        with self.db.cursor() as conn:
            exists = conn.execute(
                "SELECT 1 FROM uvps_plans WHERE plan_id = ?",
                (plan_id,),
            ).fetchone()
            if exists is None:
                raise UvpsError(404, "PLAN_NOT_FOUND", "Plan 不存在")
            rows = conn.execute(
                """
                SELECT compile_id, plan_id, version_id, adapter_id, workflow_id,
                       workflow_version, output_json, output_hash, status, created_at
                FROM uvps_compile_records
                WHERE plan_id = ?
                ORDER BY created_at ASC
                """,
                (plan_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_compile(self, compile_id: str) -> dict[str, Any]:
        with self.db.cursor() as conn:
            row = conn.execute(
                """
                SELECT compile_id, plan_id, version_id, adapter_id, workflow_id,
                       workflow_version, output_json, output_hash, status, created_at
                FROM uvps_compile_records
                WHERE compile_id = ?
                """,
                (compile_id,),
            ).fetchone()
        if row is None:
            raise UvpsError(404, "COMPILE_NOT_FOUND", "编译记录不存在")
        return dict(row)

    def add_task_link(
        self,
        *,
        version_id: str,
        task_id: str,
        media_type: str,
        shot_id: str | None = None,
        compile_id: str | None = None,
    ) -> str:
        link_id = new_id("LNK")
        with self.db.cursor() as conn:
            conn.execute(
                """
                INSERT INTO uvps_task_links (
                    link_id, version_id, compile_id, shot_id, task_id, media_type, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (link_id, version_id, compile_id, shot_id, task_id, media_type, utc_now()),
            )
            conn.commit()
        return link_id

    def add_llm_run(
        self,
        *,
        plan_id: str,
        operation: str,
        status: str,
        version_id: str | None = None,
        model: str | None = None,
        prompt_tokens: int | None = 0,
        completion_tokens: int | None = 0,
        error_message: str | None = None,
        duration_ms: int | None = None,
        tokens_known: int | None = None,
        token_record_status: str | None = None,
        run_id: str | None = None,
    ) -> str:
        run_id = run_id or new_id("RUN")
        if tokens_known is None:
            tokens_known = 0 if prompt_tokens is None or completion_tokens is None else 1
        with self.db.cursor() as conn:
            conn.execute(
                """
                INSERT INTO uvps_llm_runs (
                    run_id, plan_id, version_id, operation, model, status,
                    prompt_tokens, completion_tokens, error_message, created_at,
                    duration_ms, tokens_known, token_record_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    plan_id,
                    version_id,
                    operation,
                    model,
                    status,
                    prompt_tokens,
                    completion_tokens,
                    error_message,
                    utc_now(),
                    duration_ms,
                    int(tokens_known),
                    token_record_status,
                ),
            )
            conn.commit()
        return run_id

    def list_llm_runs(self, plan_id: str) -> list[dict[str, Any]]:
        with self.db.cursor() as conn:
            exists = conn.execute(
                "SELECT 1 FROM uvps_plans WHERE plan_id = ?",
                (plan_id,),
            ).fetchone()
            if exists is None:
                raise UvpsError(404, "PLAN_NOT_FOUND", "Plan 不存在")
            rows = conn.execute(
                """
                SELECT run_id, plan_id, version_id, operation, model, status,
                       prompt_tokens, completion_tokens, error_message, created_at,
                       duration_ms, tokens_known, token_record_status
                FROM uvps_llm_runs
                WHERE plan_id = ?
                ORDER BY created_at ASC
                """,
                (plan_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def _insert_version(
        self,
        conn: sqlite3.Connection,
        version_id: str,
        plan_id: str,
        payload: dict[str, Any],
        created_by: str | None,
        stamp: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO uvps_plan_versions (
                version_id, plan_id, version, spec_version, plan_json,
                content_hash, created_at, created_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                version_id,
                plan_id,
                int(payload["metadata"]["version"]),
                payload.get("spec_version") or "1.2.0",
                canonical_json(payload),
                content_hash(payload),
                stamp,
                created_by,
            ),
        )

    def _insert_bindings(
        self,
        conn: sqlite3.Connection,
        version_id: str,
        plan: UvpsPlan,
        stamp: str,
    ) -> None:
        entities = (
            plan.entities.characters + plan.entities.scenes + plan.entities.props
        )
        for entity in entities:
            for binding in entity.asset_bindings:
                row_id = f"{version_id}:{binding.binding_id}"
                business_ref = json.dumps(
                    entity.business_ref.model_dump(mode="json"),
                    ensure_ascii=False,
                )
                conn.execute(
                    """
                    INSERT INTO uvps_asset_bindings (
                        binding_id, version_id, entity_id, business_ref, asset_id,
                        asset_version_id, asset_role, binding_order, is_primary, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        row_id,
                        version_id,
                        binding.entity_id,
                        business_ref,
                        binding.asset_id,
                        binding.asset_version_id,
                        binding.asset_role,
                        binding.binding_order,
                        1 if binding.is_primary else 0,
                        stamp,
                    ),
                )

    def _version_row(self, conn: sqlite3.Connection, plan_id: str, version: int) -> sqlite3.Row:
        row = conn.execute(
            """
            SELECT * FROM uvps_plan_versions
            WHERE plan_id = ? AND version = ?
            """,
            (plan_id, version),
        ).fetchone()
        if row is None:
            raise UvpsError(404, "PLAN_NOT_FOUND", f"Plan 版本不存在: {version}")
        return row

    def _pack(
        self,
        plan_row: sqlite3.Row,
        version_row: sqlite3.Row,
        *,
        version_status: bool = False,
    ) -> dict[str, Any]:
        payload = json.loads(version_row["plan_json"])
        payload["metadata"]["status"] = (
            payload["metadata"].get("status") if version_status else plan_row["status"]
        )
        if not version_status:
            payload["metadata"]["version"] = int(plan_row["current_version"])
        return {
            "plan_id": plan_row["plan_id"],
            "project_id": plan_row["project_id"],
            "episode_id": plan_row["episode_id"],
            "status": plan_row["status"],
            "current_version": int(plan_row["current_version"]),
            "title": plan_row["title"],
            "source_type": plan_row["source_type"],
            "version_id": version_row["version_id"],
            "content_hash": version_row["content_hash"],
            "plan": payload,
        }
