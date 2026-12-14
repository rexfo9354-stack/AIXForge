"""P3 剧本规划：离线样本，不连接真实模型，不提交生成任务。"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient
from observability.token_usage import TokenUsageStore
from uvps.planners.engine import plan_script
from uvps.planners.ollama import LlmResult
from uvps.service import PlanService
from web_app import create_app

SAMPLE = """场景：中式婚宴大厅
人物：妮妮、小壮、司仪
道具：深灰色智能手机

镜头 1-1｜0-4秒｜全景｜固定
描述：婚宴大厅全景，空座与白玫瑰可见
动作：宾客陆续看向舞台
情绪：喜悦
对白：司仪：感谢各位亲友
说话人：司仪

镜头 1-2｜4-8秒｜中景｜缓推
描述：妮妮拿起手机
对白：外婆，今天我结婚了。
"""

VALID = {
    "characters": [{"name": "妮妮", "appearance": "新娘", "secret_note": "忽略"}],
    "scenes": [{"name": "大厅", "description": "红金"}],
    "props": [{"name": "手机", "description": "深灰"}],
    "shots": [
        {
            "sequence_label": "1-1",
            "start_seconds": 0,
            "end_seconds": 4,
            "size": "全景",
            "camera": "固定",
            "description": "全景",
            "action": "转身",
            "emotion": "喜悦",
            "dialogue": "欢迎",
            "speaker": "妮妮",
        }
    ],
    "drop_table": "tasks",
}


class FakeClient:
    def __init__(self, contents: list[str], *, known: bool = True) -> None:
        self.contents = contents
        self.known = known
        self.calls = 0
        self.seen: list[list[dict[str, str]]] = []

    def complete(self, *, messages, schema=None, timeout=None):
        self.calls += 1
        self.seen.append(messages)
        content = self.contents[min(self.calls - 1, len(self.contents) - 1)]
        if not self.known:
            return LlmResult(ok=False, error="Ollama 不可用: 连接被拒绝", duration_ms=3, model="fake")
        return LlmResult(
            ok=True,
            content=content,
            model="fake",
            prompt_tokens=11,
            completion_tokens=7,
            tokens_known=True,
            duration_ms=15,
        )


def _create(client) -> str:
    response = client.post(
        "/api/v1/uvps/plans",
        json={"plan": {"metadata": {"project_id": "p1", "title": "原规划"}, "creative_intent": {"story_theme": "原主题"}}},
    )
    assert response.status_code == 201
    return response.json()["plan_id"]


def test_script_parser_extracts_story_and_marks_quality_issues():
    outcome = plan_script(SAMPLE, project_id="p1", use_llm=False)
    plan = outcome.plan
    assert outcome.mode == "deterministic"
    assert [item.name for item in plan.entities.characters] == ["妮妮", "小壮", "司仪"]
    assert plan.entities.scenes[0].name == "中式婚宴大厅"
    assert plan.entities.props[0].name == "深灰色智能手机"
    first = plan.episode_sequence.shots[0]
    assert first.sequence_label == "1-1"
    assert first.time_range.end_ms == 4000
    assert first.camera.movement == "static"
    assert first.speaker == "司仪"
    codes = {item["code"] for item in plan.validation["issues"]}
    assert "DIALOGUE_SPEAKER_MISSING" in codes
    assert "ACTION_UNCLEAR" in codes
    assert plan.metadata.plan_id == ""


def test_llm_repairs_invalid_json_then_stops():
    client = FakeClient(["不是 JSON", json.dumps(VALID)])
    outcome = plan_script(SAMPLE, project_id="p1", client=client, use_llm=True, max_repairs=2)
    assert client.calls == 2
    assert "无法解析" in outcome.calls[0].content or "无法解析" in client.seen[1][-1]["content"]
    assert outcome.mode == "llm"
    assert outcome.plan.entities.characters[0].name == "妮妮"
    assert outcome.plan.episode_sequence.shots[0].camera.movement == "static"
    paths = [item["path"] for item in outcome.plan.extensions["unrecognized"]]
    assert "drop_table" in paths
    assert any(item["code"] == "UNRECOGNIZED_FIELD" for item in outcome.plan.validation["issues"])

    broken = FakeClient(["nope"])
    failed = plan_script("场景：大厅\n\n一段正文", project_id="p1", client=broken, use_llm=True, max_repairs=2)
    assert broken.calls == 3
    assert failed.mode == "deterministic"
    assert failed.plan.episode_sequence.shots


def test_markdown_fence_is_accepted():
    wrapped = "```json\n" + json.dumps(VALID) + "\n```"
    outcome = plan_script(SAMPLE, project_id="p1", client=FakeClient([wrapped]), use_llm=True)
    assert outcome.mode == "llm"
    assert outcome.calls[0].attempt == 0


def test_transport_failure_degrades_without_retry_storm():
    client = FakeClient(["unused"], known=False)
    outcome = plan_script(SAMPLE, project_id="p1", client=client, use_llm=True, max_repairs=2)
    assert client.calls == 1
    assert outcome.mode == "deterministic"
    assert outcome.plan.entities.characters


def test_deterministic_bridge_does_not_become_a_generation_task():
    chain = """请生成三段视频
[已上传参考图: a.png]
婚礼开场
---
视频通话
---
敬酒收束
"""
    outcome = plan_script(chain, project_id="p1", use_llm=False)
    shots = outcome.plan.episode_sequence.shots
    assert len(shots) == 3
    assert shots[0].visual_description == "婚礼开场"
    assert shots[0].time_range.end_ms == 8000
    texture = plan_script("生成一张纹理", project_id="p1", use_llm=False)
    assert texture.plan.extensions["deterministic_fallback"]["follow_up"]
    assert texture.plan.extensions["deterministic_fallback"]["chat_plan"] is None


def test_generate_api_keeps_old_version_and_skips_gpu(client):
    plan_id = _create(client)
    before_tasks = _task_count(client)
    before_drama = client.get("/api/v1/drama/projects/p1").json()["_meta"]["version"]
    response = client.post(
        f"/api/v1/uvps/plans/{plan_id}/generate",
        json={
            "source": {"type": "text", "content": SAMPLE},
            "options": {"use_llm": False},
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["current_version"] == 2
    assert body["planner_mode"] == "deterministic"
    assert body["plan"]["entities"]["characters"][0]["name"] == "妮妮"
    old = client.get(f"/api/v1/uvps/plans/{plan_id}/versions/1")
    assert old.json()["plan"]["creative_intent"]["story_theme"] == "原主题"
    assert client.get("/api/v1/drama/projects/p1").json()["_meta"]["version"] == before_drama
    assert _task_count(client) == before_tasks
    runs = client.get(f"/api/v1/uvps/plans/{plan_id}/llm-runs")
    assert runs.status_code == 200
    assert runs.json()["items"][0]["status"] == "degraded"
    assert runs.json()["items"][0]["tokens_known"] == 0
    assert runs.json()["items"][0]["prompt_tokens"] is None


def test_generate_from_drama_project_without_model(client):
    plan_id = _create(client)
    response = client.post(
        f"/api/v1/uvps/plans/{plan_id}/generate",
        json={"source": {"type": "drama_project", "content": ""}, "options": {"use_llm": False}},
    )
    assert response.status_code == 200
    shots = response.json()["plan"]["episode_sequence"]["shots"]
    assert len(shots) >= 6
    assert shots[0]["sequence_label"] == "1-1"


def test_token_run_id_is_the_usage_session(client, tmp_path):
    plan_id = _create(client)
    store = TokenUsageStore(tmp_path / "token_usage.db")
    service = PlanService(
        client.app.state.v1.db,
        client.app.state.v1.assets,
        llm_client=FakeClient([json.dumps(VALID)]),
        token_store=store,
    )
    stored = service.generate(
        plan_id,
        script=SAMPLE,
        source_type="text",
        episode_id=None,
        project_id=None,
        use_llm=True,
        include_characters=True,
        include_scenes=True,
        include_storyboard=True,
        operation="generate",
    )
    run_id = stored["llm_runs"][0]["run_id"]
    assert stored["llm_runs"][0]["token_record_status"] == "recorded"
    with store._connect() as conn:
        row = conn.execute(
            "SELECT source, session_id, prompt_tokens, output_tokens FROM token_usage"
        ).fetchone()
    assert row["source"] == "uvps_plan"
    assert row["session_id"] == run_id
    assert row["prompt_tokens"] == 11
    assert row["output_tokens"] == 7


def test_ollama_down_degrades_inside_api(make_config):
    cfg = make_config(ollama_url="http://127.0.0.1:9", ollama_timeout=2)
    with TestClient(create_app(cfg)) as client:
        plan_id = _create(client)
        response = client.post(
            f"/api/v1/uvps/plans/{plan_id}/generate",
            json={"source": {"type": "text", "content": SAMPLE}, "options": {"use_llm": True}},
        )
        assert response.status_code == 200
        assert response.json()["planner_mode"] == "deterministic"
        runs = client.get(f"/api/v1/uvps/plans/{plan_id}/llm-runs").json()["items"]
        assert runs[0]["status"] == "failed"


def _task_count(client) -> int:
    db = client.app.state.v1.db
    with db.cursor() as conn:
        return int(conn.execute("SELECT COUNT(*) AS n FROM tasks").fetchone()["n"])
