-- AI 短剧管理系统（P1-P4 全量骨架，本次 P1 建表一次成型）。
-- 约定对齐 0005：TEXT 主键 + created_at/updated_at TEXT、外键引用 assets/tasks。
-- P1：projects / characters / character_refs / scenes / scene_refs（项目、人物、场景 CRUD）
-- P2：episodes / shots / shot_characters（分镜剧本，暂建表，代码后续接入）
-- P3：shot_versions（生成版本记录）
-- P4：audio / films / film_shots（音频与成片）

-- ── P1 项目与故事设定 ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS drama_projects (
    id TEXT PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    synopsis TEXT,
    emotion_line TEXT,
    poster_asset_id TEXT,
    status TEXT NOT NULL DEFAULT 'draft',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(poster_asset_id) REFERENCES assets(id)
);

CREATE INDEX IF NOT EXISTS ix_drama_projects_status ON drama_projects(status);
CREATE INDEX IF NOT EXISTS ix_drama_projects_updated ON drama_projects(updated_at);

-- ── P1 人物管理（角色参考图 / 服装 / 人物描述） ────────────────────
CREATE TABLE IF NOT EXISTS drama_characters (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    name TEXT NOT NULL,
    role_type TEXT,
    description TEXT,
    costume_desc TEXT,
    seed INTEGER,
    lora_name TEXT,
    lora_strength REAL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(project_id) REFERENCES drama_projects(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_drama_characters_project ON drama_characters(project_id);

-- 角色参考图挂到 assets；ref_type：reference / costume / expression
CREATE TABLE IF NOT EXISTS drama_character_refs (
    id TEXT PRIMARY KEY,
    character_id TEXT NOT NULL,
    asset_id TEXT NOT NULL,
    ref_type TEXT NOT NULL DEFAULT 'reference',
    sort INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY(character_id) REFERENCES drama_characters(id) ON DELETE CASCADE,
    FOREIGN KEY(asset_id) REFERENCES assets(id)
);

CREATE INDEX IF NOT EXISTS ix_drama_character_refs_char ON drama_character_refs(character_id, sort);

-- ── P1 场景管理（场景 / 空间位置 / 道具） ──────────────────────────
CREATE TABLE IF NOT EXISTS drama_scenes (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    location TEXT,
    props_desc TEXT,
    seed INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(project_id) REFERENCES drama_projects(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_drama_scenes_project ON drama_scenes(project_id);

-- 场景参考图挂到 assets；ref_type：env / prop
CREATE TABLE IF NOT EXISTS drama_scene_refs (
    id TEXT PRIMARY KEY,
    scene_id TEXT NOT NULL,
    asset_id TEXT NOT NULL,
    ref_type TEXT NOT NULL DEFAULT 'env',
    sort INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY(scene_id) REFERENCES drama_scenes(id) ON DELETE CASCADE,
    FOREIGN KEY(asset_id) REFERENCES assets(id)
);

CREATE INDEX IF NOT EXISTS ix_drama_scene_refs_scene ON drama_scene_refs(scene_id, sort);

-- ── P2 分集与分镜剧本（时间轴 / 镜头 / 对白 / 动作） ────────────────
CREATE TABLE IF NOT EXISTS drama_episodes (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    episode_no INTEGER NOT NULL,
    title TEXT,
    synopsis TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(project_id, episode_no),
    FOREIGN KEY(project_id) REFERENCES drama_projects(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS drama_shots (
    id TEXT PRIMARY KEY,
    episode_id TEXT NOT NULL,
    shot_no INTEGER NOT NULL,
    scene_id TEXT,
    t_start REAL NOT NULL DEFAULT 0,
    t_end REAL NOT NULL DEFAULT 8,
    camera TEXT,
    dialogue TEXT,
    action TEXT,
    prompt_pos TEXT,
    prompt_neg TEXT,
    workflow_id TEXT,
    status TEXT NOT NULL DEFAULT 'draft',
    task_id TEXT,
    video_asset_id TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(episode_id, shot_no),
    FOREIGN KEY(episode_id) REFERENCES drama_episodes(id) ON DELETE CASCADE,
    FOREIGN KEY(scene_id) REFERENCES drama_scenes(id),
    FOREIGN KEY(task_id) REFERENCES tasks(id),
    FOREIGN KEY(video_asset_id) REFERENCES assets(id)
);

CREATE INDEX IF NOT EXISTS ix_drama_shots_episode ON drama_shots(episode_id, shot_no);
CREATE INDEX IF NOT EXISTS ix_drama_shots_status ON drama_shots(status);

-- 出场角色（生成时按此打包参考图 → ref_images）
CREATE TABLE IF NOT EXISTS drama_shot_characters (
    shot_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    sort INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (shot_id, character_id),
    FOREIGN KEY(shot_id) REFERENCES drama_shots(id) ON DELETE CASCADE,
    FOREIGN KEY(character_id) REFERENCES drama_characters(id) ON DELETE CASCADE
);

-- ── P3 生成版本记录 ───────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS drama_shot_versions (
    id TEXT PRIMARY KEY,
    shot_id TEXT NOT NULL,
    version_no INTEGER NOT NULL,
    prompt_pos TEXT,
    prompt_neg TEXT,
    status TEXT NOT NULL DEFAULT 'queued',
    task_id TEXT,
    video_asset_id TEXT,
    qc_passed INTEGER,
    created_at TEXT NOT NULL,
    UNIQUE(shot_id, version_no),
    FOREIGN KEY(shot_id) REFERENCES drama_shots(id) ON DELETE CASCADE,
    FOREIGN KEY(task_id) REFERENCES tasks(id),
    FOREIGN KEY(video_asset_id) REFERENCES assets(id)
);

-- ── P4 音频管理（BGM / 环境音 / 对白 / 音效） ─────────────────────
CREATE TABLE IF NOT EXISTS drama_audio (
    id TEXT PRIMARY KEY,
    episode_id TEXT NOT NULL,
    shot_id TEXT,
    kind TEXT NOT NULL,
    asset_id TEXT,
    t_start REAL,
    t_end REAL,
    volume REAL NOT NULL DEFAULT 1.0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(episode_id) REFERENCES drama_episodes(id) ON DELETE CASCADE,
    FOREIGN KEY(shot_id) REFERENCES drama_shots(id) ON DELETE SET NULL,
    FOREIGN KEY(asset_id) REFERENCES assets(id)
);

CREATE INDEX IF NOT EXISTS ix_drama_audio_episode ON drama_audio(episode_id, t_start);

-- ── P4 成片管理（预览 / 剪辑 / 合并 / 导出） ──────────────────────
CREATE TABLE IF NOT EXISTS drama_films (
    id TEXT PRIMARY KEY,
    episode_id TEXT NOT NULL,
    version_no INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'draft',
    asset_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(episode_id, version_no),
    FOREIGN KEY(episode_id) REFERENCES drama_episodes(id) ON DELETE CASCADE,
    FOREIGN KEY(asset_id) REFERENCES assets(id)
);

-- 剪辑序列：in/out 点支持单镜裁剪后再合并
CREATE TABLE IF NOT EXISTS drama_film_shots (
    film_id TEXT NOT NULL,
    shot_id TEXT NOT NULL,
    sort INTEGER NOT NULL DEFAULT 0,
    in_point REAL NOT NULL DEFAULT 0,
    out_point REAL,
    PRIMARY KEY (film_id, shot_id),
    FOREIGN KEY(film_id) REFERENCES drama_films(id) ON DELETE CASCADE,
    FOREIGN KEY(shot_id) REFERENCES drama_shots(id) ON DELETE CASCADE
);
