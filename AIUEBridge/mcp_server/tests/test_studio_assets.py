"""Studio 资产浏览、来源补记与 Texture Set。"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

from assets.executor import AssetRegisterExecutor


def _png(width=1, height=1, rgba=(255, 0, 0, 255), color_type=6) -> bytes:
    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[color_type]
    pixel = bytes(rgba[:channels])
    raw = b""
    for _ in range(height):
        raw += b"\x00" + pixel * width
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def _upload(client, filename, data, **form):
    return client.post(
        "/api/v1/assets/import",
        files={"file": (filename, data, "application/octet-stream")},
        data=form,
    )


def test_studio_asset_list_detail_and_pagination(client):
    red = _upload(client, "red.png", _png(rgba=(255, 0, 0, 255)), logical_name="stone_red", asset_type="TEXTURE")
    blue = _upload(client, "blue.png", _png(rgba=(0, 0, 255, 255)), logical_name="stone_blue", asset_type="TEXTURE")
    assert red.status_code == 201
    assert blue.status_code == 201
    red_id = red.json()["asset_id"]

    client.put(f"/api/v1/assets/{red_id}/tags", json={"tags": ["ground"]})
    listed = client.get(
        "/api/v1/studio/assets",
        params={"asset_type": "TEXTURE", "tag": "ground", "query": "stone_red", "limit": 1, "offset": 0},
    )
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["total"] == 1
    assert body["items"][0]["asset_id"] == red_id
    assert body["items"][0]["preview_url"].endswith(f"/assets/{red_id}/preview")
    assert body["items"][0]["version"] == 1
    assert "ground" in body["facets"]["tags"]

    page = client.get("/api/v1/studio/assets", params={"limit": 1, "offset": 1, "asset_type": "TEXTURE"})
    assert page.json()["offset"] == 1
    assert len(page.json()["items"]) == 1

    detail = client.get(f"/api/v1/studio/assets/{red_id}")
    assert detail.status_code == 200
    provenance = detail.json()["provenance"]
    assert provenance["sha256"]
    assert provenance["format"] == "PNG"
    assert provenance["width"] == 1
    assert provenance["ue_object_path"] in (None, "")

    denied = client.post(f"/api/v1/assets/{red_id}/ue-import", json={})
    assert denied.status_code == 409
    assert denied.json()["error_code"] == "ASSET_NOT_APPROVED"


def test_studio_assets_filter_by_texture_category(client, services):
    tile = _upload(client, "tile.png", _png(rgba=(200, 80, 40, 255)), logical_name="tile_a", asset_type="TEXTURE")
    glaze = _upload(client, "glaze.png", _png(rgba=(180, 180, 190, 255)), logical_name="glaze_a", asset_type="TEXTURE")
    ground = _upload(client, "ground.png", _png(rgba=(40, 120, 40, 255)), logical_name="ground_a", asset_type="TEXTURE")
    assert tile.status_code == 201 and glaze.status_code == 201 and ground.status_code == 201
    now = "2026-11-23T10:23:00+00:00"
    with services.db.cursor() as conn:
        conn.executemany(
            "INSERT INTO asset_texture_categories (asset_id, category, updated_at) VALUES (?, ?, ?)",
            [
                (tile.json()["asset_id"], "ceramic", now),
                (glaze.json()["asset_id"], "ceramic/glazed-tiles", now),
                (ground.json()["asset_id"], "ground-terrain", now),
            ],
        )
        conn.commit()

    ceramic = client.get("/api/v1/studio/assets", params={"category": "ceramic"})
    assert ceramic.status_code == 200, ceramic.text
    ceramic_ids = {item["asset_id"] for item in ceramic.json()["items"]}
    assert tile.json()["asset_id"] in ceramic_ids
    assert glaze.json()["asset_id"] in ceramic_ids
    assert ground.json()["asset_id"] not in ceramic_ids
    assert ceramic.json()["category_counts"]["ceramic"] == 1
    assert ceramic.json()["category_counts"]["ground-terrain"] == 1

    glazed = client.get("/api/v1/studio/assets", params={"category": "ceramic/glazed-tiles"})
    assert glazed.json()["total"] == 1
    assert glazed.json()["items"][0]["category"] == "ceramic/glazed-tiles"

    detail = client.get(f"/api/v1/studio/assets/{ground.json()['asset_id']}")
    assert detail.json()["asset"]["category"] == "ground-terrain"

    denied = client.get("/api/v1/studio/assets", params={"category": "../ceramic"})
    assert denied.status_code == 400
    assert denied.json()["error_code"] == "INVALID_FILTER"


def test_register_copies_generation_metadata(client, services, tmp_path: Path):
    image = tmp_path / "out.png"
    image.write_bytes(_png())
    result = AssetRegisterExecutor(services.assets).execute(
        {
            "step_type": "asset_register",
            "step_id": "register",
            "depends_on": ["generate"],
            "input": {"asset_type": "TEXTURE", "source": "COMFYUI"},
        },
        {
            "task_id": "",
            "workflow_id": "text2img_base",
            "parameters": {"prompt": "stone floor", "seed": 7, "model": "zimage"},
            "steps": [
                {
                    "step_id": "generate",
                    "output": {
                        "workflow_id": "text2img_base",
                        "version": 3,
                        "checksum": "abc",
                        "parameters_applied": {"prompt": {"node": "6", "input": "text"}},
                        "outputs": [
                            {
                                "stored_path": str(image),
                                "filename": "out.png",
                                "prompt_id": "prompt-1",
                            }
                        ],
                    },
                }
            ],
        },
    )
    detail = client.get(f"/api/v1/studio/assets/{result['asset_id']}")
    provenance = detail.json()["provenance"]
    assert provenance["prompt"] == "stone floor"
    assert provenance["seed"] == 7
    assert provenance["model"] == "zimage"
    assert provenance["workflow_id"] == "text2img_base"
    assert provenance["workflow_version"] == 3
    assert provenance["prompt_id"] == "prompt-1"
    assert provenance["sha256"]


def test_texture_set_channels_check_and_preview(client):
    def upload(name, data):
        response = _upload(client, f"{name}.png", data, logical_name=name, asset_type="TEXTURE")
        assert response.status_code == 201, response.text
        return response.json()["asset_id"]

    base = upload("base", _png(rgba=(180, 80, 40, 255)))
    normal = upload("normal", _png(rgba=(128, 128, 255, 255)))
    rough = upload("rough", _png(rgba=(40, 40, 40, 255)))
    metal = upload("metal", _png(2, 2, (200, 200, 200, 255)))
    gray = upload("gray_normal", _png(color_type=0, rgba=(128,)))

    created = client.post("/api/v1/texture-sets", json={"name": "Stone Floor", "uv_tiling_x": 2, "uv_tiling_y": 2})
    assert created.status_code == 201, created.text
    set_id = created.json()["texture_set_id"]
    assert created.json()["channels"] == {}

    for channel, asset_id in (("BaseColor", base), ("Normal", normal), ("Roughness", rough)):
        bound = client.put(
            f"/api/v1/texture-sets/{set_id}/channels/{channel}",
            json={"asset_id": asset_id},
        )
        assert bound.status_code == 200, bound.text

    partial = client.post(f"/api/v1/texture-sets/{set_id}/check")
    assert partial.status_code == 200, partial.text
    assert partial.json()["ok"] is True
    assert any(item["channel"] == "Metallic" for item in partial.json()["warnings"])

    mismatched = client.put(
        f"/api/v1/texture-sets/{set_id}/channels/Metallic",
        json={"asset_id": metal},
    )
    assert mismatched.status_code == 200
    checked = client.post(f"/api/v1/texture-sets/{set_id}/check")
    assert checked.json()["ok"] is False
    assert any(item["code"] == "RESOLUTION_MISMATCH" for item in checked.json()["errors"])

    client.put(f"/api/v1/texture-sets/{set_id}/channels/Normal", json={"asset_id": gray})
    normal_check = client.post(f"/api/v1/texture-sets/{set_id}/check")
    assert any(item["code"] == "NORMAL_INVALID" for item in normal_check.json()["errors"])

    client.put(f"/api/v1/texture-sets/{set_id}/channels/Normal", json={"asset_id": normal})
    client.put(f"/api/v1/texture-sets/{set_id}/channels/Metallic", json={"asset_id": rough})
    detail = client.get(f"/api/v1/texture-sets/{set_id}").json()
    stored = Path(detail["channels"]["BaseColor"]["stored_path"])
    stored.write_bytes(_png(rgba=(1, 2, 3, 255)))
    hashed = client.post(f"/api/v1/texture-sets/{set_id}/check")
    assert any(item["code"] == "HASH_MISMATCH" and item["channel"] == "BaseColor" for item in hashed.json()["errors"])
    stored.unlink()
    missing = client.post(f"/api/v1/texture-sets/{set_id}/check")
    assert any(item["code"] == "FILE_MISSING" and item["channel"] == "BaseColor" for item in missing.json()["errors"])

    saved = client.put(
        f"/api/v1/texture-sets/{set_id}/preview",
        json={
            "model": "cube",
            "channel_view": "combined",
            "uv_tiling_x": 3,
            "uv_tiling_y": 4,
            "normal_strength": 1.5,
            "roughness": 0.4,
            "metallic": 0.2,
            "height_scale": 0.1,
            "rotation_x": 10,
            "rotation_y": 20,
            "light": "outdoor",
            "background": "mid",
            "quality": "low",
            "paused": True,
        },
    )
    assert saved.status_code == 200, saved.text
    again = client.get(f"/api/v1/texture-sets/{set_id}").json()
    assert again["preview"]["model"] == "cube"
    assert again["preview"]["paused"] is True
    assert again["uv_tiling_x"] == 3
    assert again["uv_tiling_y"] == 4

    page = client.get(f"/studio/texture-sets/{set_id}")
    assert page.status_code == 200
    assert "Texture Set" in page.text
    browser = client.get("/studio/assets")
    assert browser.status_code == 200
    assert "资产中心" in browser.text


def test_same_name_still_versions_not_duplicate_assets(client):
    first = _upload(client, "tile.png", _png(rgba=(9, 9, 9, 255)), logical_name="tile", asset_type="TEXTURE")
    second = _upload(client, "tile.png", _png(rgba=(8, 8, 8, 255)), logical_name="tile", asset_type="TEXTURE")
    assert first.json()["asset_id"] == second.json()["asset_id"]
    assert second.json()["version"] == 2
    listed = client.get("/api/v1/studio/assets", params={"query": "tile"})
    assert listed.json()["total"] == 1


def test_batch_review_pending_assets(client):
    ids = []
    for name in ("batch_a", "batch_b"):
        uploaded = _upload(
            client,
            f"{name}.png",
            _png(rgba=(12, 34, 56, 255)),
            logical_name=name,
            asset_type="TEXTURE",
        )
        assert uploaded.status_code == 201, uploaded.text
        ids.append(uploaded.json()["asset_id"])

    result = client.post(
        "/api/v1/assets/review/batch",
        json={
            "asset_ids": ids + [ids[0]],
            "decision": "APPROVED",
            "reason": "studio batch review",
            "reviewer": "studio-test",
        },
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["succeeded"] == 2
    assert body["failed_count"] == 0
    assert [item["asset_id"] for item in body["reviewed"]] == ids
    assert all(item["review_status"] == "APPROVED" for item in body["reviewed"])

    pending = client.get(
        "/api/v1/studio/assets",
        params={"review_status": "PENDING_REVIEW", "query": "batch_"},
    )
    assert pending.json()["total"] == 0

    again = client.post(
        "/api/v1/assets/review/batch",
        json={"asset_ids": ids, "decision": "APPROVED", "reviewer": "studio-test"},
    )
    assert again.status_code == 200, again.text
    assert again.json()["succeeded"] == 0
    assert again.json()["failed_count"] == 2
    assert all(item["error_code"] == "ALREADY_REVIEWED" for item in again.json()["failed"])


def test_studio_assets_exposes_review_controls(client):
    script = client.get("/static/studio/studio.js?v=industrial13")
    assert script.status_code == 200
    assert "data-bulk-review" in script.text
    assert 'data-review="APPROVED"' in script.text
    assert 'data-review="REJECTED"' in script.text
    assert "data-asset-select" in script.text
    assert "data-delete-asset" in script.text
    assert "data-delete-selected" in script.text
