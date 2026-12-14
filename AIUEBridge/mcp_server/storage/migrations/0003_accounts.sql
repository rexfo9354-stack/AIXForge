-- 本地账号与会话。只增不改。
-- password_hash 为 PBKDF2 摘要；auth_sessions 只存令牌的 SHA-256。

CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL,
    disabled INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS auth_sessions (
    token_hash TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    expires_at REAL NOT NULL,
    created_at REAL NOT NULL,
    FOREIGN KEY(username) REFERENCES users(username)
);

CREATE INDEX IF NOT EXISTS ix_auth_sessions_user ON auth_sessions(username);
