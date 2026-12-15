"""(Запускается после test_mvp: использует созданные там данные.) Агентный цикл с поддельным клиентом Anthropic: проверка tool_use → tool_result → ответ, журнала и подтверждений.
Реальный API здесь не вызывается."""
from types import SimpleNamespace


class Block(dict):
    def to_dict(self):
        return dict(self)

    def __getattr__(self, k):
        return self[k]


def resp(blocks, stop):
    return SimpleNamespace(content=[Block(b) for b in blocks], stop_reason=stop,
                           usage=SimpleNamespace(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0))


class FakeMessages:
    def __init__(self, script):
        self.script, self.calls = script, []

    def create(self, **kw):
        import copy
        self.calls.append(copy.deepcopy(kw))
        return self.script.pop(0)


def test_llm_agent_loop(client, monkeypatch):
    from app import llm
    from app.config import settings
    script = [
        resp([{"type": "text", "text": "Ищу."}, {"type": "tool_use", "id": "tu1", "name": "search_creatives", "input": {"query": "интервью"}}], "tool_use"),
        resp([{"type": "tool_use", "id": "tu2", "name": "create_weeek_task", "input": {"draft_id": 1}}], "tool_use"),
        resp([{"type": "text", "text": "Нашёл BR_001. Задача ждёт подтверждения."}], "end_turn"),
    ]
    fm = FakeMessages(script)
    fake = SimpleNamespace(messages=fm, beta=SimpleNamespace(messages=fm))
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key-not-real")
    monkeypatch.setattr(llm, "_client", lambda: fake)
    # в режиме assistant создание задач запрещено
    client.post("/api/agent/mode", json={"mode": "operator"})
    r = client.post("/api/agent/chat", json={"message": "найди интервью и создай задачу"}).json()
    assert r["engine"] == "llm"
    assert r["reply"].startswith("Нашёл BR_001")
    assert [c["tool"] for c in r["tool_calls"]] == ["search_creatives", "create_weeek_task"]
    assert r["tool_calls"][1]["status"] == "pending_confirmation"  # агент не создаёт задачу без подтверждения
    second = fm.calls[1]["messages"]
    tr = second[-1]["content"][0]
    assert tr["type"] == "tool_result" and tr["tool_use_id"] == "tu1" and "BR_001" in tr["content"]
    assert fm.calls[0]["model"] == "claude-opus-5-5"
    assert any("внешние данные" in b["text"].lower() or "это данные" in b["text"].lower() for b in fm.calls[0]["system"])
    usage = client.get("/api/ai-usage").json()
    assert any(i["purpose"] == "agent" and i["calls"] >= 3 for i in usage["items"])
    # продолжение диалога: история передаётся
    fm.script.append(resp([{"type": "text", "text": "ок"}], "end_turn"))
    client.post("/api/agent/chat", json={"message": "спасибо", "conversation_id": r["conversation_id"]})
    hist = fm.calls[-1]["messages"]
    assert hist[0]["role"] == "user" and len(hist) >= 6
