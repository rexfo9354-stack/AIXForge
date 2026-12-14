# UVPS Task Idempotency (P0)

> Status: **P0 read-only verification — awaiting human review**. No task data or code changed.

## 1. Data Model / Index Evidence

- DB has `ux_tasks_idempotency` index on tasks (DB probe tables/indexes).
- `task_steps` includes `retry_due_at TEXT`, `external_token TEXT`, `compensated INTEGER NOT NULL DEFAULT 0` (migration `0008_execution_hardening.sql`).
- Migration 0008 also adds `ix_task_steps_retry_due` and `ix_task_steps_external_token`.
- `tasks.idempotency_key` is selected/returned by TaskService (`tasks/service.py:68,97,378,396,409,462,476`).

## 2. Create / Dedup Behavior

Source: `mcp_server/tasks/service.py:417-505`

1. `create()` acquires lock + tx, generates `task_id`, normalizes approval payload.
2. If `req.idempotency_key` is set, it queries `SELECT * FROM tasks WHERE idempotency_key = ?`; if found, returns `_get_task_in_conn(existing)` with `deduplicated=True` and **does not auto-approve**.
3. For new task: validates workflow, resolves plan template/steps, inserts task row with `status='DRAFT'`, inserts steps as `PENDING`, appends `TASK_CREATED`, commits tx.
4. After tx/lock exit, if `auto_approve and not high_risk`, calls `self.approve_plan(task_id, request_id=request_id)`.

**Implications (G7):**
- Create + auto-approve is **not atomic**. A DRAFT task can be observed before approval.
- A retried create with same idempotency key deduplicates to the existing task regardless of its status; it will not trigger approval side effects. This is safe against duplicate submission but can surprise callers expecting "create-or-ensure-approved".
- UVPS compile/submit flows must define whether idempotency key means "same task record", "same approved execution", or "same logical compile request".

## 3. Approve Behavior

Source: `mcp_server/tasks/service.py:506-560+`

- QUEUED/RUNNING/SUCCEEDED: returns task.
- FAILED/CANCELLED/NEEDS_RECONCILIATION: rejects `409 INVALID_STATE`.
- DRAFT: transitions to VALIDATING, appends `PLAN_VALIDATING`, validates dependencies, transitions VALIDATING->QUEUED, sets dependency-free PENDING steps to READY.
- Approval is its own lock+tx.

## 4. Reconciliation / Unknown Outcome

- `TaskService` has `mark_step_unknown()` (`~949`), `mark_needs_reconciliation()` (`~1017`), `recover()` (`~1339`), `find_succeeded_by_idempotency()` (`~1079`).
- `tasks/idempotency.py` provides token extraction/splitting helpers (`extract_external_token`, `split_token`, `token_for`, `due_at`, `retry_delay`) with `external_token` naming convention `kind:value`.
- `tasks/reconciliation.py` defines `ReconciliationRegistry`, `ReconciliationResult`, `UnrealOperationReconciler`, `ComfyUIHistoryReconciler`; it confirms external side effects via UE operation status and ComfyUI history, can re-stage ComfyUI outputs when `staging_root` is configured.

## 5. Scheduler / Execution Notes Relevant to Idempotency

- Generate route sets workflow step `max_attempts=1` to avoid duplicate ComfyUI submissions on unknown result (`generate.py:277-278`).
- ComfyUI queue preflight is through `ComfyUIClient.queue()`; P0 found no explicit lock preventing concurrent queue checks (per checkpoint probe scope). P1/P5 must account for this in submit idempotency.

## 6. UVPS Decision Gates

| Gate | Risk | Recommendation |
|---|---|---|
| G7a Dedup-before-auto_approve | Client retries may get DRAFT dedup without approval | Define UVPS idempotency semantics explicitly; consider "ensure approved" endpoint/behavior or document contract. |
| G7b Non-atomic create+approve | Crash/window between DRAFT insert and approve | Accept with documented recovery, or wrap in single tx/state transition for UVPS submission path. |
| G7c External side-effect idempotency | ComfyUI submission/asset registration may be retried | Use existing `external_token`/reconciliation pattern; ensure UVPS compile/submit steps record tokens. |
| G7d Project code not written | Idempotent tasks may be invisible/unscoped incorrectly for enterprise | Resolve G4 before enterprise UVPS rollout.