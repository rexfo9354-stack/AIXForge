"""工作流服务：JSON + Schema 登记、校验与默认切换。"""

from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from assets.hashing import sha256_bytes
from observability.errors import AppError
from security.paths import ensure_within, write_bytes_atomic
from storage.db import Database
from workflows.validator import (
    MAX_BATCH_SIZE,
    RESOURCE_CLASSES,
    WORKFLOW_ID_RE,
    parse_json_bytes,
    validate_parameters,
    validate_schema,
    validate_workflow_document,
)


def _derive_registry_metadata(schema: Any) -> dict[str, Any]:
    """从 schema 推导注册元数据（依赖 / 测试输入 / 预期输出）。

    约定落在 `x-comfyui` 扩展字段内，保持 JSON Schema 标准结构不变。
    """
    if not isinstance(schema, dict):
        return {"dependencies": {}, "test_input": {}, "expected_output": {}}
    extension = schema.get("x-comfyui")
    extension = extension if isinstance(extension, dict) else {}
    dependencies = extension.get("dependencies")
    expected_output = extension.get("outputs")
    examples = schema.get("examples")
    test_input = (
        examples[0]
        if isinstance(examples, list) and examples and isinstance(examples[0], dict)
        else {}
    )
    return {
        "dependencies": dependencies if isinstance(dependencies, dict) else {},
        "test_input": test_input,
        "expected_output": expected_output if isinstance(expected_output, (dict, list)) else {},
    }


def _registry_warnings(metadata: dict[str, Any]) -> list[dict[str, str]]:
    """注册元数据缺失项转为告警（不阻断登记，便于渐进补全）。"""
    warnings: list[dict[str, str]] = []
    if not metadata.get("dependencies"):
        warnings.append(
            {"path": "registry.dependencies", "message": "缺少依赖声明 x-comfyui.dependencies"}
        )
    if not metadata.get("test_input"):
        warnings.append(
            {"path": "registry.test_input", "message": "缺少测试输入 examples[0]"}
        )
    if not metadata.get("expected_output"):
        warnings.append(
            {"path": "registry.expected_output", "message": "缺少预期输出 x-comfyui.outputs"}
        )
    return warnings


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


class WorkflowService:
    def __init__(self, db: Database, data_root: str | Path) -> None:
        self.db = db
        self.data_root = Path(data_root)
        self.workflows_root = self.data_root / "workflows" / "comfyui"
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
    def _detail(self, row: Any) -> dict[str, Any]:
        validation = _load_json(row["validation_json"], None)
        return {
            "workflow_id": row["id"],
            "id": row["id"],
            "name": row["name"],
            "version": row["version"],
            "workflow_file": row["workflow_file"],
            "resource_class": row["resource_class"],
            "checksum": row["checksum"],
            "enabled": bool(row["enabled"]),
            "is_default": bool(row["is_default"]),
            "validation": validation,
            "validated_at": row["validated_at"],
            "max_batch": int(row["max_batch"]),
            "registry": {
                "dependencies": _load_json(row["dependencies_json"], {}),
                "test_input": _load_json(row["test_input_json"], {}),
                "expected_output": _load_json(row["expected_output_json"], {}),
            },
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _get_row(self, conn: Any, workflow_id: str) -> Any:
        row = conn.execute("SELECT * FROM workflows WHERE id = ?", (workflow_id,)).fetchone()
        if row is None:
            raise AppError(404, "WORKFLOW_NOT_FOUND", f"工作流未登记: {workflow_id}")
        return row

    # ------------------------------------------------------------------ 登记
    def register(
        self,
        *,
        workflow_bytes: bytes,
        schema_bytes: bytes | None = None,
        workflow_id: str | None = None,
        name: str | None = None,
        resource_class: str | None = None,
        version: int | None = None,
        filename: str | None = None,
        dependencies: dict[str, Any] | None = None,
        test_input: dict[str, Any] | None = None,
        expected_output: dict[str, Any] | list[Any] | None = None,
        max_batch: int | None = None,
    ) -> dict[str, Any]:
        try:
            payload = parse_json_bytes(workflow_bytes, "workflow")
        except ValueError as exc:
            raise AppError(422, "SCHEMA_INVALID", str(exc)) from exc
        schema: Any = {}
        if schema_bytes:
            try:
                schema = parse_json_bytes(schema_bytes, "schema")
            except ValueError as exc:
                raise AppError(422, "SCHEMA_INVALID", str(exc)) from exc
        schema_errors = validate_schema(schema)
        document_errors = validate_workflow_document(payload)
        errors = schema_errors + document_errors
        if errors:
            raise AppError(422, "SCHEMA_INVALID", "工作流或 Schema 校验失败", details={"errors": errors})

        resolved_id = (
            workflow_id
            or (payload.get("id") if isinstance(payload, dict) else None)
            or (Path(filename).stem if filename else None)
            or ""
        )
        resolved_id = str(resolved_id).strip()
        if not WORKFLOW_ID_RE.match(resolved_id):
            raise AppError(
                400,
                "VALIDATION_ERROR",
                "workflow_id 非法（允许字母数字及 _.-，最长 64）",
            )
        resolved_class = (resource_class or payload.get("resource_class") or "GPU_HEAVY").strip().upper()
        if resolved_class not in RESOURCE_CLASSES:
            raise AppError(400, "VALIDATION_ERROR", f"未知资源等级: {resolved_class}")
        resolved_name = (name or payload.get("name") or resolved_id).strip()[:200]

        derived = _derive_registry_metadata(schema)
        resolved_dependencies = (
            dependencies if dependencies is not None else derived["dependencies"]
        )
        resolved_test_input = test_input if test_input is not None else derived["test_input"]
        resolved_expected_output = (
            expected_output if expected_output is not None else derived["expected_output"]
        )
        if max_batch is None:
            resolved_max_batch = MAX_BATCH_SIZE
        else:
            try:
                resolved_max_batch = int(max_batch)
            except (TypeError, ValueError) as exc:
                raise AppError(400, "VALIDATION_ERROR", "max_batch 必须是整数") from exc
            if not 1 <= resolved_max_batch <= MAX_BATCH_SIZE:
                raise AppError(
                    400,
                    "VALIDATION_ERROR",
                    f"max_batch 必须在 1..{MAX_BATCH_SIZE} 之间（单工作站受限批量）",
                )

        with self._lock:
            with self._tx() as conn:
                existing = conn.execute("SELECT * FROM workflows WHERE id = ?", (resolved_id,)).fetchone()
                if existing is not None:
                    current_version = int(existing["version"])
                    if version is not None:
                        if int(version) == current_version:
                            raise AppError(409, "DUPLICATE_ID", f"工作流 {resolved_id} v{version} 已存在")
                        if int(version) != current_version + 1:
                            raise AppError(
                                400,
                                "VALIDATION_ERROR",
                                f"新版本必须为 v{current_version + 1}",
                            )
                        new_version = int(version)
                    else:
                        new_version = current_version + 1
                else:
                    new_version = int(version) if version and int(version) > 0 else 1

                folder = ensure_within(
                    self.workflows_root,
                    self.workflows_root / resolved_id / f"v{new_version}",
                )
                workflow_path = folder / "workflow.json"
                schema_path = folder / "schema.json"
                write_bytes_atomic(workflow_path, workflow_bytes)
                write_bytes_atomic(schema_path, schema_bytes or b"{}")
                checksum = sha256_bytes(workflow_bytes)
                now = utc_now()
                validation = {
                    "valid": True,
                    "errors": [],
                    "warnings": _registry_warnings(
                        {
                            "dependencies": resolved_dependencies,
                            "test_input": resolved_test_input,
                            "expected_output": resolved_expected_output,
                        }
                    ),
                    "checked_at": now,
                    "schema_hash": sha256_bytes(schema_path.read_bytes()),
                }
                if existing is None:
                    has_default = conn.execute(
                        "SELECT 1 FROM workflows WHERE is_default = 1"
                    ).fetchone()
                    conn.execute(
                        """
                        INSERT INTO workflows
                            (id, name, version, workflow_file, schema_json, resource_class, checksum,
                             enabled, is_default, validation_json, validated_at,
                             dependencies_json, test_input_json, expected_output_json, max_batch,
                             created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            resolved_id,
                            resolved_name,
                            new_version,
                            str(workflow_path),
                            _dump_json(schema),
                            resolved_class,
                            checksum,
                            0 if has_default else 1,
                            _dump_json(validation),
                            now,
                            _dump_json(resolved_dependencies),
                            _dump_json(resolved_test_input),
                            _dump_json(resolved_expected_output),
                            resolved_max_batch,
                            now,
                            now,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE workflows
                        SET name = ?, version = ?, workflow_file = ?, schema_json = ?,
                            resource_class = ?, checksum = ?, validation_json = ?,
                            validated_at = ?, dependencies_json = ?, test_input_json = ?,
                            expected_output_json = ?, max_batch = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            resolved_name,
                            new_version,
                            str(workflow_path),
                            _dump_json(schema),
                            resolved_class,
                            checksum,
                            _dump_json(validation),
                            now,
                            _dump_json(resolved_dependencies),
                            _dump_json(resolved_test_input),
                            _dump_json(resolved_expected_output),
                            resolved_max_batch,
                            now,
                            resolved_id,
                        ),
                    )
                row = self._get_row(conn, resolved_id)
                return self._detail(row)

    # ------------------------------------------------------------------ 查询
    def list_workflows(self, *, enabled: bool | None = None) -> dict[str, Any]:
        clauses: list[str] = []
        params: list[Any] = []
        if enabled is not None:
            clauses.append("enabled = ?")
            params.append(1 if enabled else 0)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._read() as conn:
            rows = conn.execute(
                f"SELECT * FROM workflows {where} ORDER BY is_default DESC, updated_at DESC",
                params,
            ).fetchall()
            items = [self._detail(row) for row in rows]
        return {"items": items, "total": len(items)}

    def get(self, workflow_id: str) -> dict[str, Any]:
        with self._read() as conn:
            return self._detail(self._get_row(conn, workflow_id))

    def schema(self, workflow_id: str) -> dict[str, Any]:
        with self._read() as conn:
            row = self._get_row(conn, workflow_id)
        return {
            "workflow_id": workflow_id,
            "version": row["version"],
            "schema": _load_json(row["schema_json"], {}),
        }

    def examples(self, workflow_id: str) -> dict[str, Any]:
        with self._read() as conn:
            row = self._get_row(conn, workflow_id)
        schema = _load_json(row["schema_json"], {})
        examples = schema.get("examples")
        if isinstance(examples, list) and examples:
            return {"workflow_id": workflow_id, "examples": examples}
        properties = schema.get("properties") if isinstance(schema, dict) else None
        sample: dict[str, Any] = {}
        if isinstance(properties, dict):
            for key, spec in properties.items():
                if isinstance(spec, dict) and "default" in spec:
                    sample[key] = spec["default"]
        return {"workflow_id": workflow_id, "examples": [sample] if sample else []}

    # ------------------------------------------------------------------ 校验
    def validate(self, workflow_id: str) -> dict[str, Any]:
        with self._read() as conn:
            row = self._get_row(conn, workflow_id)
        workflow_path = Path(row["workflow_file"])
        schema_path = workflow_path.with_name("schema.json")
        try:
            workflow_bytes = workflow_path.read_bytes()
            schema_bytes = schema_path.read_bytes()
        except OSError as exc:
            raise AppError(422, "SCHEMA_INVALID", f"工作流文件缺失: {exc}") from exc
        try:
            payload = parse_json_bytes(workflow_bytes, "workflow")
            schema = parse_json_bytes(schema_bytes, "schema")
        except ValueError as exc:
            result = {
                "workflow_id": workflow_id,
                "valid": False,
                "errors": [{"path": "workflow", "message": str(exc)}],
            }
        else:
            errors = validate_schema(schema) + validate_workflow_document(payload)
            registry = _derive_registry_metadata(schema)
            result = {
                "workflow_id": workflow_id,
                "version": row["version"],
                "valid": not errors,
                "errors": errors,
                "warnings": _registry_warnings(registry),
                "registry": registry,
                "schema_hash": sha256_bytes(schema_bytes),
            }
        now = utc_now()
        result["checked_at"] = now
        with self._lock:
            with self._tx() as conn:
                conn.execute(
                    "UPDATE workflows SET validation_json = ?, validated_at = ?, updated_at = ? WHERE id = ?",
                    (_dump_json(result), now, now, workflow_id),
                )
        return result

    def validate_all(self) -> dict[str, Any]:
        with self._read() as conn:
            ids = [
                row["id"]
                for row in conn.execute("SELECT id FROM workflows WHERE enabled = 1").fetchall()
            ]
        all_errors: list[dict[str, Any]] = []
        all_warnings: list[dict[str, Any]] = []
        for workflow_id in ids:
            try:
                result = self.validate(workflow_id)
            except AppError as exc:
                all_errors.append(
                    {
                        "workflow_id": workflow_id,
                        "valid": False,
                        "errors": [{"path": "workflow", "message": exc.message}],
                    }
                )
                continue
            if result.get("warnings"):
                all_warnings.append(
                    {"workflow_id": workflow_id, "warnings": result["warnings"]}
                )
            if not result.get("valid"):
                all_errors.append(
                    {
                        "workflow_id": workflow_id,
                        "valid": False,
                        "errors": result.get("errors", []),
                    }
                )
        return {
            "valid": not all_errors,
            "n": len(ids),
            "errors": all_errors,
            "warnings": all_warnings,
            "checked_at": utc_now(),
        }

    def set_default(self, workflow_id: str) -> dict[str, Any]:
        result = self.validate(workflow_id)
        if not result.get("valid"):
            raise AppError(
                409,
                "WORKFLOW_INVALID",
                f"工作流校验失败，不能设为默认: {workflow_id}",
                details={"errors": result.get("errors", [])},
            )
        with self._lock:
            with self._tx() as conn:
                row = self._get_row(conn, workflow_id)
                if not int(row["enabled"]):
                    raise AppError(409, "WORKFLOW_INVALID", "工作流已停用")
                conn.execute("UPDATE workflows SET is_default = 0 WHERE is_default = 1")
                conn.execute(
                    "UPDATE workflows SET is_default = 1, updated_at = ? WHERE id = ?",
                    (utc_now(), workflow_id),
                )
                return self._detail(self._get_row(conn, workflow_id))

    def validate_parameters_for_task(
        self, workflow_id: str, parameters: dict[str, Any]
    ) -> list[dict[str, Any]]:
        with self._read() as conn:
            row = conn.execute(
                "SELECT schema_json FROM workflows WHERE id = ? AND enabled = 1",
                (workflow_id,),
            ).fetchone()
        if row is None:
            return [{"path": "workflow_id", "message": "工作流未登记或已停用"}]
        schema = _load_json(row["schema_json"], {})
        return validate_parameters(schema, parameters)


__all__ = ["WorkflowService"]
