-- 第一阶段补齐：重试到期时间持久化、外部副作用幂等令牌、补偿标记。
-- 仅新增列与索引，不改动现有列；旧数据默认值为 NULL/0，由启动恢复与维护循环兜底。

ALTER TABLE task_steps ADD COLUMN retry_due_at TEXT;
ALTER TABLE task_steps ADD COLUMN external_token TEXT;
ALTER TABLE task_steps ADD COLUMN compensated INTEGER NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS ix_task_steps_retry_due ON task_steps(status, retry_due_at);
CREATE INDEX IF NOT EXISTS ix_task_steps_external_token ON task_steps(external_token);
