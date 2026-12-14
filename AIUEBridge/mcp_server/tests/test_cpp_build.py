"""C++ 写入必须确认，并且不能逃出游戏模块目录。"""

from __future__ import annotations

from pathlib import Path

import pytest

from cpp_build import build_editor_target, write_actor_class
from observability.errors import AppError


def test_write_requires_confirm(tmp_path: Path):
    module = tmp_path / "Source" / "AIUEBridgeTest"
    module.mkdir(parents=True)
    with pytest.raises(AppError) as exc:
        write_actor_class("AIUEBridgeGeneratedProbe", confirm=False, root=tmp_path)
    assert exc.value.error_code == "CONFIRM_REQUIRED"
    assert not list(module.glob("*.h"))


def test_write_rejects_path_like_name(tmp_path: Path):
    module = tmp_path / "Source" / "AIUEBridgeTest"
    module.mkdir(parents=True)
    with pytest.raises(AppError) as exc:
        write_actor_class("../Outside", confirm=True, root=tmp_path)
    assert exc.value.error_code == "VALIDATION_ERROR"


def test_write_is_idempotent_until_overwrite(tmp_path: Path):
    module = tmp_path / "Source" / "AIUEBridgeTest"
    module.mkdir(parents=True)
    first = write_actor_class("AIUEBridgeGeneratedProbe", confirm=True, root=tmp_path)
    assert Path(first["header"]).is_file()
    assert "AAIUEBridgeGeneratedProbe" in Path(first["header"]).read_text(encoding="utf-8")
    with pytest.raises(AppError) as exc:
        write_actor_class("AIUEBridgeGeneratedProbe", confirm=True, root=tmp_path)
    assert exc.value.error_code == "ASSET_EXISTS"
    second = write_actor_class(
        "AIUEBridgeGeneratedProbe", confirm=True, overwrite=True, root=tmp_path
    )
    assert second["overwrite"] is True


def test_build_requires_confirm(monkeypatch):
    def fail(*_args, **_kwargs):
        raise AssertionError("不应启动 UBT")

    monkeypatch.setattr("cpp_build.subprocess.run", fail)
    with pytest.raises(AppError) as exc:
        build_editor_target(confirm=False)
    assert exc.value.error_code == "CONFIRM_REQUIRED"
