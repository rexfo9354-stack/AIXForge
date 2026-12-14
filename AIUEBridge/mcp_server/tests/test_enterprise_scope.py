"""企业 JWT 只读，并且按项目隔离。本机不带令牌的请求不受影响。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from fastapi.testclient import TestClient

from web_app import create_app


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _token(secret: str, *, projects: list[str], unscoped: bool, username: str = "admin") -> str:
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64(
        json.dumps(
            {
                "iss": "ruoyi-enterprise",
                "username": username,
                "projects": projects,
                "unscoped": unscoped,
                "exp": int(time.time()) + 600,
            },
            separators=(",", ":"),
        ).encode()
    )
    sig = hmac.new(secret.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64(sig)}"


def _insert(db, task_id: str, project: str | None) -> None:
    with db.cursor() as conn:
        conn.execute(
            """
            INSERT INTO tasks
                (id, request_text, status, cancel_requested, created_at, updated_at, enterprise_project_code)
            VALUES (?, 'probe', 'SUCCEEDED', 0, '2026-11-23T00:00:00+00:00', '2026-11-23T00:00:00+00:00', ?)
            """,
            (task_id, project),
        )
        conn.commit()


def test_enterprise_token_is_project_scoped_and_read_only(make_config):
    secret = "enterprise-test-secret-01"
    cfg = make_config(enterprise_jwt_secret=secret)
    with TestClient(create_app(cfg)) as client:
        db = client.app.state.v1.tasks.db
        _insert(db, "T-LOCAL", None)
        _insert(db, "T-OTHER", "AIUE-OTHER")
        workstation = _token(secret, projects=["AIUE-WS"], unscoped=True)
        other = _token(secret, projects=["AIUE-OTHER"], unscoped=False, username="other")

        open_list = client.get("/api/v1/tasks")
        assert open_list.status_code == 200
        assert open_list.json()["total"] == 2

        ws = client.get("/api/v1/tasks", headers={"Authorization": f"Bearer {workstation}"})
        assert ws.status_code == 200
        assert {item["task_id"] for item in ws.json()["items"]} == {"T-LOCAL"}

        hidden = client.get("/api/v1/tasks/T-LOCAL", headers={"Authorization": f"Bearer {other}"})
        assert hidden.status_code == 404

        seen = client.get("/api/v1/tasks", headers={"Authorization": f"Bearer {other}"})
        assert seen.status_code == 200
        assert {item["task_id"] for item in seen.json()["items"]} == {"T-OTHER"}

        denied = client.post(
            "/api/v1/tasks",
            headers={"Authorization": f"Bearer {workstation}"},
            json={"request_text": "不要创建"},
        )
        assert denied.status_code == 403
        assert denied.json()["error_code"] == "FORBIDDEN"


def test_bad_enterprise_signature_is_rejected(make_config):
    cfg = make_config(enterprise_jwt_secret="enterprise-test-secret-01")
    with TestClient(create_app(cfg)) as client:
        forged = _token("wrong-secret-value-xxxx", projects=["AIUE-WS"], unscoped=True)
        response = client.get("/api/v1/tasks", headers={"Authorization": f"Bearer {forged}"})
        assert response.status_code == 401
        assert response.json()["error_code"] == "UNAUTHORIZED"
