-- AIUEBridge v1 初始化 schema
-- 原则：只增不改；后续版本使用新的迁移文件。

CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    session_id TEXT,
    request_text TEXT NOT NULL,
    plan_json TEXT,
    workflow_id TEXT,
    parameters_json TEXT,
    ue_target_json TEXT,
    approval_json TEXT,
    status TEXT NOT NULL,
    error_code TEXT,
    error_message TEXT,
    request_id TEXT,
    idempotency_key TEXT,
    parent_task_id TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_tasks_idempotency
    ON tasks(idempotency_key)
    WHERE idempotency_key IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS ix_tasks_created ON tasks(created_at);

CREATE TABLE IF NOT EXISTS task_steps (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    step_index INTEGER NOT NULL,
    step_type TEXT NOT NULL,
    depends_on_json TEXT,
    input_json TEXT,
    output_json TEXT,
    status TEXT NOT NULL,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    idempotency_key TEXT,
    resource_class TEXT NOT NULL,
    timeout_seconds REAL NOT NULL DEFAULT 600,
    error_code TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    UNIQUE(task_id, step_index),
    FOREIGN KEY(task_id) REFERENCES tasks(id)
);

CREATE INDEX IF NOT EXISTS ix_task_steps_task ON task_steps(task_id);
CREATE INDEX IF NOT EXISTS ix_task_steps_status ON task_steps(status);

CREATE TABLE IF NOT EXISTS task_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    step_id TEXT,
    event_type TEXT NOT NULL,
    level TEXT NOT NULL DEFAULT 'INFO',
    message TEXT,
    details_json TEXT,
    request_id TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY(task_id) REFERENCES tasks(id)
);

CREATE INDEX IF NOT EXISTS ix_task_events_task ON task_events(task_id, id);

CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    logical_name TEXT NOT NULL,
    asset_type TEXT NOT NULL,
    current_version_id TEXT,
    ue_object_path TEXT,
    review_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW',
    task_id TEXT,
    source TEXT,
    metadata_json TEXT,
    deleted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(logical_name, asset_type)
);

CREATE INDEX IF NOT EXISTS ix_assets_review ON assets(review_status);
CREATE INDEX IF NOT EXISTS ix_assets_task ON assets(task_id);

CREATE TABLE IF NOT EXISTS asset_versions (
    id TEXT PRIMARY KEY,
    asset_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    task_id TEXT,
    source_path TEXT,
    stored_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    format TEXT,
    width INTEGER,
    height INTEGER,
    metadata_json TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(asset_id, version),
    FOREIGN KEY(asset_id) REFERENCES assets(id)
);

CREATE INDEX IF NOT EXISTS ix_asset_versions_asset ON asset_versions(asset_id, version);
CREATE INDEX IF NOT EXISTS ix_asset_versions_sha ON asset_versions(sha256);

CREATE TABLE IF NOT EXISTS workflows (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    version INTEGER NOT NULL,
    workflow_file TEXT NOT NULL,
    schema_json TEXT,
    resource_class TEXT NOT NULL DEFAULT 'GPU_HEAVY',
    checksum TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    is_default INTEGER NOT NULL DEFAULT 0,
    validation_json TEXT,
    validated_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_workflows_enabled ON workflows(enabled);
CREATE UNIQUE INDEX IF NOT EXISTS ux_workflows_default
    ON workflows(is_default)
    WHERE is_default = 1;
