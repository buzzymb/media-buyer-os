"""Статистика: ручной импорт CSV (Meta / трекер / партнёрка), сопоставление объявлений с креативами,
агрегирование, Creative Performance Analytics и прозрачное ранжирование.

Принципы:
- данные источников хранятся раздельно (StatRow.source) и не суммируются между собой;
- расходы/показы/клики берутся из Meta, конверсии — из выбранного источника конверсий (трекер или партнёрка),
  и только по объявлениям, для которых есть сопоставление ad_id → креатив;
- небольшая выборка не считается доказательством: категория и уверенность выводятся из объёма данных.
"""
from __future__ import annotations

import csv
import io
import math
import re
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from ..models import AdCreativeMap, AppSetting, Creative, ImportBatch, Landing, StatRow

SOURCES = {"meta", "tracker", "affiliate"}
BASE_METRICS = ["spend", "impressions", "reach", "clicks", "link_clicks", "video_views", "video_p25", "video_p50",
                "video_p75", "video_p100", "thruplays", "lpv", "unique_visitors", "form_starts", "leads",
                "registrations", "ftd", "revenue"]
PRIMARY_METRICS = {"cpa_ftd": ("CPA FTD", "lower"), "cpl": ("CPL", "lower"), "profit": ("Profit", "higher"),
                   "roi": ("ROI", "higher"), "cpa_reg": ("CPA регистрации", "lower"), "roas": ("ROAS", "higher")}

# Синонимы заголовков (Meta Ads Manager, Keitaro, Binom, партнёрки; ru/en)
HEADER_ALIASES = {
    "day": ["day", "date", "дата", "день", "reporting starts", "начало отчетности", "начало отчётности"],
    "account": ["account", "account name", "аккаунт", "рекламный аккаунт", "название аккаунта"],
    "campaign_id": ["campaign id", "id кампании", "campaign_id", "кампания id"],
    "adset_id": ["ad set id", "adset id", "id группы объявлений", "adset_id"],
    "ad_id": ["ad id", "id объявления", "ad_id", "sub_id_1", "subid1", "sub1", "external_id", "creative_id"],
    "ad_name": ["ad name", "название объявления", "ad_name", "ad"],
    "creative_code": ["creative", "creative code", "креатив", "код креатива", "creative_code"],
    "landing_code": ["landing", "landing code", "лендинг", "код лендинга", "landing_code", "lander"],
    "geo": ["country", "geo", "страна", "гео"],
    "device": ["device", "device type", "устройство", "платформа устройства"],
    "spend": ["amount spent (usd)", "amount spent", "spend", "потраченная сумма (usd)", "потраченная сумма", "расход", "cost"],
    "impressions": ["impressions", "показы"],
    "reach": ["reach", "охват"],
    "clicks": ["clicks (all)", "clicks", "клики (все)", "клики"],
    "link_clicks": ["link clicks", "клики по ссылке", "outbound clicks"],
    "video_views": ["3-second video plays", "video plays", "воспроизведения видео в течение 3 секунд", "video views"],
    "video_p25": ["video plays at 25%", "воспроизведения видео до 25%"],
    "video_p50": ["video plays at 50%", "воспроизведения видео до 50%"],
    "video_p75": ["video plays at 75%", "воспроизведения видео до 75%"],
    "video_p100": ["video plays at 100%", "воспроизведения видео до 100%"],
    "thruplays": ["thruplays", "thruplay"],
    "lpv": ["landing page views", "просмотры целевой страницы", "lpv"],
    "unique_visitors": ["unique clicks", "uniques", "unique visitors", "уникальные"],
    "form_starts": ["form starts", "начало заполнения формы"],
    "leads": ["leads", "лиды", "lead"],
    "registrations": ["registrations", "regs", "регистрации", "reg", "sign ups"],
    "ftd": ["ftd", "ftds", "first deposits", "депозиты", "first time deposits", "sales", "conversions"],
    "revenue": ["revenue", "доход", "payout", "выручка", "income"],
}
CODE_IN_NAME = re.compile(r"(?<![A-Za-z])([A-Z]{2}_\d{2,4}(?:_v\d+)?)(?![\d])")
LANDING_IN_NAME = re.compile(r"(?<![A-Za-z])(LP_[A-Z0-9_]+?)(?=$|[\s|/\-])")


def _num(v) -> float:
    if v is None:
        return 0.0
    s = str(v).strip().replace(" ", "").replace(" ", "")
    if s in {"", "-", "—"}:
        return 0.0
    s = s.replace("$", "").replace("R$", "").replace("€", "").replace("%", "")
    if s.count(",") == 1 and s.count(".") == 0:
        s = s.replace(",", ".")
    s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return 0.0


def _date(v) -> date | None:
    if not v:
        return None
    s = str(v).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def detect_mapping(headers: list[str]) -> dict:
    norm = {h: h.strip().lower() for h in headers}
    mapping = {}
    for field, aliases in HEADER_ALIASES.items():
        for h, n in norm.items():
            if n in aliases and h not in mapping.values():
                mapping[field] = h
                break
    return mapping


def _row_key(*parts) -> tuple:
    return tuple(str(p).strip().lower() if p not in (None, "") else "" for p in parts)


def _read_xlsx(content: bytes):
    """Первый лист Excel → (заголовки, строки-словари). Ищем строку заголовков среди первых 15 строк."""
    from openpyxl import load_workbook

    ws = load_workbook(io.BytesIO(content), read_only=True, data_only=True).worksheets[0]
    rows = [["" if v is None else (v.isoformat() if hasattr(v, "isoformat") else str(v)) for v in r] for r in ws.iter_rows(values_only=True)]
    hdr_i = 0
    for i, r in enumerate(rows[:15]):
        if len(detect_mapping([c for c in r if c])) >= 2:
            hdr_i = i
            break
    headers = [h.strip() for h in rows[hdr_i]] if rows else []
    data = [dict(zip(headers, r)) for r in rows[hdr_i + 1:] if any(c.strip() for c in r)]
    return headers, data


def import_csv(db: Session, content: bytes | str, *, source: str, filename: str = "upload.csv",
               mapping: dict | None = None, is_test: bool = False) -> dict:
    if source not in SOURCES:
        raise ValueError(f"source должен быть одним из {sorted(SOURCES)}")
    if isinstance(content, bytes) and (content[:2] == b"PK" or filename.lower().endswith((".xlsx", ".xlsm"))):
        headers, reader = _read_xlsx(content)
    else:
        text = content.decode("utf-8-sig", errors="replace") if isinstance(content, bytes) else content
        sample = text[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(io.StringIO(text), dialect=dialect)
        headers = reader.fieldnames or []
    m = {**detect_mapping(headers), **(mapping or {})}
    if not any(k in m for k in ("ad_id", "ad_name", "creative_code", "landing_code")):
        raise ValueError("Не найдено ни одного идентификатора (ad_id / ad_name / creative_code / landing_code). "
                         f"Колонки файла: {headers}")
    batch = ImportBatch(source=source, filename=filename, mapping=m, is_test=is_test)
    db.add(batch)
    db.flush()
    n = replaced = 0
    unknown_codes = set()
    known_codes = {c for (c,) in db.query(Creative.code).all()}
    # Повторная загрузка того же отчёта не задваивает цифры: строка с тем же ключом из прошлых загрузок заменяется.
    existing: dict[tuple, list[StatRow]] = {}
    for r in db.query(StatRow).filter(StatRow.source == source, StatRow.is_test.is_(is_test), StatRow.batch_id != batch.id):
        existing.setdefault(_row_key(r.day, r.campaign_id, r.adset_id, r.ad_id, r.ad_name, r.creative_code, r.landing_code, r.geo, r.device), []).append(r)
    for row in reader:
        metrics = {k: _num(row.get(m[k])) for k in BASE_METRICS if k in m}
        if not any(metrics.values()):
            continue
        ad_name = (row.get(m["ad_name"]) or "").strip() if "ad_name" in m else None
        code = (row.get(m["creative_code"]) or "").strip() if "creative_code" in m else None
        lcode = (row.get(m["landing_code"]) or "").strip() if "landing_code" in m else None
        if not code and ad_name:
            mm = CODE_IN_NAME.search(ad_name)
            code = mm.group(1) if mm else None
        if not lcode and ad_name:
            ml = LANDING_IN_NAME.search(ad_name)
            lcode = ml.group(1) if ml else None
        if code and code not in known_codes:
            unknown_codes.add(code)
        sr = StatRow(batch_id=batch.id, source=source, day=_date(row.get(m.get("day", ""))),
                     account=row.get(m["account"]) if "account" in m else None,
                     campaign_id=row.get(m["campaign_id"]) if "campaign_id" in m else None,
                     adset_id=row.get(m["adset_id"]) if "adset_id" in m else None,
                     ad_id=(row.get(m["ad_id"]) or "").strip() or None if "ad_id" in m else None,
                     ad_name=ad_name, creative_code=code or None, landing_code=lcode or None,
                     geo=(row.get(m["geo"]) or "").strip().upper()[:8] or None if "geo" in m else None,
                     device=row.get(m["device"]) if "device" in m else None, metrics=metrics, is_test=is_test)
        for old_row in existing.pop(_row_key(sr.day, sr.campaign_id, sr.adset_id, sr.ad_id, sr.ad_name, sr.creative_code,
                                             sr.landing_code, sr.geo, sr.device), []):
            db.delete(old_row)
            replaced += 1
        db.add(sr)
        n += 1
    batch.rows = n
    db.flush()
    auto = auto_map_ads(db)
    return {"batch_id": batch.id, "rows": n, "replaced": replaced, "mapping": m, "unknown_creative_codes": sorted(unknown_codes),
            "auto_mapped_ads": auto, "is_test": is_test}


def auto_map_ads(db: Session) -> int:
    """Предложить сопоставление ad_id → креатив по коду в названии объявления (требует подтверждения)."""
    n = 0
    rows = db.query(StatRow.ad_id, StatRow.creative_code, StatRow.landing_code).filter(
        StatRow.ad_id.isnot(None), StatRow.creative_code.isnot(None)).distinct().all()
    for ad_id, code, lcode in rows:
        if not db.query(AdCreativeMap).filter_by(ad_id=ad_id).first():
            db.add(AdCreativeMap(ad_id=ad_id, creative_code=code, landing_code=lcode, method="ad_name", confirmed=False))
            n += 1
    db.flush()
    return n


def get_primary_metric(db: Session) -> str:
    row = db.get(AppSetting, "primary_metric")
    return row.value if row and row.value in PRIMARY_METRICS else "cpa_ftd"


def set_primary_metric(db: Session, metric: str) -> None:
    if metric not in PRIMARY_METRICS:
        raise ValueError(f"Допустимые метрики: {list(PRIMARY_METRICS)}")
    db.merge(AppSetting(key="primary_metric", value=metric))


def conversion_source(db: Session) -> str:
    row = db.get(AppSetting, "conversion_source")
    return row.value if row and row.value in {"tracker", "affiliate", "meta"} else "tracker"


def derive(m: dict) -> dict:
    g = lambda k: float(m.get(k, 0) or 0)  # noqa: E731
    spend, imp, clicks, lc = g("spend"), g("impressions"), g("clicks"), g("link_clicks")
    leads, regs, ftd, rev = g("leads"), g("registrations"), g("ftd"), g("revenue")
    div = lambda a, b: (a / b) if b else None  # noqa: E731
    d = dict(m)
    d.update({
        "cpm": div(spend * 1000, imp), "ctr": div(clicks * 100, imp), "link_ctr": div(lc * 100, imp),
        "cpc": div(spend, lc or clicks), "cpl": div(spend, leads), "cpa_reg": div(spend, regs),
        "cpa_ftd": div(spend, ftd), "profit": (rev - spend) if (rev or spend) else None,
        "roi": div((rev - spend) * 100, spend) if rev else None, "roas": div(rev, spend) if rev else None,
        "cr_click_reg": div(regs * 100, lc or clicks), "cr_click_lead": div(leads * 100, lc or clicks),
        "cr_lead_ftd": div(ftd * 100, leads), "cr_reg_ftd": div(ftd * 100, regs), "cr_lpv_reg": div(regs * 100, g("lpv")),
        "hook_rate": div(g("video_views") * 100, imp), "hold_p50": div(g("video_p50") * 100, g("video_views")),
        "hold_p100": div(g("video_p100") * 100, g("video_views")),
    })
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in d.items()}


def _sum(rows: list[StatRow]) -> dict:
    out: dict = defaultdict(float)
    for r in rows:
        for k, v in (r.metrics or {}).items():
            out[k] += v or 0
    return dict(out)


def _ad_map(db: Session) -> dict[str, AdCreativeMap]:
    return {m.ad_id: m for m in db.query(AdCreativeMap).all()}


def _resolve(row: StatRow, admap: dict) -> tuple[str | None, str | None, str]:
    """Креатив/лендинг строки и способ сопоставления."""
    if row.ad_id and row.ad_id in admap:
        m = admap[row.ad_id]
        return m.creative_code, m.landing_code, "confirmed" if m.confirmed else m.method
    if row.creative_code or row.landing_code:
        return row.creative_code, row.landing_code, "column" if row.creative_code else "ad_name"
    return None, None, "none"


def grouped(db: Session, *, by: str = "creative", date_from: date | None = None, date_to: date | None = None,
            geo: str | None = None, include_test: bool = True) -> dict:
    """Агрегировать: Meta-метрики и конверсии выбранного источника — раздельно, затем объединить по ключу."""
    conv_src = conversion_source(db)
    admap = _ad_map(db)
    creatives = {c.code: c for c in db.query(Creative).all()}
    q = db.query(StatRow)
    if date_from:
        q = q.filter(StatRow.day >= date_from)
    if date_to:
        q = q.filter(StatRow.day <= date_to)
    if geo:
        q = q.filter(StatRow.geo == geo.upper())
    if not include_test:
        q = q.filter(StatRow.is_test.is_(False))
    buckets: dict[str, dict[str, list[StatRow]]] = defaultdict(lambda: defaultdict(list))
    mapping_quality: dict[str, set] = defaultdict(set)
    days: dict[str, set] = defaultdict(set)
    unmapped = defaultdict(float)
    for r in q.all():
        code, lcode, how = _resolve(r, admap)
        c = creatives.get(code) if code else None
        key = {"creative": code, "landing": lcode, "combo": f"{code}|{lcode}" if code and lcode else None,
               "approach": (c.approach.name if c and c.approach else None) if code else None,
               "format": (c.format if c else None), "geo": r.geo, "account": r.account, "device": r.device,
               "version": f"{c.parent_id or c.id}:v{c.version}" if c else None, "all": "Всего", "approach_geo": (f"{c.approach.name}|{r.geo}" if c and c.approach and r.geo else None),
               "source": r.source, "campaign": r.campaign_id}.get(by)
        if not key:
            unmapped[r.source] += (r.metrics or {}).get("spend", 0) + (r.metrics or {}).get("ftd", 0)
            continue
        buckets[key][r.source].append(r)
        mapping_quality[key].add(how)
        if r.day:
            days[key].add(r.day)
    out = []
    for key, by_src in buckets.items():
        meta = _sum(by_src.get("meta", []))
        conv = _sum(by_src.get(conv_src, [])) if conv_src != "meta" else {}
        combined = {k: meta.get(k, 0) for k in BASE_METRICS if k in meta and k not in {"leads", "registrations", "ftd", "revenue"}}
        conv_from = conv if conv_src != "meta" else meta
        for k in ("leads", "registrations", "ftd", "revenue"):
            if k in conv_from:
                combined[k] = conv_from[k]
        out.append({"key": key, "metrics": derive(combined),
                    "by_source": {s: derive(_sum(rs)) for s, rs in by_src.items()},
                    "sources": sorted(by_src), "mapping": sorted(mapping_quality[key]),
                    "days": len(days[key]), "first_day": min(days[key]).isoformat() if days[key] else None,
                    "last_day": max(days[key]).isoformat() if days[key] else None,
                    "has_test_data": any(r.is_test for rs in by_src.values() for r in rs)})
    out.sort(key=lambda x: -(x["metrics"].get("spend") or 0))
    return {"by": by, "conversion_source": conv_src, "items": out,
            "unmapped_rows_note": ("Есть строки без сопоставления с креативом/лендингом — они не учтены"
                                   if unmapped else None)}


def daily_series(db: Session, creative_code: str) -> list[dict]:
    admap = _ad_map(db)
    per_day: dict[date, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for r in db.query(StatRow).filter(StatRow.day.isnot(None)).all():
        code, _, _ = _resolve(r, admap)
        if code == creative_code:
            per_day[r.day][r.source].append(r)
    conv_src = conversion_source(db)
    series = []
    for d in sorted(per_day):
        meta = _sum(per_day[d].get("meta", []))
        conv = _sum(per_day[d].get(conv_src, []))
        m = {**{k: v for k, v in meta.items() if k not in {"leads", "registrations", "ftd", "revenue"}},
             **{k: conv[k] for k in ("leads", "registrations", "ftd", "revenue") if k in conv}}
        series.append({"day": d.isoformat(), **derive(m)})
    return series


# ---------------- Ranking ----------------

def wilson(successes: float, n: float, z: float = 1.96) -> tuple[float, float]:
    if n <= 0:
        return 0.0, 0.0
    p = successes / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    adj = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (centre - adj) / denom), min(1.0, (centre + adj) / denom)


def _pct_rank(values: list[float], v: float | None, higher_better: bool = True) -> float | None:
    vals = [x for x in values if x is not None]
    if v is None or not vals:
        return None
    below = sum(1 for x in vals if x < v) + 0.5 * sum(1 for x in vals if x == v)
    p = below / len(vals)
    return round((p if higher_better else 1 - p) * 100, 1)


def rank_creatives(db: Session, *, primary: str | None = None, min_conversions: int = 5,
                   confirmed_conversions: int = 30, failed_conversions: int = 15, outdated_days: int = 60,
                   geo: str | None = None, date_from: date | None = None, date_to: date | None = None) -> dict:
    primary = primary or get_primary_metric(db)
    label, direction = PRIMARY_METRICS[primary]
    data = grouped(db, by="creative", geo=geo, date_from=date_from, date_to=date_to)["items"]
    conv_key = "ftd" if primary in {"cpa_ftd", "roi", "profit", "roas"} else ("leads" if primary == "cpl" else "registrations")
    pool = {k: [d["metrics"].get(k) for d in data] for k in ("ctr", "link_ctr", "hook_rate", "hold_p50", "cr_click_reg", "cpa_ftd", primary)}
    today = date.today()
    ranked = []
    for d in data:
        m = d["metrics"]
        conv = m.get(conv_key) or 0
        clicks = m.get("link_clicks") or m.get("clicks") or 0
        series = daily_series(db, d["key"])
        attention = _pct_rank(pool["ctr"], m.get("ctr"))
        hook = _pct_rank(pool["hook_rate"], m.get("hook_rate"))
        engagement = _pct_rank(pool["link_ctr"], m.get("link_ctr"))
        hold = _pct_rank(pool["hold_p50"], m.get("hold_p50"))
        conversion = _pct_rank(pool["cr_click_reg"], m.get("cr_click_reg"))
        acquisition = _pct_rank(pool[primary], m.get(primary), higher_better=(direction == "higher"))
        lo, hi = wilson(conv, clicks) if clicks else (0.0, 0.0)
        confidence = min(100.0, round(100 * (1 - math.exp(-conv / 12)), 1)) if conv else 0.0
        daily_primary = [s.get(primary) for s in series if s.get(primary) is not None]
        stability = None
        if len(daily_primary) >= 4 and statistics.mean(daily_primary):
            cv = statistics.pstdev(daily_primary) / abs(statistics.mean(daily_primary))
            stability = round(max(0.0, 100 - cv * 100), 1)
        fatigue = None
        ctrs = [s.get("ctr") for s in series if s.get("ctr") is not None]
        if len(ctrs) >= 6:
            k = max(2, len(ctrs) // 3)
            first, last = statistics.mean(ctrs[:k]), statistics.mean(ctrs[-k:])
            fatigue = round(max(0.0, (first - last) / first * 100), 1) if first else None
        dq_issues = []
        if "meta" not in d["sources"]:
            dq_issues.append("нет данных Meta (расходы/показы)")
        if conversion_source(db) not in d["sources"]:
            dq_issues.append("нет данных источника конверсий")
        if not any(x in d["mapping"] for x in ("confirmed", "column")):
            dq_issues.append("сопоставление объявлений по названию не подтверждено")
        if d["has_test_data"]:
            dq_issues.append("включены ТЕСТОВЫЕ данные")
        data_quality = max(0, 100 - 25 * len(dq_issues))
        last = date.fromisoformat(d["last_day"]) if d["last_day"] else None
        age = (today - last).days if last else None

        primary_val = m.get(primary)
        better_than_median = None
        vals = [x for x in pool[primary] if x is not None]
        if primary_val is not None and vals:
            med = statistics.median(vals)
            better_than_median = primary_val < med if direction == "lower" else primary_val > med
        why = []
        med_cpa = statistics.median([x for x in pool["cpa_ftd"] if x]) if primary == "cpa_ftd" and [x for x in pool["cpa_ftd"] if x] else None
        if conv == 0 and med_cpa and (m.get("spend") or 0) >= 3 * med_cpa:
            category = "failed"
            why.append(f"0 конверсий при расходе {m.get('spend'):.0f} ≥ 3× медианного CPA ({med_cpa:.0f})")
        elif conv < min_conversions:
            category = "insufficient"
            why.append(f"{conv:.0f} конверсий ({conv_key}) < {min_conversions}: выборка мала, вывод преждевременен")
        elif age is not None and age > outdated_days and better_than_median:
            category = "retest"
            why.append(f"хороший результат, но последние данные {age} дн. назад — требуется повторная проверка")
        elif age is not None and age > outdated_days:
            category = "outdated"
            why.append(f"последние данные {age} дн. назад")
        elif better_than_median and conv >= confirmed_conversions and data_quality >= 75:
            category = "confirmed"
            why.append(f"{label} лучше медианы при {conv:.0f} конверсиях и качестве данных {data_quality}")
        elif better_than_median:
            category = "promising"
            reasons = []
            if conv < confirmed_conversions:
                reasons.append(f"конверсий {conv:.0f} < {confirmed_conversions}")
            if data_quality < 75:
                reasons.append(f"качество данных {data_quality} < 75")
            why.append(f"{label} лучше медианы, но для подтверждения не хватает: {', '.join(reasons)}")
        elif conv < failed_conversions:
            category = "insufficient"
            why.append(f"{label} хуже медианы, но {conv:.0f} конверсий < {failed_conversions} — нельзя считать тест неудачным")
        else:
            category = "failed"
            why.append(f"{label} хуже медианы при достаточной выборке ({conv:.0f} конверсий)")
        if fatigue and fatigue > 30:
            why.append(f"признаки выгорания: CTR упал на {fatigue}%")
        why += [f"качество данных: {x}" for x in dq_issues]
        ranked.append({
            "creative": d["key"], "category": category, "primary_metric": primary, "primary_value": primary_val,
            "conversions": conv, "spend": m.get("spend"),
            "scores": {"attention": attention, "hook": hook, "engagement": engagement, "hold": hold,
                       "conversion": conversion, "acquisition_cost": acquisition, "confidence": confidence,
                       "stability": stability, "fatigue": fatigue, "data_quality": data_quality},
            "conversion_rate_ci95": [round(lo * 100, 2), round(hi * 100, 2)] if clicks else None,
            "explanation": why, "days": d["days"], "last_day": d["last_day"]})
    order = {"confirmed": 0, "promising": 1, "retest": 2, "insufficient": 3, "outdated": 4, "failed": 5}
    ranked.sort(key=lambda r: (order[r["category"]], -(r["scores"]["acquisition_cost"] or 0)))
    return {"primary_metric": primary, "primary_label": label, "conversion_source": conversion_source(db),
            "items": ranked,
            "method": ("Оценки — процентили среди креативов с данными (0–100). Категория учитывает объём конверсий, "
                       "давность и качество данных. CTR и CPC не определяют рейтинг сами по себе.")}


def creative_stats(db: Session, code: str) -> dict:
    g = grouped(db, by="creative")
    item = next((i for i in g["items"] if i["key"] == code), None)
    if not item:
        return {"creative": code, "has_data": False, "note": "Статистики по креативу нет (или объявления не сопоставлены)"}
    return {"creative": code, "has_data": True, "conversion_source": g["conversion_source"], **item,
            "daily": daily_series(db, code)}


def landing_stats(db: Session, code: str | None = None) -> dict:
    g = grouped(db, by="landing")
    items = [i for i in g["items"] if code in (None, i["key"])]
    known = {l.code for l in db.query(Landing).all()}
    for i in items:
        i["in_library"] = i["key"] in known
    return {"conversion_source": g["conversion_source"], "items": items,
            "note": "Конверсия лендингов сравнима только при похожем трафике (GEO, источник, креатив) и достаточной выборке."}


FUNNEL_STEPS = [("impressions", "Показы"), ("link_clicks", "Клики"), ("lpv", "Просмотры ленда"), ("leads", "Лиды"),
                ("registrations", "Регистрации"), ("ftd", "Депозиты (FTD)")]


def funnel_totals(db: Session, *, geo: str | None = None, date_from: date | None = None, date_to: date | None = None) -> dict:
    """Общая воронка: сколько дошло до каждого шага и какой % перешёл со шага на шаг."""
    g = grouped(db, by="all", geo=geo, date_from=date_from, date_to=date_to)
    m = g["items"][0]["metrics"] if g["items"] else {}
    if not m.get("link_clicks") and m.get("clicks"):
        m = {**m, "link_clicks": m["clicks"]}
    steps, prev = [], None
    spend = m.get("spend") or 0
    for k, name in FUNNEL_STEPS:
        v = m.get(k)
        if v is None or (v == 0 and k in {"lpv", "leads"}):
            continue
        steps.append({"key": k, "name": name, "value": v,
                      "from_prev_pct": round(v * 100 / prev["value"], 2) if prev and prev["value"] else None,
                      "cost_per": round(spend / v, 2) if v and spend else None})
        prev = steps[-1]
    weakest = None
    cand = [s for s in steps[1:] if s["from_prev_pct"] is not None and s["key"] != "link_clicks"]
    if cand:
        weakest = min(cand, key=lambda s: s["from_prev_pct"])["name"]
    return {"steps": steps, "spend": spend, "revenue": m.get("revenue"), "profit": m.get("profit"), "roi": m.get("roi"),
            "weakest_step": weakest, "conversion_source": g["conversion_source"],
            "has_test_data": any(i["has_test_data"] for i in g["items"]),
            "note": "Расходы и показы — из Meta, лиды/реги/депы — из выбранного источника конверсий."}


def rank_landings(db: Session, *, geo: str | None = None, date_from: date | None = None, date_to: date | None = None,
                  min_clicks: int = 200, min_regs: int = 20) -> dict:
    """Рейтинг лендингов по конверсии клик→рега (с доверительным интервалом) и рега→деп."""
    items = grouped(db, by="landing", geo=geo, date_from=date_from, date_to=date_to)["items"]
    known = {l.code: l for l in db.query(Landing).all()}
    rows = []
    for i in items:
        m = i["metrics"]
        clicks = m.get("link_clicks") or m.get("clicks") or 0
        regs, ftd = m.get("registrations") or 0, m.get("ftd") or 0
        lo, hi = wilson(regs, clicks) if clicks else (0.0, 0.0)
        rows.append({"landing": i["key"], "name": known[i["key"]].name if i["key"] in known else None, "in_library": i["key"] in known,
                     "clicks": clicks, "registrations": regs, "ftd": ftd, "spend": m.get("spend"),
                     "cr_click_reg": m.get("cr_click_reg"), "cr_reg_ftd": m.get("cr_reg_ftd"), "cpa_ftd": m.get("cpa_ftd"),
                     "ci95": [round(lo * 100, 2), round(hi * 100, 2)] if clicks else None,
                     "enough": clicks >= min_clicks and regs >= min_regs, "has_test_data": i["has_test_data"], "explanation": []})
    enough = [r for r in rows if r["enough"]]
    best = max(enough, key=lambda r: r["cr_click_reg"] or 0) if enough else None
    for r in rows:
        if not r["enough"]:
            r["verdict"] = "мало данных"
            r["explanation"].append(f"{r['clicks']:.0f} кликов и {r['registrations']:.0f} рег — нужно хотя бы {min_clicks} кликов и {min_regs} рег")
        elif r is best:
            r["verdict"] = "лидер"
            r["explanation"].append(f"лучшая конверсия клик→рега: {r['cr_click_reg']:.2f}% (95% интервал {r['ci95'][0]}–{r['ci95'][1]}%)")
        elif best and r["ci95"] and best["ci95"] and r["ci95"][1] >= best["ci95"][0]:
            r["verdict"] = "на уровне лидера"
            r["explanation"].append(f"интервалы пересекаются с {best['landing']}: разница может быть случайной")
        else:
            r["verdict"] = "хуже лидера"
            if best:
                r["explanation"].append(f"конверсия {r['cr_click_reg']:.2f}% против {best['cr_click_reg']:.2f}% у {best['landing']}, и разница не случайна")
        if not r["in_library"]:
            r["explanation"].append("этого ленда нет в библиотеке — добавь, чтобы видеть его версии")
        if r["has_test_data"]:
            r["explanation"].append("в данных есть ТЕСТОВЫЕ строки")
    order = {"лидер": 0, "на уровне лидера": 1, "хуже лидера": 2, "мало данных": 3}
    rows.sort(key=lambda r: (order[r["verdict"]], -(r["cr_click_reg"] or 0)))
    return {"items": rows, "note": "Сравнивай ленды при похожем трафике (тот же GEO, источник, креативы). Выбрать лидера можно только при достаточной выборке."}


def available_filters(db: Session) -> dict:
    from sqlalchemy import func
    lo, hi = db.query(func.min(StatRow.day), func.max(StatRow.day)).one()
    geos = sorted({g for (g,) in db.query(StatRow.geo).distinct() if g})
    return {"date_min": lo.isoformat() if lo else None, "date_max": hi.isoformat() if hi else None, "geos": geos,
            "sources": sorted({s for (s,) in db.query(StatRow.source).distinct()})}
