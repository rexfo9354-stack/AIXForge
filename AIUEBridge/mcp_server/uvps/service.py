"""UVPS Plan 的写入口。映射和差异都不直接写短剧文档。"""

from __future__ import annotations

import json
from typing import Any

from assets.service import AssetService
from config import AppConfig
from observability.errors import AppError
from observability.token_usage import TokenUsageStore
from storage.db import Database
from uvps.domain.diff import build_diff
from uvps.domain.drama_reader import DramaProjectReader
from uvps.domain.mapper import is_asset_id, is_version_id, map_document
from uvps.exceptions import UvpsError
from uvps.planners.engine import PlanOutcome, plan_script
from uvps.planners.ollama import LlmResult, OllamaLlmClient
from uvps.repository import UvpsRepository
from uvps.schemas.plan import Entity, UnresolvedReference, UvpsPlan
from uvps.validators.suite import VALIDATOR_VERSION, validate_plan
from uvps.compilers.engine import compile_plan, list_adapters


class PlanService:
    def __init__(
        self,
        db: Database,
        assets: AssetService,
        config: AppConfig | None = None,
        llm_client: object | None = None,
        token_store: TokenUsageStore | None = None,
        workflows: Any | None = None,
    ) -> None:
        self.repo = UvpsRepository(db)
        self.assets = assets
        self.reader = DramaProjectReader(db)
        self.config = config
        self.llm_client = llm_client
        self.token_store = token_store
        self.workflows = workflows

    def create(self, plan: UvpsPlan, *, created_by: str | None = None) -> dict[str, Any]:
        self._require_project_id(plan)
        plan.metadata.status = "draft"
        self._require_real_assets(plan)
        return self.repo.create_plan(plan, created_by=created_by)

    def save_version(
        self,
        plan_id: str,
        plan: UvpsPlan,
        *,
        created_by: str | None = None,
    ) -> dict[str, Any]:
        self._require_project_id(plan)
        plan.metadata.status = "draft"
        self._require_real_assets(plan)
        return self.repo.append_version(plan_id, plan, created_by=created_by)

    def archive(self, plan_id: str, *, created_by: str | None = None) -> dict[str, Any]:
        current = self.repo.get_plan(plan_id)
        if current["status"] == "archived":
            return current
        plan = UvpsPlan.model_validate(current["plan"])
        plan.metadata.status = "archived"
        return self.repo.append_version(plan_id, plan, created_by=created_by)

    def import_project(
        self,
        project_id: str,
        *,
        episode_id: str | None = None,
        created_by: str | None = None,
    ) -> dict[str, Any]:
        doc = self.reader.read(project_id)
        try:
            plan = map_document(doc, episode_id=episode_id)
        except ValueError as exc:
            raise UvpsError(400, "PROJECT_NOT_FOUND", str(exc)) from exc
        notes = self._detach_missing_assets(plan)
        stored = self.repo.create_plan(plan, created_by=created_by)
        stored["asset_notes"] = notes
        return stored

    def diff(self, plan_id: str, version: int | None, *, dry_run: bool) -> dict[str, Any]:
        if not dry_run:
            raise UvpsError(409, "APPLY_DISABLED", "本阶段只返回差异，不写回短剧项目")
        current = self.repo.get_plan(plan_id)
        selected = version or int(current["current_version"])
        payload = self.repo.version_payload(plan_id, selected)
        plan = UvpsPlan.model_validate(payload)
        doc = self.reader.read(plan.metadata.project_id)
        return build_diff(plan, doc)

    def _require_project_id(self, plan: UvpsPlan) -> None:
        if not plan.metadata.project_id.strip():
            raise UvpsError(400, "PROJECT_NOT_FOUND", "缺少 project_id")

    def _require_real_assets(self, plan: UvpsPlan) -> None:
        for entity in _entities(plan):
            for binding in entity.asset_bindings:
                self._require_binding(binding.asset_id, binding.asset_version_id)

    def _require_binding(self, asset_id: str, asset_version_id: str | None) -> None:
        if not is_asset_id(asset_id):
            raise UvpsError(400, "INVALID_ASSET_REF", f"不是资产 ID: {asset_id}")
        try:
            detail = self.assets.get(asset_id)
        except AppError as exc:
            raise UvpsError(exc.status_code, exc.error_code, exc.message) from exc
        if asset_version_id is None:
            return
        if not is_version_id(asset_version_id):
            raise UvpsError(400, "INVALID_ASSET_REF", f"不是资产版本 ID: {asset_version_id}")
        found = any(item.get("version_id") == asset_version_id for item in detail.get("versions") or [])
        if not found:
            raise UvpsError(404, "ASSET_NOT_FOUND", f"资产版本不存在: {asset_version_id}")

    def _detach_missing_assets(self, plan: UvpsPlan) -> list[dict[str, str]]:
        notes: list[dict[str, str]] = []
        for entity in _entities(plan):
            kept = []
            for binding in entity.asset_bindings:
                if not is_asset_id(binding.asset_id):
                    entity.unresolved_references.append(
                        UnresolvedReference(
                            source_field="asset_bindings",
                            locator=binding.asset_id,
                            reason="not_asset_id",
                        )
                    )
                    notes.append(
                        {
                            "entity_id": entity.entity_id,
                            "locator": binding.asset_id,
                            "reason": "not_asset_id",
                        }
                    )
                    continue
                try:
                    detail = self.assets.get(binding.asset_id)
                except AppError:
                    entity.unresolved_references.append(
                        UnresolvedReference(
                            source_field="asset_bindings",
                            locator=binding.asset_id,
                            reason="asset_not_found",
                        )
                    )
                    notes.append(
                        {
                            "entity_id": entity.entity_id,
                            "locator": binding.asset_id,
                            "reason": "asset_not_found",
                        }
                    )
                    continue
                if binding.asset_version_id and not any(
                    item.get("version_id") == binding.asset_version_id
                    for item in detail.get("versions") or []
                ):
                    entity.unresolved_references.append(
                        UnresolvedReference(
                            source_field="asset_bindings",
                            locator=binding.asset_version_id,
                            reason="asset_version_not_found",
                        )
                    )
                    notes.append(
                        {
                            "entity_id": entity.entity_id,
                            "locator": binding.asset_version_id,
                            "reason": "asset_version_not_found",
                        }
                    )
                    continue
                kept.append(binding)
            entity.asset_bindings = kept
        return notes

    def generate(
        self,
        plan_id: str,
        *,
        script: str,
        source_type: str,
        episode_id: str | None,
        project_id: str | None,
        use_llm: bool,
        include_characters: bool,
        include_scenes: bool,
        include_storyboard: bool,
        operation: str,
        created_by: str | None = None,
    ) -> dict[str, Any]:
        current = self.repo.get_plan(plan_id)
        if current["status"] == "archived":
            raise UvpsError(409, "VERSION_CONFLICT", "已归档的 Plan 不能再规划")
        if project_id and project_id != current["project_id"]:
            raise UvpsError(409, "VERSION_CONFLICT", "项目与 Plan 不一致")
        text = script.strip()
        if not text and source_type == "drama_project":
            text = self._script_from_project(current["project_id"])
        if not text:
            raise UvpsError(400, "VALIDATION_FAILED", "缺少剧本正文")
        client = self._client(use_llm)
        outcome = plan_script(
            text,
            project_id=current["project_id"],
            episode_id=episode_id if episode_id is not None else current["episode_id"],
            client=client,
            use_llm=use_llm and client is not None,
            include_characters=include_characters,
            include_scenes=include_scenes,
            include_storyboard=include_storyboard,
            timeout=self.config.ollama_timeout if self.config is not None else None,
        )
        previous = current["plan"]["metadata"]
        outcome.plan.metadata.source_project_version = previous.get("source_project_version")
        if current["title"] and not outcome.plan.metadata.title:
            outcome.plan.metadata.title = current["title"]
        stored = self.save_version(plan_id, outcome.plan, created_by=created_by)
        runs = self._audit_calls(
            plan_id,
            stored["version_id"],
            operation,
            outcome,
        )
        stored["planner_mode"] = outcome.mode
        stored["llm_runs"] = runs
        stored["validation"] = stored["plan"].get("validation") or {}
        return stored

    def repair(self, plan_id: str, *, version: int | None, created_by: str | None = None) -> dict[str, Any]:
        current = self.repo.get_plan(plan_id)
        selected = version or int(current["current_version"])
        payload = self.repo.version_payload(plan_id, selected)
        script = str((payload.get("extensions") or {}).get("planner_source") or "").strip()
        return self.generate(
            plan_id,
            script=script,
            source_type="text",
            episode_id=(payload.get("metadata") or {}).get("episode_id"),
            project_id=None,
            use_llm=True,
            include_characters=True,
            include_scenes=True,
            include_storyboard=True,
            operation="repair",
            created_by=created_by,
        )

    def list_runs(self, plan_id: str) -> list[dict[str, Any]]:
        return self.repo.list_llm_runs(plan_id)

    def validate(
        self,
        plan_id: str,
        *,
        version: int | None = None,
        workflow_id: str | None = None,
        workflow_version: str | None = None,
    ) -> dict[str, Any]:
        current = self.repo.get_plan(plan_id)
        selected = version or int(current["current_version"])
        payload = self.repo.version_payload(plan_id, selected)
        try:
            plan = UvpsPlan.model_validate(payload)
        except Exception as exc:
            report = {
                "status": "failed",
                "summary": {"errors": 1, "warnings": 0},
                "issues": [
                    {
                        "code": "SCHEMA_INVALID",
                        "severity": "error",
                        "path": "plan",
                        "message": f"Plan 结构无法读取: {exc}",
                    }
                ],
                "validator_version": VALIDATOR_VERSION,
            }
        else:
            report = validate_plan(
                plan,
                assets=self.assets,
                workflows=self.workflows,
                workflow_id=workflow_id,
                workflow_version=workflow_version,
            )
        validation_id = self.repo.add_validation(
            plan_id=plan_id,
            plan_version=selected,
            status=report["status"],
            result=report,
            validator_version=VALIDATOR_VERSION,
        )
        if current["status"] != "archived":
            self.repo.set_plan_status(plan_id, "validated" if report["status"] == "passed" else "draft")
        report["validation_id"] = validation_id
        report["plan_id"] = plan_id
        report["plan_version"] = selected
        return report

    def list_validations(self, plan_id: str) -> list[dict[str, Any]]:
        self.repo.get_plan(plan_id)
        return [_public_validation(row) for row in self.repo.list_validations(plan_id)]

    def get_validation(self, validation_id: str) -> dict[str, Any]:
        return _public_validation(self.repo.get_validation(validation_id))

    def compile(
        self,
        plan_id: str,
        *,
        version: int | None = None,
        adapter_id: str = "minimax_h3_ref2vid",
        workflow_id: str | None = None,
        workflow_version: str | None = None,
    ) -> dict[str, Any]:
        current = self.repo.get_plan(plan_id)
        selected = version or int(current["current_version"])
        stored = self.repo.get_version(plan_id, selected)
        plan = UvpsPlan.model_validate(stored["plan"])
        report = compile_plan(
            plan,
            assets=self.assets,
            workflows=self.workflows,
            adapter_id=adapter_id,
            workflow_id=workflow_id,
            workflow_version=workflow_version,
        )
        compile_id = self.repo.add_compile(
            plan_id=plan_id,
            version_id=stored["version_id"],
            adapter_id=report["adapter_id"],
            output=report,
            status=report["status"],
            workflow_id=report["workflow_id"],
            workflow_version=report.get("workflow_version"),
        )
        return _public_compile(self.repo.get_compile(compile_id))

    def list_compiles(self, plan_id: str) -> list[dict[str, Any]]:
        return [_public_compile(row) for row in self.repo.list_compiles(plan_id)]

    def get_compile(self, compile_id: str) -> dict[str, Any]:
        return _public_compile(self.repo.get_compile(compile_id))

    def list_adapter_catalog(self) -> list[dict[str, Any]]:
        return list_adapters()

    def _client(self, use_llm: bool) -> object | None:
        if not use_llm:
            return None
        if self.llm_client is not None:
            return self.llm_client
        if self.config is None:
            return None
        return OllamaLlmClient(self.config)

    def _script_from_project(self, project_id: str) -> str:
        doc = self.reader.read(project_id)
        project = doc.get("project") or {}
        lines: list[str] = []
        for key in ("intro", "synopsis"):
            if project.get(key):
                lines.append(str(project[key]))
        for segment in project.get("segments") or []:
            if not isinstance(segment, dict):
                continue
            scene = segment.get("scene") or segment.get("name") or ""
            if scene:
                lines.append(f"场景：{scene}")
            if segment.get("plot"):
                lines.append(str(segment["plot"]))
        for shot in project.get("shots") or []:
            if not isinstance(shot, dict):
                continue
            lines.append(
                f"镜头 {shot.get('no') or shot.get('id')}｜{shot.get('t0', 0)}-{shot.get('t1', 0)}秒"
                f"｜{shot.get('size') or ''}｜{shot.get('camera') or ''}"
            )
            if shot.get("desc"):
                lines.append(f"描述：{shot['desc']}")
            if shot.get("action"):
                lines.append(f"动作：{shot['action']}")
            if shot.get("dialogue"):
                lines.append(f"对白：{shot['dialogue']}")
            if shot.get("speaker"):
                lines.append(f"说话人：{shot['speaker']}")
        for character in project.get("characters") or []:
            if isinstance(character, dict) and character.get("name"):
                lines.append(f"人物：{character['name']}")
        return "\n".join(lines).strip()

    def _audit_calls(
        self,
        plan_id: str,
        version_id: str,
        operation: str,
        outcome: PlanOutcome,
    ) -> list[dict[str, Any]]:
        runs: list[dict[str, Any]] = []
        if not outcome.calls:
            run_id = self.repo.add_llm_run(
                plan_id=plan_id,
                version_id=version_id,
                operation=operation,
                status="degraded",
                model=None,
                prompt_tokens=None,
                completion_tokens=None,
                tokens_known=0,
                token_record_status="unknown",
                error_message="LLM 未调用，已使用确定性解析",
            )
            runs.append({"run_id": run_id, "status": "degraded"})
            return runs
        accepted = outcome.mode == "llm"
        for index, call in enumerate(outcome.calls):
            is_last = index == len(outcome.calls) - 1
            status = "succeeded" if accepted and is_last and call.ok else "failed"
            runs.append(
                self._audit_one(
                    plan_id,
                    version_id,
                    operation,
                    call,
                    status=status,
                )
            )
        return runs

    def _audit_one(
        self,
        plan_id: str,
        version_id: str,
        operation: str,
        call: LlmResult,
        *,
        status: str,
    ) -> dict[str, Any]:
        from uvps.repository import new_id

        run_id = new_id("RUN")
        token_status = "unknown"
        if call.tokens_known and self.token_store is not None:
            self.token_store.record(
                model=call.model or "unknown",
                source="uvps_plan",
                session_id=run_id,
                round_index=call.attempt,
                prompt_tokens=int(call.prompt_tokens or 0),
                output_tokens=int(call.completion_tokens or 0),
                total_ms=float(call.duration_ms),
            )
            token_status = "recorded" if _token_row_exists(self.token_store, run_id) else "token_record_failed"
        elif call.tokens_known:
            token_status = "no_store"
        self.repo.add_llm_run(
            run_id=run_id,
            plan_id=plan_id,
            version_id=version_id,
            operation=operation,
            status=status,
            model=call.model or None,
            prompt_tokens=call.prompt_tokens if call.tokens_known else None,
            completion_tokens=call.completion_tokens if call.tokens_known else None,
            tokens_known=1 if call.tokens_known else 0,
            token_record_status=token_status,
            duration_ms=call.duration_ms,
            error_message=(call.error or "")[:500] or None,
        )
        return {
            "run_id": run_id,
            "status": status,
            "token_record_status": token_status,
            "prompt_tokens": call.prompt_tokens,
            "completion_tokens": call.completion_tokens,
        }


def _token_row_exists(store: TokenUsageStore, run_id: str) -> bool:
    with store._connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM token_usage WHERE session_id = ? AND source = 'uvps_plan'",
            (run_id,),
        ).fetchone()
    return row is not None


def _public_compile(row: dict[str, Any]) -> dict[str, Any]:
    result = json.loads(row["output_json"]) if isinstance(row.get("output_json"), str) else {}
    return {
        "compile_id": row["compile_id"],
        "plan_id": row["plan_id"],
        "version_id": row["version_id"],
        "adapter_id": row["adapter_id"],
        "workflow_id": row.get("workflow_id"),
        "workflow_version": row.get("workflow_version"),
        "status": row["status"],
        "output_hash": row.get("output_hash"),
        "submittable": bool(result.get("submittable")),
        "summary": result.get("summary") or {},
        "issues": result.get("issues") or [],
        "references": result.get("references") or [],
        "prompt": result.get("prompt") or {},
        "parameters": result.get("parameters") or {},
        "ref_images": result.get("ref_images") or [],
        "created_at": row["created_at"],
    }


def _public_validation(row: dict[str, Any]) -> dict[str, Any]:
    result = json.loads(row["result_json"]) if isinstance(row.get("result_json"), str) else {}
    return {
        "validation_id": row["validation_id"],
        "plan_id": row["plan_id"],
        "plan_version": row["plan_version"],
        "status": row["status"],
        "summary": result.get("summary") or {},
        "issues": result.get("issues") or [],
        "validator_version": row.get("validator_version"),
        "created_at": row["created_at"],
    }


def _entities(plan: UvpsPlan) -> list[Entity]:
    return plan.entities.characters + plan.entities.scenes + plan.entities.props
