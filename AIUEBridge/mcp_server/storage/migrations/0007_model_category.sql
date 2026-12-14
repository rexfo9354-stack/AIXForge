-- 3D 资产类目。只给已登记的模型补类目，不改表结构。
-- 测试库没有这些名称时，下面的语句插入 0 行。

INSERT INTO asset_texture_categories (asset_id, category, updated_at)
SELECT id, '3d-assets', '2026-11-24T05:12:00+00:00'
FROM assets
WHERE deleted = 0
  AND asset_type = 'MODEL'
  AND logical_name IN (
      'ComfyUI_00001',
      'ComfyUI_00002',
      'ComfyUI_00003',
      'ComfyUI_00004',
      'ComfyUI_00005',
      'ComfyUI_00006',
      'ComfyUI_00007'
  )
  AND id NOT IN (SELECT asset_id FROM asset_texture_categories);
