-- Studio 资产中心：Texture Set 与 PBR 预览配置。
-- 只新增表。不改 assets / asset_versions / workflows 的既有语义。

CREATE TABLE IF NOT EXISTS texture_sets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    project_code TEXT,
    resolution_w INTEGER,
    resolution_h INTEGER,
    texture_format TEXT,
    uv_tiling_x REAL NOT NULL DEFAULT 1,
    uv_tiling_y REAL NOT NULL DEFAULT 1,
    workflow_id TEXT,
    workflow_version INTEGER,
    task_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_texture_sets_project ON texture_sets(project_code);
CREATE INDEX IF NOT EXISTS ix_texture_sets_task ON texture_sets(task_id);
CREATE INDEX IF NOT EXISTS ix_texture_sets_updated ON texture_sets(updated_at);

CREATE TABLE IF NOT EXISTS texture_set_channels (
    texture_set_id TEXT NOT NULL,
    channel TEXT NOT NULL,
    asset_id TEXT NOT NULL,
    asset_version_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (texture_set_id, channel),
    FOREIGN KEY(texture_set_id) REFERENCES texture_sets(id),
    FOREIGN KEY(asset_id) REFERENCES assets(id),
    FOREIGN KEY(asset_version_id) REFERENCES asset_versions(id)
);

CREATE INDEX IF NOT EXISTS ix_texture_set_channels_asset ON texture_set_channels(asset_id);

CREATE TABLE IF NOT EXISTS texture_set_previews (
    texture_set_id TEXT PRIMARY KEY,
    config_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(texture_set_id) REFERENCES texture_sets(id)
);
