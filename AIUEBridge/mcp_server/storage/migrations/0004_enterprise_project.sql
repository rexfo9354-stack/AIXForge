-- 企业项目隔离标记。只增加列，不回写已有任务状态。
-- NULL 表示本机闭环产生的任务，不属于某个外部企业项目。

ALTER TABLE tasks ADD COLUMN enterprise_project_code TEXT;

CREATE INDEX IF NOT EXISTS ix_tasks_enterprise_project
    ON tasks(enterprise_project_code);
