"""模型静态截图：缓存、渲染调用与缩略图接口。"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from assets.model_thumbnails import ensure_model_thumbnail, thumbnail_path
from observability.errors import AppError


def _png(path: Path) -> Path:
    # 画一个明显亮块，模拟模型主体，供裁剪逻辑识别
    image = Image.new("RGB", (640, 480), (10, 12, 16))
    for x in range(240, 400):
        for y in range(160, 320):
            image.putpixel((x, y), (200, 180, 140))
    image.save(path)
    return path


def _glb_bytes() -> bytes:
    return b"glTF" + struct.pack("<II", 2, 12)


class _FakeAssets:
    def __init__(self, source: Path, fmt: str = "GLB") -> None:
        self.source = source
        self.fmt = fmt

    def current_import_file(self, asset_id: str) -> tuple[Path, dict]:
        return self.source, {"format": self.fmt}


class _FakeBlender:
    def __init__(self, rendered: Path) -> None:
        self.rendered = rendered
        self.calls: list[dict] = []

    def run(self, *, op: str, params: dict) -> dict:
        self.calls.append({"op": op, "params": params})
        return {
            "outputs": [
                {
                    "kind": "PREVIEW",
                    "stored_path": str(self.rendered),
                    "format": "PNG",
                }
            ]
        }


def test_ensure_model_thumbnail_renders_once_and_caches(tmp_path: Path) -> None:
    source = tmp_path / "cup.glb"
    source.write_bytes(_glb_bytes())
    rendered = _png(tmp_path / "rendered.png")
    blender = _FakeBlender(rendered)
    kwargs = dict(
        asset_service=_FakeAssets(source),
        blender_client=blender,
        data_root=tmp_path / "data",
        asset_id="A-TEST",
    )

    first = ensure_model_thumbnail(**kwargs)
    assert first.is_file()
    assert first == thumbnail_path(tmp_path / "data", "A-TEST")
    assert Image.open(first).size == (512, 384)
    assert len(blender.calls) == 1
    assert blender.calls[0]["op"] == "preview"
    assert blender.calls[0]["params"]["source_path"] == str(source)

    second = ensure_model_thumbnail(**kwargs)
    assert second == first
    assert len(blender.calls) == 1


def test_ensure_model_thumbnail_rejects_non_model(tmp_path: Path) -> None:
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"\x00" * 16)
    with pytest.raises(AppError) as excinfo:
        ensure_model_thumbnail(
            asset_service=_FakeAssets(source, fmt="MP4"),
            blender_client=_FakeBlender(_png(tmp_path / "rendered.png")),
            data_root=tmp_path / "data",
            asset_id="A-VIDEO",
        )
    assert excinfo.value.status_code == 415


def test_thumbnail_endpoint_returns_png(client: TestClient, services, monkeypatch) -> None:
    response = client.post(
        "/api/v1/assets/import",
        files={"file": ("cup.glb", _glb_bytes(), "application/octet-stream")},
        data={"asset_type": "MODEL", "logical_name": "cup"},
    )
    assert response.status_code == 201
    asset_id = response.json()["asset_id"]
    rendered = _png(Path(services.config.data_root) / "rendered.png")
    fake = _FakeBlender(rendered)
    monkeypatch.setattr(services, "blender", fake, raising=False)

    first = client.get(f"/api/v1/assets/{asset_id}/thumbnail")
    assert first.status_code == 200
    assert first.headers["content-type"].startswith("image/png")
    assert first.content.startswith(b"\x89PNG")
    assert len(fake.calls) == 1

    cached = client.get(f"/api/v1/assets/{asset_id}/thumbnail")
    assert cached.status_code == 200
    assert len(fake.calls) == 1
