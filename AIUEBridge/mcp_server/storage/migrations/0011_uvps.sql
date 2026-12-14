-- UVPS 创作规划（P1）。不改 0001–0010。
-- Plan 版本是不可变快照；绑定、校验、编译、任务关联和 LLM 记录都挂在版本上。
-- 不复制短剧角色/场景/道具，也不复制资产文件。asset_id 只引用 Asset Service。

CREATE TABLE IF NOT EXISTS uvps_plans (
    plan_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    episode_id TEXT,
    status TEXT NOT NULL DEFAULT 'draft',
    current_version INTEGER NOT NULL DEFAULT 1,
    title TEXT,
    source_type TEXT NOT NULL DEFAULT 'manual',
    created_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_uvps_plans_project
ON uvps_plans(project_id, episode_id);

CREATE TABLE IF NOT EXISTS uvps_plan_versions (
    version_id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    spec_version TEXT NOT NULL,
    plan_json TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    created_by TEXT,
    FOREIGN KEY(plan_id) REFERENCES uvps_plans(plan_id),
    UNIQUE(plan_id, version)
);

CREATE TABLE IF NOT EXISTS uvps_validation_records (
    validation_id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL,
    plan_version INTEGER NOT NULL,
    status TEXT NOT NULL,
    result_json TEXT NOT NULL,
    validator_version TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY(plan_id) REFERENCES uvps_plans(plan_id)
);

CREATE INDEX IF NOT EXISTS idx_uvps_validation_plan
ON uvps_validation_records(plan_id, plan_version);

CREATE TABLE IF NOT EXISTS uvps_compile_records (
    compile_id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL,
    version_id TEXT NOT NULL,
    adapter_id TEXT NOT NULL,
    workflow_id TEXT,
    workflow_version TEXT,
    output_json TEXT NOT NULL,
    output_hash TEXT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(plan_id) REFERENCES uvps_plans(plan_id),
    FOREIGN KEY(version_id) REFERENCES uvps_plan_versions(version_id)
);

CREATE TABLE IF NOT EXISTS uvps_asset_bindings (
    binding_id TEXT PRIMARY KEY,
    version_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    business_ref TEXT,
    asset_id TEXT NOT NULL,
    asset_version_id TEXT,
    asset_role TEXT NOT NULL,
    binding_order INTEGER NOT NULL,
    is_primary INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY(version_id) REFERENCES uvps_plan_versions(version_id)
);

CREATE INDEX IF NOT EXISTS idx_uvps_asset_bindings_asset
ON uvps_asset_bindings(asset_id);

CREATE INDEX IF NOT EXISTS idx_uvps_asset_bindings_version
ON uvps_asset_bindings(version_id, binding_order);

CREATE TABLE IF NOT EXISTS uvps_task_links (
    link_id TEXT PRIMARY KEY,
    version_id TEXT NOT NULL,
    compile_id TEXT,
    shot_id TEXT,
    task_id TEXT NOT NULL,
    media_type TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(version_id) REFERENCES uvps_plan_versions(version_id)
);

CREATE INDEX IF NOT EXISTS idx_uvps_task_links_task
ON uvps_task_links(task_id);

CREATE INDEX IF NOT EXISTS idx_uvps_task_links_shot
ON uvps_task_links(shot_id);

CREATE TABLE IF NOT EXISTS uvps_llm_runs (
    run_id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL,
    version_id TEXT,
    operation TEXT NOT NULL,
    model TEXT,
    status TEXT NOT NULL,
    prompt_tokens INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0,
    error_message TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY(plan_id) REFERENCES uvps_plans(plan_id)
);

CREATE INDEX IF NOT EXISTS idx_uvps_llm_runs_plan
ON uvps_llm_runs(plan_id, created_at);
