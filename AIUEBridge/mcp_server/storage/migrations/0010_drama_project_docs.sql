-- 短剧项目文档存储：整包项目数据（工程、角色、场景、道具、分镜、任务、音频、成片）
-- 读取链路第一阶段：前端按项目 id 拉取整包 JSON；后续编辑以 PUT 覆盖并递增 version。
CREATE TABLE IF NOT EXISTS drama_project_docs (
    project_id TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_drama_project_docs_updated ON drama_project_docs(updated_at);
