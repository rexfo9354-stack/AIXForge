-- 贴图类目。只新增表，不改 assets / asset_tags 的既有语义。
-- category 存侧栏类目路径，例如 ceramic、ground-terrain、ceramic/glazed-tiles。

CREATE TABLE IF NOT EXISTS asset_texture_categories (
    asset_id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(asset_id) REFERENCES assets(id)
);

CREATE INDEX IF NOT EXISTS ix_asset_texture_categories_category
    ON asset_texture_categories(category);

-- 现有库里已确认的归类。测试库没有这些名称时，下面的语句插入 0 行。
INSERT INTO asset_texture_categories (asset_id, category, updated_at)
SELECT id, 'ceramic', '2026-11-23T10:23:00+00:00'
FROM assets
WHERE deleted = 0
  AND asset_type = 'TEXTURE'
  AND logical_name IN (
      'AIUEBridge_Seamless_00001_',
      'AIUEBridge_Normal_00002_',
      'AIUEBridge_Seamless_00002_',
      'AIUEBridge_00002_'
  );

INSERT INTO asset_texture_categories (asset_id, category, updated_at)
SELECT id, 'ground-terrain', '2026-11-23T10:23:00+00:00'
FROM assets
WHERE deleted = 0
  AND asset_type = 'TEXTURE'
  AND logical_name = 'AIUEBridge_00004_';

INSERT INTO asset_texture_categories (asset_id, category, updated_at)
SELECT id, 'metal', '2026-11-23T10:23:00+00:00'
FROM assets
WHERE deleted = 0
  AND asset_type = 'TEXTURE'
  AND logical_name = 'AIUEBridge_00005_';
