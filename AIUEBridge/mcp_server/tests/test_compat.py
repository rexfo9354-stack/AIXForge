"""旧路由回归：契约与错误格式保持不变。"""


def test_old_config_route_keeps_keys(client):
    response = client.get("/api/config")
    assert response.status_code == 200
    data = response.json()
    for key in (
        "ue_bridge_url",
        "ollama_url",
        "ollama_model",
        "web_host",
        "web_port",
        "max_tool_rounds",
        "shell_enabled",
        "shell_cwd",
        "ue_project_path",
    ):
        assert key in data


def test_old_error_response_keeps_detail_shape(client):
    response = client.get("/api/project/current")
    assert response.status_code == 404
    assert "detail" in response.json()
    assert "error_code" not in response.json()


def test_v1_error_envelope(client):
    response = client.get("/api/v1/tasks/T-NOT-EXISTS")
    assert response.status_code == 404
    body = response.json()
    assert body["success"] is False
    assert body["error_code"] == "TASK_NOT_FOUND"
    assert body["request_id"]
    assert response.headers["X-Request-ID"] == body["request_id"]


def test_v1_validation_envelope(client):
    response = client.post("/api/v1/tasks", json={})
    assert response.status_code == 422
    body = response.json()
    assert body["success"] is False
    assert body["error_code"] == "VALIDATION_ERROR"
