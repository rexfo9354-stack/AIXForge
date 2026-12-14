# UVPS P0 Interface Contract

> Status: **P0 read-only verification complete — awaiting human review before P1**  
> Scope: interface/contract verification only. No source, DB, migration, config, workflow, asset, or task-state changes were made. No real generation or ComfyUI submission was performed.

## 1. Evidence Sources

| Area | Source | Evidence |
|---|---|---|
| Task API | `mcp_server/api/v1/tasks.py`, `mcp_server/tasks/service.py`, `mcp_server/tasks/models.py` | `POST /tasks` uses `TaskCreateRequest`; `create()` returns `(task, deduplicated)`; `approve_plan()` transitions DRAFT→VALIDATING→QUEUED |
| Generate API | `mcp_server/api/v1/generate.py` | Mode→workflow map; workflow step `max_attempts=1`; asset_register `max_attempts=2`; timeout 1800s |
| Workflow registry | `mcp_server/adapters/comfyui/registry.py` | `build_prompt()` maps schema params/multi_image; unresolved template/mapping errors; multi-image modes `named`/`batch_chain`/default `_expand_multi_images` |
| Workflow service | `mcp_server/workflows/service.py`, `mcp_server/workflows/validator.py` | Workflow registration/validation, checksum, schema-driven validation |
| Asset service | `mcp_server/assets/service.py`, `mcp_server/api/v1/assets.py` | Current-version preview/import; no specific-version public API; project scoping via task project |
| ComfyUI adapter | `mcp_server/adapters/comfyui/adapter.py`, `client.py`, `executor.py` | Queue/poll/download/submit behavior; no pre-queue lock observed in P0 probe scope |
| Security | `mcp_server/security/access.py`, `mcp_server/security/enterprise.py` | Enterprise role allows only GET/HEAD/OPTIONS on `/api/v1/tasks`, `/api/v1/assets` |
| Token usage | `mcp_server/observability/token_usage.py` | SQLite table with `prompt_tokens/output_tokens NOT NULL DEFAULT 0`; `record()` swallows exceptions; singleton `_store` |
| DB baseline | `Saved/AIUEBridgeData/database/aiuebridge.db` (read-only URI) | migrations 1..10, 20 workflows, 184 tasks, 196 assets, 219 versions, 0 users, 1 drama project |

## 2. Task Contract

### 2.1 Create / Idempotency / Approval

- `TaskService.create()` (`tasks/service.py:417`) inserts task as `DRAFT` with `request_id`, `idempotency_key`, normalized steps as `PENDING`.
- If `idempotency_key` already exists, it returns existing task with `deduplicated=True` **before** auto-approve (`tasks/service.py:433-439`). **Implication**: retrying a DRAFT task with same idempotency key does not approve it.
- `auto_approve` is applied after create tx/lock exits: `if auto_approve and not high_risk: task = self.approve_plan(...)` (`tasks/service.py:503-505`). **Not atomic** with create; a DRAFT task can be observable between insert commit and approve.
- `approve_plan()` (`tasks/service.py:506`) allows DRAFT/VALIDATING; moves DRAFT→VALIDATING, validates plan/dependencies, then VALIDATING→QUEUED, sets dependency-free PENDING steps to READY. Already QUEUED/RUNNING/SUCCEEDED returns task; FAILED/CANCELLED/NEEDS_RECONCILIATION rejected.

### 2.2 Task States / Reconciliation

- Task service includes `mark_step_unknown`, `mark_needs_reconciliation`, `recover`, reconciliation registry usage (`tasks/reconciliation.py`, `tasks/idempotency.py`).
- `task_steps` has `retry_due_at`, `external_token`, `compensated` added by migration 0008.
- `ux_tasks_idempotency` unique index exists (DB probe). Migration 0008 adds retry/external token indexes; idempotency unique index is present in DB.

### 2.3 Project Scoping

- `tasks.enterprise_project_code` column exists (migration 0004), and `TaskService.list_tasks()` filters by it (`tasks/service.py:230-251`).
- **Gap**: no code path writes `tasks.enterprise_project_code`; DB baseline shows all 184 tasks `<NULL>`. Project-scoped task filtering is inert until a writer/assignment policy exists.

## 3. Workflow Contract

- Workflow registry loads schema+workflow, exposes mapping/multi_image/limits/dependencies (`registry.py:412-426`).
- `build_prompt()` deep-copies template, applies parameters through mapping or `{{token}}` replacement, handles multi_image modes, rejects unused mapped params and unresolved template tokens (`registry.py:443+`).
- Multi-image default mode (no `mode` or unknown) calls `_expand_multi_images()` which only expands `ref_images[1:]` and appends dynamic inputs; it **does not** replace `first_node` image. This is the confirmed v4 defect (see Workflow Contract doc).

## 4. Asset Contract

- `AssetService._detail()` returns versions and `current_version_id`; `preview_file()` and `current_import_file()` resolve **current** version only (`assets/service.py:186-224`).
- `_library_file()` resolves canonical `assets/library/{asset_id}/v{version}/{name}` with recorded-path fallback (`assets/service.py:227-241`).
- `list_assets()` supports project scoping through task `enterprise_project_code` subquery (`assets/service.py:462+`, observed around 500-520). Asset project visibility inherits task project code; with tasks all NULL, scoping behavior is limited.
- **Gap**: no public API/service method for a specific asset version file/content. UVPS needs immutable version references; P1 must add a read-only specific-version accessor or define an equivalent contract.

## 5. Generate/ComfyUI Contract

- `/api/v1/generate` builds a 2-step plan: workflow (`GPU_HEAVY`, `max_attempts=1`, timeout 1800) + asset_register (`CPU_IO`, `max_attempts=2`, timeout 300) (`generate.py:267-289`).
- `video_chain24` has special validation and no single workflow binding.
- ComfyUI image upload API exists (`api/v1/comfyui_routes.py`) and returns ComfyUI filename; generation path depends on workflow parameter contract.

## 6. Permission Contract

- `security/access.py:role_allows()` gives enterprise role GET/HEAD/OPTIONS only on `/api/v1/tasks` and `/api/v1/assets` (`access.py:33-45`). `/api/v1/uvps` is not included; **would be 403** for enterprise tokens until explicitly extended.
- `security/enterprise.py` validates RuoYi JWT signature/claims, exposes `scope_from_request` and `project_visible`.
- Any P1 addition of `/api/v1/uvps` access must be an explicit, reviewed, additive security change.

## 7. Token/Audit Contract

- `token_usage` table: `prompt_tokens INTEGER NOT NULL DEFAULT 0`, `output_tokens INTEGER NOT NULL DEFAULT 0`, `source TEXT NOT NULL DEFAULT 'chat'`, `session_id TEXT NOT NULL DEFAULT ''` (`observability/token_usage.py:34-46`, DB schema confirmed).
- `TokenUsageStore.record()` catches all exceptions and passes (`token_usage.py:98-100` observed pattern). Singleton `_store` with lock; no test injection hook (`token_usage.py:170-187`).
- **Gap**: Design desire "unknown => NULL" is not representable in current protected schema; representing unknown requires a schema decision/migration or sentinel convention.

## 8. P0 Decision Gates

| Gate | Status | Required before P1/P4 |
|---|---:|---|
| G1 v4 `ref_images[0]` not applied by default multi_image | **BLOCKER for P4 runtime correctness** | Decide registry fix (make default mode replace first_node) or add explicit v4 mode; add regression test; verify with real workflow semantics |
| G2 UVPS 6-field prompt vs v4 single `prompt` string | **BLOCKER for P4 compiler contract** | Define deterministic serialization/compilation target; confirm whether v4 workflow/schema changes are allowed or a new workflow version is required |
| G3 Token unknown cannot be NULL in current schema | **BLOCKER for strict P2 token audit semantics** | Approve schema change strategy or explicit sentinel/metadata convention compatible with protected table constraints |
| G4 `enterprise_project_code` never populated | **BLOCKER for enterprise-scoped UVPS isolation** | Define write path/policy for task/project assignment; update list/filter tests |
| G5 No specific asset-version read API | **BLOCKER for immutable UVPS asset refs** | Add read-only version accessor/service contract |
| G6 `/api/v1/uvps` not in enterprise allowlist | **BLOCKER for enterprise UVPS API** | Explicit reviewed change to `access.py` and tests |
| G7 Task create+auto_approve not atomic; dedup before auto_approve | **Design risk** | Confirm intended behavior for UVPS compile/submit idempotency; document or fix with tests |

## 9. Stop/Go

- **P0 report deliverables:** complete.
- **P1 implementation:** **NO-GO pending human review** and resolution/acceptance of gates above, especially G1/G2/G5/G6.
