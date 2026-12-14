# UVPS Baseline Test Report (P0)

> Status: **P0 read-only verification — awaiting human review**. No product code/DB/migrations changed.

## 1. Test Execution

- Command: `cd D:\软件\AIUEBridge_SingleWorkstation\AIUEBridge\AIUEBridge\mcp_server; python -m pytest -q`
- Date: 2026-11-30
- Result: **236 passed, 1 warning in 88.57s (0:01:28)**
- Warning: `C:\Users\Admin\AppData\Local\Programs\Python\Python312\Lib\site-packages\starlette\testclient.py:40 DeprecationWarning: The anyio.abc.BlockingPortal alias is deprecated, use anyio.from_thread.BlockingPortal instead.` (external dependency warning)

Raw tail saved to `D:\UE_Temp\opencode\p0_pytest.txt`.

## 2. Environment

| Item | Value |
|---|---|
| OS | Windows (win32) |
| Python | 3.12.10 |
| Pydantic | 2.10.4 |
| FastAPI | 0.115.6 |
| SQLite | 3.49.1 |
| Repo | `D:\软件\AIUEBridge_SingleWorkstation\AIUEBridge\AIUEBridge` |
| Git root | `D:\软件\AIUEBridge_SingleWorkstation\AIUEBridge` (parent) |

## 3. Database Baseline (read-only)

Main DB: `Saved/AIUEBridgeData/database/aiuebridge.db`

| Table / metric | Count / value |
|---|---:|
| workflows | 20 (all enabled, 1 default `texture_seamless_v1 v3`) |
| tasks | 184 |
| task_steps | 461 |
| task_events | 64862 |
| assets | 196 |
| asset_versions | 219 |
| users | 0 |
| drama_projects | 1 |
| drama_scenes | 0 |
| drama_shots | 0 |
| texture_sets | 0 |
| schema_migrations | 1..10 applied |

Task status distribution: SUCCEEDED 140, FAILED 30, NEEDS_RECONCILIATION 9, CANCELLED 5.

Task enterprise project: `<NULL>` 184/184.

Asset types: TEXTURE 79, MODEL 40, VIDEO 34, AUDIO 25, IMAGE 18.

Token DB: `Saved/AIUEBridgeData/token_usage.db`, `token_usage` rows 5.

## 4. Key Workflow Checksums (DB)

| workflow_id | version | checksum | default |
|---|---:|---|---:|
| minimax_h3_ref2vid | 4 | `41591a152f0513961aca5d376e2dd63fd5e708328296ff1052379e2666aa7497` | no |
| texture_seamless_v1 | 3 | `f25c98d29fd42f33504cd13a73940d2d46b7bbd830590ea0391daed9490c0679` | yes |
| img23d_trellis2_multi | 11 | `475b0933f47e0f2bf3d5ccbde7ce224b66b82ff3802b4e330080a0bfd7cfced7` | no |
| img23d_trellis2_multi_v12_candidate | 1 | `94edc87f7dde7f90a032686bb2316c0bb12029ef90186bc7515d7795e7e7747d` | no |
| img23d_pixal3d_mv_v1 | 1 | `65fefa6d935b7ad7ef4db910b0e092747d48c6111af4b24fcfadf8dac4a88b63` | no |

## 5. P0 Probes Executed (Read-Only)

| Probe | Purpose | Result |
|---|---|---|
| `D:\UE_Temp\opencode\p0_baseline.py` | protected checksums + DB counts | captured; no DB writes |
| `D:\UE_Temp\opencode\p0_ref2vid_prompt.py` | v4 multi_image binding | **confirmed defect**: `node114 image: {'image':'example.png'}` when `ref_images=['refA.png','refB.png']` |
| `D:\UE_Temp\opencode\p0_probe.py` | v4 DB schema + DB schema tables/indexes + token_usage schema | captured |
| `D:\UE_Temp\opencode\p0_asset_probe.py` | canonical asset version path/SHA | 8 sampled assets exist and SHA256 match |

## 6. Repo Safety Note

- Git status at parent repo shows extensive staged renames/untracked files unrelated to P0. **No git add/reset/clean performed.**
- P0 docs were written only under `AIUEBridge/docs/uvps/`.

## 7. P0 Conclusion

- Baseline tests are green (236 passed, 1 warning).
- P0 documentation deliverables are complete.
- **Do not proceed to P1** until human review signs off and decision gates G1-G7 are resolved/accepted.