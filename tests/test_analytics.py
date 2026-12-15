from datetime import date


def test_landing_ranking_and_funnel():
    from app.db import SessionLocal
    from app.services import stats
    meta = "Day,Ad name,Amount spent (USD),Impressions,Link clicks\n" + "".join(
        f"2026-12-0{d},ZZ_77{i} LP_QA_00{i},50,10000,{300 if i == 1 else 300}\n" for d in (1, 2) for i in (1, 2))
    trk = "Date,Ad name,Registrations,FTD,Revenue\n" + "".join(
        f"2026-12-0{d},ZZ_77{i} LP_QA_00{i},{60 if i == 1 else 20},{10 if i == 1 else 3},300\n" for d in (1, 2) for i in (1, 2))
    with SessionLocal() as db:
        stats.import_csv(db, meta.encode(), source="meta", filename="m.csv", is_test=True)
        stats.import_csv(db, trk.encode(), source="tracker", filename="t.csv", is_test=True)
        r = stats.rank_landings(db, date_from=date(2026, 12, 1), date_to=date(2026, 12, 2))
        by = {i["landing"]: i for i in r["items"]}
        assert by["LP_QA_001"]["verdict"] == "лидер"
        assert by["LP_QA_002"]["verdict"] == "хуже лидера"
        f = stats.funnel_totals(db, date_from=date(2026, 12, 1), date_to=date(2026, 12, 2))
        names = [s["key"] for s in f["steps"]]
        assert names[:2] == ["impressions", "link_clicks"] and "ftd" in names
        db.rollback()


def test_recommendations_and_experiment_flow():
    from datetime import date, timedelta
    from app.db import SessionLocal
    from app.services import experiments as exps, recommend
    with SessionLocal() as db:
        r = recommend.build(db, days=3650)
        assert isinstance(r["items"], list)
        for it in r["items"]:
            assert it["title"] and it["why"] and it["priority"] in {"high", "medium", "low"}
        if r["items"]:
            rid = r["items"][0]["id"]
            recommend.dismiss(db, rid)
            assert rid not in {x["id"] for x in recommend.build(db, days=3650)["items"]}
        out = exps.prepare(db, hypothesis="BR_101 лучше остальных", geo="BR", creative_code="BR_101", save=True)
        code = out["experiment"]["code"]
        exps.update(db, code, status="running")
        e = exps.update(db, code, start_date=(date.today() - timedelta(days=400)).isoformat())
        ev = exps.evaluate(db, code)
        assert ev["verdict"]
        done = exps.complete(db, code, "")
        assert done.status == "completed" and done.conclusion
        db.rollback()
