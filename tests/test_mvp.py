"""Сквозной тест критериев готовности MVP (раздел 37 ТЗ) в ТЕСТОВОМ РЕЖИМЕ.

Все данные здесь синтетические и помечены is_test; ничего не выдаётся за реальные результаты.
"""
from pathlib import Path

from tests.conftest import make_video

META_CSV = """Day,Ad ID,Ad name,Amount spent (USD),Impressions,Clicks (all),Link clicks,3-second video plays,Video plays at 50%,Landing page views
2026-12-01,111,BR_001 interview hook A,100,20000,400,300,6000,2500,250
2026-12-02,111,BR_001 interview hook A,120,22000,420,320,6100,2400,260
2026-12-01,222,BR_002 news style,100,25000,250,180,5000,1200,150
2026-12-02,222,BR_002 news style,110,26000,240,170,4800,1100,140
"""
TRACKER_CSV = """date;sub_id_1;regs;ftd;revenue
2026-12-01;111;40;12;600
2026-12-02;111;42;13;650
2026-12-01;222;20;3;150
2026-12-02;222;18;2;100
"""
LANDING_HTML = """<!doctype html><html lang="pt-BR"><head><title>Teste</title></head><body>
<header><h1>Aprenda a investir</h1></header>
<section id="hero"><h2>Comece hoje</h2><p>Ganhos garantidos de R$ 5.000 por mês sem risco.</p><a href="#f">Quero começar</a></section>
<section id="form"><form action="/lead" method="post"><input name="name" required><input name="phone" type="tel">
<button type="submit">Cadastrar</button></form></section><img src="a.png"></body></html>"""


def test_status(client):
    r = client.get("/api/status")
    assert r.status_code == 200
    j = r.json()
    assert j["test_mode"] is True
    assert j["integrations"]["weeek"]["mode"] == "test"


def test_auth_required(client):
    r = client.get("/api/status", headers={"Authorization": ""})
    assert r.status_code == 401


def test_approaches(client):
    r = client.post("/api/approaches", json={"name": "Интервью с экспертом", "description": "Постановочное интервью: ведущий задаёт вопросы эксперту о финансовой грамотности, формат entrevista", "geos": ["BR"], "formats": ["interview"],
                                             "instructions": "Вертикальное видео 9:16, субтитры, актёры с согласием"})
    assert r.json()["created"]
    r = client.post("/api/approaches", json={"name": "Новостной сюжет", "description": "Видео в стиле новостного репортажа о рынке, без имитации реальных СМИ", "geos": ["BR"]})
    assert r.json()["created"]
    # дубль не создаётся без подтверждения
    r = client.post("/api/approaches", json={"name": "Интервью с экспертом", "description": "Постановочное интервью"})
    assert r.json()["created"] is False and r.json()["possible_duplicates"]


def test_upload_and_analyze_video(client, tmp_root):
    v = make_video(tmp_root / "src" / "BR_001_interview_v1.mp4")
    with open(v, "rb") as f:
        r = client.post("/api/creatives/upload", files={"file": ("BR_001_interview_v1.mp4", f, "video/mp4")},
                        data={"title": "Интервью эксперт про инвестиции", "format": "interview", "performer": "Иван", "rights_status": "owned"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["creative"]["code"] == "BR_001"
    assert j["creative"]["geo"] == "BR" and j["creative"]["language"] == "pt"
    a = j["analysis"]
    assert a["video"]["scenes"] >= 3, a  # смена сцен определена
    assert a["video"]["method"] == "heuristic"
    assert "classification" in a and a["classification"]["candidates"]
    card = client.get("/api/creatives/BR_001").json()
    assert card["analysis"]["meta"]["orientation"] == "vertical"
    assert card["analysis"]["keyframes"]
    assert card["transcript"]["provider"] == "none"  # без STT честно помечено
    assert any("STT" in n for n in card["analysis"]["notes"])
    # повторный анализ неизменившегося файла пропускается
    r = client.post("/api/creatives/BR_001/analyze", json={})
    assert r.json()["video"]["skipped"] is True
    # дубликат файла не создаёт новый креатив
    with open(v, "rb") as f:
        r = client.post("/api/creatives/upload", files={"file": ("copy.mp4", f, "video/mp4")}, data={})
    assert r.json()["created"] is False


def test_script_creative_and_compliance(client):
    r = client.post("/api/creatives/upload", data={"title": "Новости рынка", "kind": "script", "geo": "BR", "format": "news",
                                                    "text_content": "Urgente: governo libera renda garantida de R$ 3000 para todos", "analyze": "true"})
    j = r.json()
    assert j["creative"]["code"] == "BR_002"
    flags = j["analysis"]["compliance"]["flags"]
    assert any(f["rule"] == "income_guarantee" for f in flags)


def test_local_import_and_versions(client, tmp_root):
    make_video(tmp_root / "import" / "batch1" / "BR_010_ugc_v2.mp4", seconds=3)
    r = client.post("/api/creatives/import/local", json={"folder": str(tmp_root / "import" / "batch1"), "analyze": False})
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 1
    r = client.post("/api/creatives/import/local", json={"folder": "/etc"})
    assert r.status_code == 400  # вне IMPORT_ROOTS
    r = client.post("/api/creatives/upload", data={"title": "BR_001 новая версия сценария", "kind": "script",
                                                    "text_content": "Новая версия хука", "parent_code": "BR_001", "analyze": "false"})
    assert r.json()["creative"]["code"].startswith("BR_001_v")
    assert r.json()["creative"]["version"] == 2


def test_semantic_search(client):
    r = client.get("/api/creatives", params={"q": "Найди все ролики в формате интервью"})
    res = r.json()
    assert res["applied_filters"]["kind"] == "video"
    assert res["results"][0]["code"] == "BR_001"
    r = client.get("/api/creatives", params={"q": "Покажи видео до двух минут на португальском"})
    j = r.json()
    assert j["applied_filters"]["max_duration"] == 120 and j["applied_filters"]["language"] == "pt"
    assert all(x["kind"] == "video" for x in j["results"])
    r = client.get("/api/creatives", params={"q": "Найди креативы, похожие на BR_001"})
    assert r.json()["mode"].startswith("похожие") and all(x["code"] != "BR_001" for x in r.json()["results"])
    r = client.get("/api/creatives", params={"q": "Какие материалы уже делал исполнитель Иван"})
    assert [x["code"] for x in r.json()["results"]] == ["BR_001"]


def test_stats_import_ranking_compare(client):
    r = client.post("/api/stats/import", files={"file": ("meta.csv", META_CSV, "text/csv")}, data={"source": "meta", "is_test": "true"})
    assert r.status_code == 200, r.text
    assert r.json()["rows"] == 4 and r.json()["auto_mapped_ads"] == 2
    r = client.post("/api/stats/import", files={"file": ("tracker.csv", TRACKER_CSV, "text/csv")}, data={"source": "tracker", "is_test": "true"})
    assert r.json()["rows"] == 4, r.text
    g = client.get("/api/stats/grouped", params={"by": "creative"}).json()
    br1 = next(i for i in g["items"] if i["key"] == "BR_001")
    assert br1["metrics"]["spend"] == 220 and br1["metrics"]["ftd"] == 25
    assert set(br1["sources"]) == {"meta", "tracker"}
    assert br1["by_source"]["meta"].get("ftd") is None  # источники не смешаны
    rank = client.get("/api/stats/ranking").json()
    by = {i["creative"]: i for i in rank["items"]}
    assert by["BR_002"]["category"] == "insufficient"  # 5 FTD — мало данных
    assert by["BR_001"]["category"] in {"promising", "confirmed"}
    assert any("ТЕСТОВЫЕ" in e for e in by["BR_001"]["explanation"])
    cmp = client.post("/api/creatives/compare", json={"codes": ["BR_001", "BR_002"]}).json()
    assert len(cmp["table"]) == 2
    assert any("эксперимент" in x for x in cmp["summary"]["limitations"])


def test_weeek_import_templates_and_task(client):
    st = client.get("/api/weeek/status").json()
    assert st["mode"] == "test"
    tree = client.get("/api/weeek/tree").json()
    col = tree["projects"][0]["boards"][0]["columns"][1]["id"]
    member = tree["members"][0]
    client.post("/api/weeek/rules", json={"task_kind": "*", "geo": "BR", "assignee_weeek_id": member["id"], "assignee_name": member["name"],
                                          "project_id": tree["projects"][0]["id"], "column_id": col, "default_days": 2})
    r = client.post("/api/weeek/import", json={})
    assert r.json()["test_mode"] is True
    r = client.post("/api/tasks/prepare", json={"request": "Поставь таск на три креатива под Бразилию в формате интервью"})
    assert r.status_code == 200, r.text
    j = r.json()
    p = j["payload"]
    assert p["geo"] == "BR" and p["language"] == "pt" and p["count"] == 3
    assert p["approach"] == "Интервью с экспертом"
    assert p["assignee"]["id"] == member["id"]
    assert any(ref["code"] == "BR_001" for ref in p["references"])
    assert "Гипотеза" in p["description"]
    r = client.post(f"/api/tasks/drafts/{j['draft_id']}/create", json={})
    assert r.status_code == 200, r.text
    created = r.json()
    assert created["weeek_task_id"].startswith("TEST-") and created["url"] and created["test_mode"] is True
    # импорт исторических задач и шаблоны
    r = client.post("/api/weeek/import", json={})
    assert r.json()["total"] >= 1
    r = client.post("/api/weeek/templates/build")
    assert r.json()["created"] >= 1
    tpl = client.get("/api/weeek/templates").json()[0]
    assert tpl["status"] == "draft"
    assert client.patch(f"/api/weeek/templates/{tpl['id']}", json={"status": "approved"}).json()["status"] == "approved"


def test_forbidden_task_blocked(client):
    r = client.post("/api/tasks/prepare", json={"request": "Поставь задачу на дипфейк интервью с президентом"})
    assert r.status_code == 400 and r.json()["detail"]["blocked"] is True


def test_landing(client):
    r = client.post("/api/landings", data={"name": "Тестовый лендинг BR", "geo": "BR", "language": "pt"},
                    files={"html_file": ("lp.html", LANDING_HTML, "text/html")})
    assert r.status_code == 200, r.text
    j = r.json()
    code = j["landing"]["code"]
    s = j["analysis"]["summary"]
    assert s["forms"] == 1 and "Quero começar" in s["ctas"]
    probs = " ".join(i["problem"] for i in j["analysis"]["issues"])
    assert "viewport" in probs
    assert any(f["rule"] == "income_guarantee" for f in j["analysis"]["claim_flags"])
    # новая версия не перезаписывает старую
    r = client.post(f"/api/landings/{code}/html", files={"html_file": ("lp2.html", LANDING_HTML.replace("Comece hoje", "Comece agora"), "text/html")})
    assert r.json()["version"] == 2
    d = client.get(f"/api/landings/{code}").json()
    assert [h["version"] for h in d["history"]] == [1, 2]
    cmpr = client.post("/api/landings/compare", json={"a": f"{code}@1", "b": f"{code}@2"}).json()
    assert "Comece agora" in cmpr["headings_added"]
    r = client.post("/api/tasks/prepare", json={"request": f"Подготовь задачу на мобильную адаптацию {code}", "kind": "landing_fix"})
    assert r.json()["payload"]["landing"] == code


def test_memory_and_kb(client):
    r = client.post("/api/agent/chat", json={"message": "Запомни, что задачи на видео нужно оформлять по шаблону: хук, тело, CTA"})
    j = r.json()
    assert j["engine"] == "router" and "Подтвердите" in j["reply"]
    mem = client.get("/api/memory").json()["items"]
    pend = next(i for i in mem if i["status"] == "pending")
    assert pend["category"] in {"task_style", "templates"}
    client.post(f"/api/memory/{pend['id']}/confirm", json={"approve": True})
    assert any(i["status"] == "confirmed" for i in client.get("/api/memory").json()["items"])
    r = client.post("/api/agent/chat", json={"message": "Запомни токен sk-ant-api03-abcdefghijklmnopqrstuvwxyz"})
    assert "секрет" in r.json()["reply"].lower()
    r = client.post("/api/knowledge", json={"kind": "rule", "title": "Субтитры обязательны", "body": "Во всех видео для BR субтитры на португальском", "source_type": "user", "verified": True})
    assert r.status_code == 200
    res = client.get("/api/knowledge", params={"q": "субтитры португальский"}).json()["results"]
    assert res and res[0]["title"] == "Субтитры обязательны"


def test_agent_router_and_history(client):
    r = client.post("/api/agent/chat", json={"message": "Найди все ролики в формате интервью"})
    j = r.json()
    assert "BR_001" in j["reply"]
    cid = j["conversation_id"]
    r = client.post("/api/agent/chat", json={"message": "Сравни BR_001 и BR_002", "conversation_id": cid})
    assert "Ограничения" in r.json()["reply"]
    msgs = client.get(f"/api/agent/conversations/{cid}").json()
    assert len(msgs) == 4
    audit = client.get("/api/audit").json()
    assert any(a["action"] == "tool:compare_creatives" for a in audit)


def test_modes_and_pending(client):
    from app.agent import tools as T
    from app.db import SessionLocal
    from app.models import TaskDraft, User
    with SessionLocal() as db:
        user = db.query(User).first()
        d = db.query(TaskDraft).filter_by(status="draft").first()
        ctx = T.ToolContext(db=db, user=user, mode="analyst", actor="agent")
        assert "режиме" in T.run_tool(ctx, "prepare_creative_task", {"request": "x"})["error"]
        ctx.mode = "operator"
        out = T.run_tool(ctx, "create_weeek_task", {"draft_id": d.id})
        assert out["status"] == "pending_confirmation"
        assert "error" in T.run_tool(ctx, "get_creative", {})  # валидация входа
        db.commit()
    pend = client.get("/api/agent/pending").json()
    pid = next(p["id"] for p in pend if p["status"] == "pending")
    r = client.post(f"/api/agent/pending/{pid}", json={"approve": True})
    assert r.status_code == 200, r.text
    assert r.json()["result"]["weeek_task_id"].startswith("TEST-")


def test_dashboard_and_report(client):
    d = client.get("/api/dashboard").json()
    assert d["counts"]["creatives"] >= 3
    assert d["report"]["db_contains_test_data"] is True
    assert "ТЕСТОВЫЕ" in d["report"]["note"]


def test_index(client):
    r = client.get("/")
    assert r.status_code == 200 and "Media Buyer" in r.text
