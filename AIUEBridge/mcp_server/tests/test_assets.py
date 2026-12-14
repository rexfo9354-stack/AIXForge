"""资产 API：导入、校验、版本、审核与软删除。"""

from __future__ import annotations

import struct
import zlib

from fastapi.testclient import TestClient

from adapters.unreal.client import UnrealUnavailable
from web_app import create_app


def _png(rgba=(255, 0, 0, 255)) -> bytes:
    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    raw = b"\x00" + bytes(rgba)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def _upload(client, filename: str, data: bytes, **form):
    return client.post(
        "/api/v1/assets/import",
        files={"file": (filename, data, "application/octet-stream")},
        data=form,
    )


def test_asset_import_review_versions(client, services, monkeypatch):
    response = _upload(
        client,
        "rock.png",
        _png((255, 0, 0, 255)),
        asset_type="TEXTURE",
        logical_name="rock",
    )
    assert response.status_code == 201, response.text
    asset = response.json()
    assert asset["format"] == "PNG"
    assert asset["width"] == 1 and asset["height"] == 1
    assert asset["review_status"] == "PENDING_REVIEW"
    assert asset["lifecycle_stage"] == "REGISTERED"
    assert asset["version"] == 1
    assert len(asset["sha256"]) == 64
    asset_id = asset["asset_id"]

    duplicate = _upload(
        client,
        "rock.png",
        _png((255, 0, 0, 255)),
        asset_type="TEXTURE",
        logical_name="rock",
    )
    assert duplicate.status_code == 201
    assert duplicate.json()["duplicate"] is True
    assert duplicate.json()["version"] == 1

    listed = client.get("/api/v1/assets", params={"review_status": "PENDING_REVIEW"})
    assert listed.status_code == 200
    assert listed.json()["total"] >= 1

    reviewed = client.post(
        f"/api/v1/assets/{asset_id}/review",
        json={"decision": "APPROVED", "reason": "合格"},
    )
    assert reviewed.status_code == 200
    assert reviewed.json()["review_status"] == "APPROVED"
    assert reviewed.json()["lifecycle_stage"] == "APPROVED"

    again = client.post(
        f"/api/v1/assets/{asset_id}/review", json={"decision": "REJECTED"}
    )
    assert again.status_code == 409
    assert again.json()["error_code"] == "ALREADY_REVIEWED"

    monkeypatch.setattr(services, "ue", None)
    ue_import = client.post(f"/api/v1/assets/{asset_id}/ue-import", json={})
    assert ue_import.status_code == 503
    assert ue_import.json()["error_code"] == "NOT_CONFIGURED"

    response = _upload(
        client,
        "rock.png",
        _png((0, 255, 0, 255)),
        asset_type="TEXTURE",
        logical_name="rock",
    )
    assert response.status_code == 201
    updated = response.json()
    assert updated["version"] == 2
    assert updated["review_status"] == "PENDING_REVIEW"

    versions = client.get(f"/api/v1/assets/{asset_id}/versions")
    assert versions.status_code == 200
    assert versions.json()["total"] == 2
    for item in versions.json()["items"]:
        assert item["sha256"]
        assert item["stored_path"]

    denied = client.delete(f"/api/v1/assets/{asset_id}")
    assert denied.status_code == 409
    assert denied.json()["error_code"] == "OPERATION_REQUIRES_APPROVAL"

    deleted = client.delete(f"/api/v1/assets/{asset_id}", params={"confirm": "true"})
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    missing = client.get(f"/api/v1/assets/{asset_id}")
    assert missing.status_code == 404


def test_asset_source_traceability_and_task_report(client):
    created = client.post("/api/v1/tasks", json={"request_text": "生成岩石贴图"})
    assert created.status_code == 201, created.text
    task_id = created.json()["task_id"]

    response = _upload(
        client,
        "rock_gen.png",
        _png((10, 20, 30, 255)),
        asset_type="TEXTURE",
        logical_name="rock_gen",
        task_id=task_id,
        source="GENERATED",
    )
    assert response.status_code == 201, response.text
    asset = response.json()
    assert asset["task_id"] == task_id
    assert asset["source"] == "GENERATED"
    assert asset["review_status"] == "PENDING_REVIEW"
    version = asset["versions"][0]
    assert version["task_id"] == task_id
    assert version["source_path"] == "rock_gen.png"
    assert version["stored_path"] and version["sha256"]

    ue = client.post(f"/api/v1/assets/{asset['asset_id']}/ue-import", json={})
    assert ue.status_code == 409
    assert ue.json()["error_code"] == "ASSET_NOT_APPROVED"

    listed = client.get("/api/v1/assets", params={"task_id": task_id})
    assert listed.status_code == 200
    assert listed.json()["total"] >= 1

    report = client.get(f"/api/v1/tasks/{task_id}/report")
    assert report.status_code == 200, report.text
    assets = report.json()["assets"]
    ref = next(item for item in assets if item["asset_id"] == asset["asset_id"])
    assert ref["current_version"] == 1
    assert ref["review_status"] == "PENDING_REVIEW"
    assert ref["lifecycle_stage"] == "REGISTERED"
    assert ref["current_sha256"] == version["sha256"]

    events = client.get(f"/api/v1/tasks/{task_id}/events").json()["items"]
    assert any(event["event_type"] == "ASSET_REGISTERED" for event in events)


class _FakeUeClient:
    """记录调用参数的可控 UE client（替代真实 UnrealBridgeClient）。"""

    def __init__(self, response: dict | None = None, exc: Exception | None = None) -> None:
        self._data = response or {}
        self._exc = exc
        self.calls: list[tuple[str, dict]] = []

    def execute_tool(self, tool: str, params: dict | None = None) -> dict:
        self.calls.append((tool, dict(params or {})))
        if self._exc is not None:
            raise self._exc
        return self._data


def test_asset_ue_import_success(client, services, monkeypatch):
    created = _upload(
        client,
        "wall.png",
        _png((1, 2, 3, 255)),
        asset_type="TEXTURE",
        logical_name="wall",
    )
    assert created.status_code == 201, created.text
    asset = created.json()
    asset_id = asset["asset_id"]
    reviewed = client.post(
        f"/api/v1/assets/{asset_id}/review", json={"decision": "APPROVED"}
    )
    assert reviewed.status_code == 200

    fake = _FakeUeClient(
        response={
            "success": True,
            "operation_id": "op-1",
            "data": {"object_path": "/Game/Generated/Textures/wall"},
        }
    )
    monkeypatch.setattr(services, "ue", fake)

    imported = client.post(f"/api/v1/assets/{asset_id}/ue-import", json={})
    assert imported.status_code == 200, imported.text
    body = imported.json()
    assert body["ue_object_path"] == "/Game/Generated/Textures/wall"

    tool, params = fake.calls[0]
    assert tool == "import_texture"
    assert params["source_path"] == asset["versions"][0]["stored_path"]
    assert params["content_path"] == "/Game/Generated/Textures"
    assert params["asset_name"] == "wall"
    assert "overwrite" not in params

    again = client.post(
        f"/api/v1/assets/{asset_id}/ue-import",
        json={"target": "/Game/Custom", "overwrite": True},
    )
    assert again.status_code == 200, again.text
    assert fake.calls[1][1]["content_path"] == "/Game/Custom"
    assert fake.calls[1][1]["overwrite"] is True


def test_asset_ue_import_routes_glb_to_model_tool(client, services, monkeypatch):
    payload = b"glTF" + struct.pack("<II", 2, 12)
    created = _upload(client, "cup.glb", payload, asset_type="MODEL", logical_name="cup")
    assert created.status_code == 201, created.text
    asset_id = created.json()["asset_id"]
    reviewed = client.post(
        f"/api/v1/assets/{asset_id}/review", json={"decision": "APPROVED"}
    )
    assert reviewed.status_code == 200

    fake = _FakeUeClient(
        response={
            "success": True,
            "operation_id": "op-glb",
            "data": {"object_path": "/Game/Generated/Models/cup"},
        }
    )
    monkeypatch.setattr(services, "ue", fake)

    imported = client.post(f"/api/v1/assets/{asset_id}/ue-import", json={})
    assert imported.status_code == 200, imported.text
    assert imported.json()["ue_object_path"] == "/Game/Generated/Models/cup"

    tool, params = fake.calls[0]
    assert tool == "import_model"
    assert params["content_path"] == "/Game/Generated/Models"
    assert params["asset_name"] == "cup"


def test_asset_ue_import_resolves_stale_recorded_path(client, services, monkeypatch):
    created = _upload(
        client,
        "stale-import.png",
        _png((11, 12, 13, 255)),
        asset_type="TEXTURE",
        logical_name="stale-import",
    )
    assert created.status_code == 201, created.text
    asset_id = created.json()["asset_id"]
    canonical = created.json()["versions"][0]["stored_path"]
    assert client.post(
        f"/api/v1/assets/{asset_id}/review", json={"decision": "APPROVED"}
    ).status_code == 200

    conn = services.db.connect()
    try:
        conn.execute(
            "UPDATE asset_versions SET stored_path = ? WHERE asset_id = ?",
            (rf"D:\old-root\Saved\AIUEBridgeData\assets\library\{asset_id}\v1\stale-import.png", asset_id),
        )
        conn.commit()
    finally:
        conn.close()

    fake = _FakeUeClient(
        response={
            "success": True,
            "operation_id": "op-stale",
            "data": {"object_path": "/Game/Generated/Textures/stale-import"},
        }
    )
    monkeypatch.setattr(services, "ue", fake)
    imported = client.post(f"/api/v1/assets/{asset_id}/ue-import", json={})
    assert imported.status_code == 200, imported.text
    assert fake.calls[0][1]["source_path"] == canonical


def test_asset_ue_import_editor_offline(client, services, monkeypatch):
    created = _upload(
        client,
        "floor.png",
        _png((9, 9, 9, 255)),
        asset_type="TEXTURE",
        logical_name="floor",
    )
    assert created.status_code == 201, created.text
    asset_id = created.json()["asset_id"]
    reviewed = client.post(
        f"/api/v1/assets/{asset_id}/review", json={"decision": "APPROVED"}
    )
    assert reviewed.status_code == 200

    fake = _FakeUeClient(exc=UnrealUnavailable("UE 编辑器不可达"))
    monkeypatch.setattr(services, "ue", fake)

    response = client.post(f"/api/v1/assets/{asset_id}/ue-import", json={})
    assert response.status_code == 503
    assert response.json()["error_code"] == "DEPENDENCY_UNAVAILABLE"

    detail = client.get(f"/api/v1/assets/{asset_id}")
    assert detail.json()["ue_object_path"] is None


def test_rejected_asset_stage_is_validated(client):
    response = _upload(client, "rejected.png", _png((9, 9, 9, 255)), logical_name="rejected_tex")
    assert response.status_code == 201, response.text
    asset_id = response.json()["asset_id"]
    rejected = client.post(
        f"/api/v1/assets/{asset_id}/review", json={"decision": "REJECTED", "reason": "光影不对"}
    )
    assert rejected.status_code == 200
    assert rejected.json()["review_status"] == "REJECTED"
    assert rejected.json()["lifecycle_stage"] == "VALIDATED"


def test_glb_model_import_and_preview(client):
    payload = b"glTF" + struct.pack("<II", 2, 12)
    response = _upload(
        client,
        "cup.glb",
        payload,
        asset_type="MODEL",
        logical_name="cup",
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["format"] == "GLB"
    assert body["asset_type"] == "MODEL"
    preview = client.get(f"/api/v1/assets/{body['asset_id']}/preview")
    assert preview.status_code == 200
    assert preview.headers["content-type"].startswith("model/gltf-binary")
    assert preview.content == payload
    listed = client.get("/api/v1/studio/assets", params={"asset_type": "MODEL"})
    assert listed.status_code == 200
    card = next(item for item in listed.json()["items"] if item["asset_id"] == body["asset_id"])
    assert card["model_url"] == f"/api/v1/assets/{body['asset_id']}/preview"
    assert card["preview_url"] is None


def test_mp4_video_import_and_preview(client):
    payload = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 8
    response = _upload(client, "clip.mp4", payload, asset_type="VIDEO", logical_name="clip")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["format"] == "MP4"
    assert body["asset_type"] == "VIDEO"
    preview = client.get(f"/api/v1/assets/{body['asset_id']}/preview")
    assert preview.status_code == 200
    assert preview.headers["content-type"].startswith("video/mp4")
    listed = client.get("/api/v1/studio/assets", params={"asset_type": "VIDEO"})
    card = next(item for item in listed.json()["items"] if item["asset_id"] == body["asset_id"])
    assert card["video_url"] == f"/api/v1/assets/{body['asset_id']}/preview"
    assert card["preview_url"] is None
    assert card["model_url"] is None


def test_wav_audio_import_and_preview(client):
    payload = b"RIFF" + struct.pack("<I", 36) + b"WAVEfmt " + b"\x00" * 24
    response = _upload(client, "voice.wav", payload, asset_type="AUDIO", logical_name="voice")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["format"] == "WAV"
    assert body["asset_type"] == "AUDIO"
    assert body["width"] == 0 and body["height"] == 0
    preview = client.get(f"/api/v1/assets/{body['asset_id']}/preview")
    assert preview.status_code == 200
    assert preview.headers["content-type"].startswith("audio/wav")
    assert preview.content == payload
    listed = client.get("/api/v1/studio/assets", params={"asset_type": "AUDIO"})
    assert listed.status_code == 200
    card = next(item for item in listed.json()["items"] if item["asset_id"] == body["asset_id"])
    assert card["audio_url"] == f"/api/v1/assets/{body['asset_id']}/preview"
    assert card["preview_url"] is None
    assert card["model_url"] is None
    assert card["video_url"] is None

    auto = _upload(client, "voice-auto.mp3", b"ID3\x04\x00\x00" + b"\x00" * 8, logical_name="voice-auto")
    assert auto.status_code == 201, auto.text
    assert auto.json()["asset_type"] == "AUDIO"
    assert auto.json()["format"] == "MP3"


def test_batch_delete_assets(client):
    ids = []
    for name in ("del_a", "del_b"):
        uploaded = _upload(
            client,
            f"{name}.png",
            _png((20, 40, 60, 255)),
            logical_name=name,
            asset_type="TEXTURE",
        )
        assert uploaded.status_code == 201, uploaded.text
        ids.append(uploaded.json()["asset_id"])

    denied = client.post(
        "/api/v1/assets/delete/batch",
        json={"asset_ids": ids, "confirm": False},
    )
    assert denied.status_code == 409
    assert denied.json()["error_code"] == "OPERATION_REQUIRES_APPROVAL"

    result = client.post(
        "/api/v1/assets/delete/batch",
        json={
            "asset_ids": ids + [ids[0], "missing-asset"],
            "reason": "studio batch delete",
            "confirm": True,
        },
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["succeeded"] == 2
    assert body["failed_count"] == 1
    assert [item["asset_id"] for item in body["deleted"]] == ids
    assert body["failed"][0]["asset_id"] == "missing-asset"
    for asset_id in ids:
        assert client.get(f"/api/v1/assets/{asset_id}").status_code == 404


def test_audio_format_signatures():
    from assets.validator import detect_format

    assert detect_format(b"ID3\x04\x00\x00" + b"\x00" * 8) == "MP3"
    assert detect_format(b"\xff\xfb\x90\x64" + b"\x00" * 8) == "MP3"
    assert detect_format(b"fLaC" + b"\x00" * 8) == "FLAC"
    assert detect_format(b"OggS" + b"\x00" * 8) == "OGG"
    assert detect_format(b"\x00\x00\x00\x18ftypM4A " + b"\x00" * 8) == "M4A"
    assert detect_format(b"\xff\xf1\x50\x80" + b"\x00" * 8) == "AAC"


def test_comfy_output_directory_is_imported(services, tmp_path):
    from assets.comfy_ingest import ComfyOutputIngestor

    output = tmp_path / "output" / "video"
    output.mkdir(parents=True)
    (output / "shot.mp4").write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 8)
    (output / "mesh.glb").write_bytes(b"glTF" + struct.pack("<II", 2, 12))
    (output / "voice.mp3").write_bytes(b"ID3\x04\x00\x00" + b"\x00" * 8)
    (output / "note.txt").write_bytes(b"skip")
    ingestor = ComfyOutputIngestor(services.assets, tmp_path / "output", tmp_path / "state.json")
    first = ingestor.scan_once()
    assert len(first["imported"]) == 3
    assert first["failed"] == []
    second = ingestor.scan_once()
    assert second["imported"] == []
    assert second["skipped"] == 3
    listed = services.assets.list_assets(asset_type="VIDEO", limit=10, offset=0)
    assert any(item["logical_name"] == "shot" for item in listed["items"])
    audio = services.assets.list_assets(asset_type="AUDIO", limit=10, offset=0)
    assert any(item["logical_name"] == "voice" for item in audio["items"])


def test_unsupported_and_oversized(client, make_config):
    response = _upload(client, "note.txt", b"hello", asset_type="TEXTURE")
    assert response.status_code == 415
    assert response.json()["error_code"] == "UNSUPPORTED_FORMAT"

    cfg = make_config(asset_max_bytes=10)
    with TestClient(create_app(cfg)) as small_client:
        response = _upload(small_client, "small.png", _png())
        assert response.status_code == 413
        assert response.json()["error_code"] == "FILE_TOO_LARGE"

def test_asset_preview_serves_current_version(client):
    created = _upload(
        client,
        "wall.png",
        _png((1, 2, 3, 255)),
        asset_type="TEXTURE",
        logical_name="wall-preview",
    )
    assert created.status_code == 201, created.text
    asset_id = created.json()["asset_id"]

    preview = client.get(f"/api/v1/assets/{asset_id}/preview")
    assert preview.status_code == 200, preview.text
    assert preview.headers["content-type"] == "image/png"
    assert preview.content.startswith(b"\x89PNG")


def test_asset_preview_uses_library_file_when_recorded_path_is_stale(client, services):
    created = _upload(
        client,
        "wall.png",
        _png((4, 5, 6, 255)),
        asset_type="TEXTURE",
        logical_name="stale-path",
    )
    assert created.status_code == 201, created.text
    asset_id = created.json()["asset_id"]
    conn = services.db.connect()
    try:
        conn.execute(
            "UPDATE asset_versions SET stored_path = ? WHERE asset_id = ?",
            (rf"D:\old-root\Saved\AIUEBridgeData\assets\library\{asset_id}\v1\wall.png", asset_id),
        )
        conn.commit()
    finally:
        conn.close()
    preview = client.get(f"/api/v1/assets/{asset_id}/preview")
    assert preview.status_code == 200, preview.text
    assert preview.content.startswith(b"\x89PNG")


def test_asset_preview_not_found_and_unsupported(client, services):
    missing = client.get("/api/v1/assets/A-NOPE/preview")
    assert missing.status_code == 404
    assert missing.json()["error_code"] == "ASSET_NOT_FOUND"

    created = _upload(
        client,
        "exr-like.png",
        _png((7, 7, 7, 255)),
        asset_type="TEXTURE",
        logical_name="exr-preview",
    )
    assert created.status_code == 201, created.text
    asset_id = created.json()["asset_id"]
    conn = services.db.connect()
    try:
        conn.execute(
            "UPDATE asset_versions SET format = 'EXR' WHERE asset_id = ?", (asset_id,)
        )
        conn.commit()
    finally:
        conn.close()
    unsupported = client.get(f"/api/v1/assets/{asset_id}/preview")
    assert unsupported.status_code == 415
    assert unsupported.json()["error_code"] == "PREVIEW_NOT_SUPPORTED"


def test_import_revives_soft_deleted_same_name(client):
    """软删资产仍占用 UNIQUE(logical_name, asset_type)。

    回归：ComfyUI 输出计数器重启后复用文件名（如 *_00001_），同名产物
    重新登记时曾抛 "UNIQUE constraint failed" 导致 asset_register 步骤失败。
    期望复用并复活该软删记录，保留版本链，而不是报错或另建脏记录。
    """
    first = _upload(
        client,
        "revive.png",
        _png((10, 20, 30, 255)),
        asset_type="IMAGE",
        logical_name="revive_probe",
    )
    assert first.status_code == 201, first.text
    asset_id = first.json()["asset_id"]

    deleted = client.delete(
        f"/api/v1/assets/{asset_id}", params={"confirm": "true"}
    )
    assert deleted.status_code == 200
    assert client.get(f"/api/v1/assets/{asset_id}").status_code == 404

    # 内容不同，确保不会走 sha256 相同的 duplicate 短路
    revived = _upload(
        client,
        "revive.png",
        _png((40, 50, 60, 255)),
        asset_type="IMAGE",
        logical_name="revive_probe",
    )
    assert revived.status_code == 201, revived.text
    body = revived.json()
    assert body["asset_id"] == asset_id
    assert body["version"] == 2
    assert body["review_status"] == "PENDING_REVIEW"

    detail = client.get(f"/api/v1/assets/{asset_id}")
    assert detail.status_code == 200
    versions = client.get(f"/api/v1/assets/{asset_id}/versions")
    assert versions.status_code == 200
    assert versions.json()["total"] == 2
