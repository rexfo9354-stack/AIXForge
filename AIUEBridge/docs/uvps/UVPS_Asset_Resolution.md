# UVPS Asset Resolution (P0)

> Status: **P0 read-only verification — awaiting human review**. No asset data or code changed.

## 1. Runtime Storage Layout

- Asset DB: `Saved/AIUEBridgeData/database/aiuebridge.db`, tables `assets`, `asset_versions`, `asset_tags`, `asset_texture_categories`.
- Library root: `Saved/AIUEBridgeData/assets/library` (exists, confirmed).
- Canonical version path pattern: `assets/library/{asset_id}/v{version}/{filename}` (confirmed by `AssetService._library_file` and probe).

## 2. AssetService Evidence

Source: `mcp_server/assets/service.py`

| Method | Behavior | Evidence |
|---|---|---|
| `_detail()` | Returns asset + all versions + current_version_id | `assets/service.py:132-163` |
| `preview_file()` | Resolves **current** version only; maps format to media type; uses `_library_file` | `assets/service.py:186-200` |
| `current_import_file()` | Resolves **current** version only; tolerates legacy stored_path; returns `(Path, current_version)` | `assets/service.py:202-224` |
| `_library_file()` | Prefers canonical `library_root/asset_id/v{version}/name`; falls back to recorded absolute path inside library; else 404 | `assets/service.py:227-241` |
| `list_assets()` | Filters by review_status/task_id/type/tag/category/query; project_codes filter uses task `enterprise_project_code` subquery | `assets/service.py:462-520` |

## 3. Read-Only Probe

Probe: `D:\UE_Temp\opencode\p0_asset_probe.py` against recent asset versions.

Observed:
```text
VIDEO A-8E9ABBF738 v2 exists=True sha_ok=True name=MiniMax_H3_REF_00003_.mp4
VIDEO A-3C13564768 v2 exists=True sha_ok=True name=MiniMax_H3_REF_00002_.mp4
VIDEO A-19EB011C09 v3 exists=True sha_ok=True name=MiniMax_H3_REF_00001_.mp4
IMAGE A-0F8989F5D5 v1 exists=True sha_ok=True name=AIUEBridge_BgReplaceMulti_00004_.png
IMAGE A-3476B7000F v1 exists=True sha_ok=True name=AIUEBridge_BgReplaceMulti_00002_.png
IMAGE A-26E3CD4D10 v1 exists=True sha_ok=True name=AIUEBridge_BgReplaceMulti_00001_.png
IMAGE A-89B4EE18D9 v2 exists=True sha_ok=True name=AIUEBridge_BgReplace_00001_.png
MODEL A-8729DD7F10 v1 exists=True sha_ok=True name=ComfyUI_00036.glb

library root exists: True
```

Conclusion: sampled stored files exist at canonical library paths and SHA256 matches `asset_versions.sha256`.

## 4. API Surface

Source: `mcp_server/api/v1/assets.py`

- `GET /assets` - list with filters; passes enterprise project scope.
- `POST /assets/import` - import bytes.
- `GET /assets/{asset_id}` - detail, guarded by project visibility.
- `GET /assets/{asset_id}/preview` - current version preview.
- `GET /assets/{asset_id}/thumbnail` - thumbnail.
- `GET /assets/{asset_id}/versions` - version metadata list.
- `GET /assets/{asset_id}/versions/compare` - compare two versions.
- `POST /assets/{asset_id}/versions` - add version.
- review/tag/delete/ue-import endpoints present.

**Gap:** no endpoint to download/resolve a **specific** version by version id/number. `preview_file` and `current_import_file` only use `current_version_id`.

## 5. UVPS Implications

| UVPS need | Current capability | Gap / decision |
|---|---|---|
| Immutable reference image/file by asset version | Version rows exist; canonical path+sha256 verifiable | No public specific-version file API. P1 needs read-only `get_version_file`/`resolve_version` or equivalent. |
| Reference image provenance | `asset_versions` has sha256, stored_path, task_id, metadata | Need contract to expose stable version locator for UVPS compilation. |
| Enterprise project isolation | Assets filtered through task project code | Tasks have no project_code populated; isolation inert. |
| Path safety | `_library_file` uses `ensure_within` for recorded fallback | Good; maintain same invariant for any new version accessor. |

## 6. Decision Gate

- **G5 (blocker for immutable UVPS asset refs):** define and implement read-only specific-version resolution before P4 compiler/runtime binds reference images by version.
- **G4 interaction:** project-scoped UVPS asset selection depends on task/project assignment being real.