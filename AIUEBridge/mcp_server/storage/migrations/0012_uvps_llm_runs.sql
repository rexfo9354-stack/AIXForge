-- UVPS LLM 调用审计字段。不改 token_usage 表。
-- 模型没返回 token 时，uvps_llm_runs 用 tokens_known=0 表示未知，不把未知写成 0。

ALTER TABLE uvps_llm_runs ADD COLUMN duration_ms INTEGER;
ALTER TABLE uvps_llm_runs ADD COLUMN tokens_known INTEGER NOT NULL DEFAULT 0;
ALTER TABLE uvps_llm_runs ADD COLUMN token_record_status TEXT;
