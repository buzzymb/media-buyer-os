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
