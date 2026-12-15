import pytest


@pytest.mark.parametrize("msg,tool", [
    ("мои задачи", "get_my_tasks"), ("Сводка", "get_morning_digest"), ("что мне сделать сегодня?", "get_recommendations"),
    ("рейтинг лендов за неделю", "rank_landings"), ("воронка за 7 дней", "get_funnel_totals"), ("Проверь LP_BR_001", "check_landing_now"),
    ("Что с EXP-0001?", "evaluate_experiment"), ("новости по Бразилии", "research_market"), ("кто чем занят", "get_team_workload"),
    ("Поставь таск на три креатива под Бразилию", "prepare_creative_task"), ("рейтинг креативов", "rank_creatives"),
])
def test_router_intents(msg, tool):
    from app.agent.core import route
    assert route(msg)[0] == tool


def test_router_replies_are_human(client):
    for msg in ["мои задачи", "сводка", "что сделать сегодня", "рейтинг лендов", "воронка", "кто чем занят", "помощь", "абракадабра"]:
        j = client.post("/api/agent/chat", json={"message": msg}).json()
        assert j["reply"] and not j["reply"].lstrip().startswith("{"), (msg, j["reply"][:200])


def test_router_hints_for_incomplete_commands():
    from app.agent.core import route
    assert route("сравни что-нибудь")[0] == "hint"
    assert route("проверь ленды")[0] == "get_landing_monitor"
    assert route("проверь LP_001")[0] == "check_landing_now"
