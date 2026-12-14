"""聊天历史持久化：/api/chat 落库，sessions/history 可回溯。"""

from __future__ import annotations

from types import SimpleNamespace


def _fake_chat(self, message: str):
    return SimpleNamespace(reply=f"回声:{message}", error=None, tool_executions=[])


def test_chat_history_roundtrip(client, monkeypatch):
    monkeypatch.setattr("agent.ChatSession.chat", _fake_chat)

    first = client.post("/api/chat", json={"session_id": "sess-hist-1", "message": "你好"})
    assert first.status_code == 200, first.text
    assert first.json()["reply"] == "回声:你好"
    second = client.post("/api/chat", json={"session_id": "sess-hist-1", "message": "继续"})
    assert second.status_code == 200

    sessions = client.get("/api/chat/sessions")
    assert sessions.status_code == 200
    ids = [item["session_id"] for item in sessions.json()["items"]]
    assert "sess-hist-1" in ids

    history = client.get("/api/chat/history", params={"session_id": "sess-hist-1"})
    assert history.status_code == 200
    items = history.json()["items"]
    assert [item["role"] for item in items] == ["user", "assistant", "user", "assistant"]
    assert items[0]["content"] == "你好"
    assert items[1]["content"] == "回声:你好"
    assert items[3]["content"] == "回声:继续"


def test_chat_history_isolated_by_session(client, monkeypatch):
    monkeypatch.setattr("agent.ChatSession.chat", _fake_chat)
    client.post("/api/chat", json={"session_id": "sess-hist-a", "message": "A"})
    client.post("/api/chat", json={"session_id": "sess-hist-b", "message": "B"})

    history_a = client.get("/api/chat/history", params={"session_id": "sess-hist-a"})
    contents = [item["content"] for item in history_a.json()["items"]]
    assert "A" in contents and "B" not in contents
