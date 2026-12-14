"""测试夹具：临时数据目录 + TestClient。"""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from config import get_config  # noqa: E402
from web_app import create_app  # noqa: E402


@pytest.fixture
def make_config(tmp_path: Path):
    def _make(**overrides):
        data_root = tmp_path / "data"
        base = get_config()
        cfg = replace(
            base,
            data_root=str(data_root),
            db_path=str(data_root / "database" / "aiuebridge.db"),
            api_v1_enabled=True,
            scheduler_enabled=False,
        )
        if overrides:
            cfg = replace(cfg, **overrides)
        return cfg

    return _make


@pytest.fixture
def client(make_config):
    cfg = make_config()
    with TestClient(create_app(cfg)) as test_client:
        yield test_client


@pytest.fixture
def services(client):
    return client.app.state.v1
