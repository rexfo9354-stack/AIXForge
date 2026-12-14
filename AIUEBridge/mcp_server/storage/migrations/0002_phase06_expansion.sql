-- AIUEBridge v1 PHASE 06 扩展
-- 原则：只增不改；不改动既有表结构语义，仅追加列与新表。

-- ------------------------------------------------------------------ workflows
-- 工作流注册元数据补全：依赖、测试输入、预期输出（均存 JSON 文本）。
ALTER TABLE workflows ADD COLUMN dependencies_json TEXT;
ALTER TABLE workflows ADD COLUMN test_input_json TEXT;
ALTER TABLE workflows ADD COLUMN expected_output_json TEXT;
ALTER TABLE workflows ADD COLUMN max_batch INTEGER NOT NULL DEFAULT 4;

-- ------------------------------------------------------------------ 资产标签
-- 标签独立成表，便于按标签检索；删除资产时标签保留（历史可追溯）。
CREATE TABLE IF NOT EXISTS asset_tags (
    asset_id TEXT NOT NULL,
    tag TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (asset_id, tag),
    FOREIGN KEY(asset_id) REFERENCES assets(id)
);

CREATE INDEX IF NOT EXISTS ix_asset_tags_tag ON asset_tags(tag);

-- ------------------------------------------------------------------ 批量生成
-- 受限批量：一批最多 max_tasks 个任务，任务通过 task_id 关联。
CREATE TABLE IF NOT EXISTS task_batches (
    id TEXT PRIMARY KEY,
    workflow_id TEXT,
    plan_template TEXT,
    base_parameters_json TEXT,
    requested_count INTEGER NOT NULL,
    max_tasks INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'CREATED',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS task_batch_items (
    batch_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    item_index INTEGER NOT NULL,
    seed INTEGER,
    created_at TEXT NOT NULL,
    PRIMARY KEY (batch_id, item_index),
    UNIQUE(task_id),
    FOREIGN KEY(batch_id) REFERENCES task_batches(id)
);

CREATE INDEX IF NOT EXISTS ix_task_batch_items_batch ON task_batch_items(batch_id);
