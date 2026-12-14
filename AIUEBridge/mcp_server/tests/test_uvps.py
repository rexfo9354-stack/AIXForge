"""UVPS Plan 版本、短剧文档映射和 dry-run 差异。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

from uvps.domain.diff import build_diff
from uvps.domain.mapper import map_document
from uvps.repository import UvpsRepository
from uvps.schemas.plan import UvpsPlan
from web_app import create_app

SEED = Path(__file__).resolve().parents[1] / "drama" / "seed" / "p1.json"


def _plan(theme: str = "成长", project_id: str = "p1") -> dict:
    return {
        "plan": {
            "metadata": {
                "project_id": project_id,
                "title": "测试规划",
                "source_type": "manual",
            },
            "creative_intent": {"story_theme": theme},
        }
    }


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _enterprise_token(secret: str) -> str:
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64(
        json.dumps(
            {
                "iss": "ruoyi-enterprise",
                "username": "ent",
                "projects": ["AIUE-WS"],
                "unscoped": False,
                "exp": int(time.time()) + 600,
            },
            separators=(",", ":"),
        ).encode()
    )
    sig = hmac.new(secret.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64(sig)}"


def test_p1_mapping_roundtrip_has_no_business_diff():
    doc = json.loads(SEED.read_text(encoding="utf-8"))
    doc["_meta"] = {"version": 3}
    plan = UvpsPlan.model_validate(map_document(doc).model_dump(mode="json"))
    diff = build_diff(plan, doc)
    assert diff["changes"] == []
    assert diff["conflict"] is False
    assert diff["source_project_version"] == 3

    character = plan.entities.characters[0]
    assert character.business_ref.resource_id == "c1"
    assert character.entity_id == "entity_character_c1"
    assert character.asset_bindings == []
    assert character.extensions["source"]["lora"] == "nini_xiuhe_v2.safetensors"
    assert any(item.reason == "not_asset_id" for item in character.unresolved_references)
    assert all(not item.locator.startswith("A-") for item in character.unresolved_references)

    shot = plan.episode_sequence.shots[0]
    assert shot.sequence_label == "1-1"
    assert shot.time_range.source_unit == "seconds"
    assert shot.time_range.source_start == 0
    assert shot.time_range.start_ms == 0
    assert shot.time_range.end_ms == 4000
    assert shot.camera.raw == "固定"
    assert shot.camera.movement == "static"
    assert shot.image_design["first_frame"]["reason"] == "not_asset_id"


def test_plan_versions_are_immutable(client):
    created = client.post("/api/v1/uvps/plans", json=_plan("原主题"))
    assert created.status_code == 201
    body = created.json()
    plan_id = body["plan_id"]
    assert body["current_version"] == 1
    assert body["plan"]["creative_intent"]["story_theme"] == "原主题"

    edited = _plan("新主题")
    edited["plan"]["metadata"]["plan_id"] = plan_id
    updated = client.put(f"/api/v1/uvps/plans/{plan_id}", json=edited)
    assert updated.status_code == 200
    assert updated.json()["current_version"] == 2
    assert updated.json()["plan"]["creative_intent"]["story_theme"] == "新主题"

    old = client.get(f"/api/v1/uvps/plans/{plan_id}/versions/1")
    assert old.status_code == 200
    assert old.json()["plan"]["metadata"]["version"] == 1
    assert old.json()["plan"]["creative_intent"]["story_theme"] == "原主题"

    db = client.app.state.v1.db
    with db.cursor() as conn:
        row = conn.execute(
            "SELECT plan_json FROM uvps_plan_versions WHERE plan_id = ? AND version = 1",
            (plan_id,),
        ).fetchone()
    assert json.loads(row["plan_json"])["creative_intent"]["story_theme"] == "原主题"

    listed = client.get("/api/v1/uvps/plans", params={"project_id": "p1"})
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    other = client.get("/api/v1/uvps/plans", params={"project_id": "missing"})
    assert other.json()["total"] == 0


def test_archive_keeps_previous_snapshot_and_blocks_edits(client):
    created = client.post("/api/v1/uvps/plans", json=_plan("保留"))
    plan_id = created.json()["plan_id"]
    archived = client.post(f"/api/v1/uvps/plans/{plan_id}/archive")
    assert archived.status_code == 200
    assert archived.json()["status"] == "archived"
    assert archived.json()["current_version"] == 2

    previous = client.get(f"/api/v1/uvps/plans/{plan_id}/versions/1")
    assert previous.json()["plan"]["metadata"]["status"] == "draft"

    rejected = client.put(f"/api/v1/uvps/plans/{plan_id}", json=_plan("不能改"))
    assert rejected.status_code == 409
    assert rejected.json()["error_code"] == "VERSION_CONFLICT"


def test_url_is_rejected_as_asset_id(client):
    body = _plan()
    body["plan"]["entities"] = {
        "characters": [
            {
                "entity_id": "entity_character_c1",
                "entity_type": "character",
                "name": "妮妮",
                "business_ref": {
                    "domain": "drama",
                    "resource_type": "character",
                    "resource_id": "c1",
                },
                "asset_bindings": [
                    {
                        "binding_id": "binding-1",
                        "entity_id": "entity_character_c1",
                        "asset_id": "/static/studio/drama_pages/refs/char_nini_3v.jpg",
                        "asset_role": "character_reference",
                        "binding_order": 1,
                        "is_primary": True,
                    }
                ],
            }
        ]
    }
    response = client.post("/api/v1/uvps/plans", json=body)
    assert response.status_code == 400
    assert response.json()["error_code"] == "INVALID_ASSET_REF"


def test_import_diff_does_not_write_drama_project(client):
    before = client.get("/api/v1/drama/projects/p1")
    assert before.status_code == 200
    original_desc = before.json()["project"]["shots"][0]["desc"]
    original_version = before.json()["_meta"]["version"]

    imported = client.post("/api/v1/uvps/plans/import", json={"project_id": "p1"})
    assert imported.status_code == 201
    stored = imported.json()
    plan_id = stored["plan_id"]
    assert stored["plan"]["metadata"]["source_type"] == "import"
    assert stored["plan"]["metadata"]["source_project_version"] == original_version
    assert stored["asset_notes"] == []
    character = stored["plan"]["entities"]["characters"][0]
    assert character["asset_bindings"] == []
    assert character["unresolved_references"]
    assert character["extensions"]["source"]["lora"] == "nini_xiuhe_v2.safetensors"

    same = client.post(f"/api/v1/uvps/plans/{plan_id}/diff", json={"version": 1, "dry_run": True})
    assert same.status_code == 200
    assert same.json()["conflict"] is False
    assert same.json()["changes"] == []
    assert same.json()["dry_run"] is True

    edited = stored["plan"]
    edited["episode_sequence"]["shots"][0]["visual_description"] = "只存在于 UVPS 的新描述"
    saved = client.put(f"/api/v1/uvps/plans/{plan_id}", json={"plan": edited})
    assert saved.status_code == 200
    changed = client.post(f"/api/v1/uvps/plans/{plan_id}/diff", json={"dry_run": True})
    assert changed.status_code == 200
    paths = [item["path"] for item in changed.json()["changes"]]
    assert "project.shots[id=s11].desc" in paths

    blocked = client.post(
        f"/api/v1/uvps/plans/{plan_id}/diff",
        json={"dry_run": False, "confirmed": True},
    )
    assert blocked.status_code == 409
    assert blocked.json()["error_code"] == "APPLY_DISABLED"

    after = client.get("/api/v1/drama/projects/p1")
    assert after.json()["project"]["shots"][0]["desc"] == original_desc
    assert after.json()["_meta"]["version"] == original_version

    missing = client.post("/api/v1/uvps/plans/import", json={"project_id": "missing-project"})
    assert missing.status_code == 404
    assert missing.json()["error_code"] == "PROJECT_NOT_FOUND"


def test_project_version_conflict_is_reported_without_apply(client):
    imported = client.post("/api/v1/uvps/plans/import", json={"project_id": "p1"})
    plan_id = imported.json()["plan_id"]
    source_version = imported.json()["plan"]["metadata"]["source_project_version"]

    repo_doc = client.app.state.v1.db
    from drama.repository import DramaProjectRepo

    drama = DramaProjectRepo(repo_doc)
    doc = drama.get_doc("p1")
    assert doc is not None
    doc.pop("_meta", None)
    bumped = drama.upsert_doc("p1", doc)
    assert bumped == source_version + 1

    diff = client.post(f"/api/v1/uvps/plans/{plan_id}/diff", json={"dry_run": True})
    assert diff.status_code == 200
    body = diff.json()
    assert body["conflict"] is True
    assert body["changes"] == []
    assert body["current_project_version"] == bumped


def test_support_tables_roundtrip(client):
    created = client.post("/api/v1/uvps/plans", json=_plan())
    plan_id = created.json()["plan_id"]
    version_id = created.json()["version_id"]
    repo = UvpsRepository(client.app.state.v1.db)
    validation_id = repo.add_validation(
        plan_id=plan_id,
        plan_version=1,
        status="passed",
        result={"errors": 0},
        validator_version="p1",
    )
    compile_id = repo.add_compile(
        plan_id=plan_id,
        version_id=version_id,
        adapter_id="minimax_h3_ref2vid",
        output={"prompt": "preview"},
        status="compiled",
        workflow_id="minimax_h3_ref2vid",
        workflow_version="4",
    )
    link_id = repo.add_task_link(
        version_id=version_id,
        task_id="T-NOT-SUBMITTED",
        media_type="video",
        shot_id="s11",
        compile_id=compile_id,
    )
    run_id = repo.add_llm_run(
        plan_id=plan_id,
        version_id=version_id,
        operation="import",
        status="skipped",
        model="none",
    )
    assert validation_id.startswith("VAL-")
    assert compile_id.startswith("CMP-")
    assert link_id.startswith("LNK-")
    assert run_id.startswith("RUN-")
    assert repo.list_validations(plan_id)[0]["status"] == "passed"


def test_enterprise_token_cannot_call_uvps(make_config):
    secret = "enterprise-test-secret-01"
    cfg = make_config(enterprise_jwt_secret=secret)
    with TestClient(create_app(cfg)) as client:
        headers = {"Authorization": f"Bearer {_enterprise_token(secret)}"}
        listing = client.get("/api/v1/uvps/plans", headers=headers)
        assert listing.status_code == 403
        assert listing.json()["error_code"] == "FORBIDDEN"
        created = client.post("/api/v1/uvps/plans", headers=headers, json=_plan())
        assert created.status_code == 403
