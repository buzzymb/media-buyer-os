"""Compliance Validation: детерминированная проверка рекламных утверждений (до и независимо от LLM).

Правила намеренно консервативны: находка — это сигнал на ручную проверку, а не вердикт.
"""
from __future__ import annotations

import re

RULES: list[tuple[str, str, str, re.Pattern]] = [
    ("income_guarantee", "Гарантия дохода / прибыли", "high", re.compile(
        r"(?i)(гарантир\w* (доход|прибыл|заработ)|guarante\w* (income|profit|returns?)|"
        r"(renda|lucro|ganho)s? garantid|ganhos? garantid|ganancias? garantizad|sem risco|без риска|risk[- ]free|sin riesgo)")),
    ("specific_earnings", "Конкретные суммы заработка", "medium", re.compile(
        r"(?i)((заработ\w*|earn\w*|ganh\w*|ganar\w*|lucr\w*)\D{0,25}(R\$|\$|€|₽|USD|BRL)?\s?\d[\d.,\s]{2,})")),
    ("get_rich", "Обещание быстрого обогащения", "high", re.compile(
        r"(?i)(быстро разбогат|get rich|fique rico|ficar rico|hacerse rico|dinheiro fácil|dinero fácil|лёгкие деньги|легкие деньги|easy money)")),
    ("celebrity", "Упоминание одобрения публичной персоной", "high", re.compile(
        r"(?i)(рекоменду\w+ .{0,40}(звезд|знаменит|президент|министр)|recomenda\w* .{0,40}(famos|president|ministr)|"
        r"endorsed by|celebrity|celebridade|famoso revela|famosa revela)")),
    ("fake_news_format", "Имитация новостного/официального источника", "medium", re.compile(
        r"(?i)(экстренн\w+ новост|breaking news|urgente:|plantão|governo (libera|aprova)|banco central (aprova|libera))")),
    ("medical", "Медицинские утверждения", "medium", re.compile(
        r"(?i)(вылеч\w+|cura (definitiva|garantida)|cures?|emagre\w+ \d+ ?kg|похуде\w+ на \d+)")),
    ("urgency_pressure", "Давление срочностью", "low", re.compile(
        r"(?i)(только сегодня|осталось \d+ мест|últimas vagas|só hoje|only today|últimos lugares)")),
]


def check_claims(text: str, segments: list[dict] | None = None) -> list[dict]:
    flags: list[dict] = []
    seen = set()
    sources = segments or [{"start": None, "end": None, "text": text or ""}]
    for seg in sources:
        for rule_id, title, severity, pat in RULES:
            for m in pat.finditer(seg.get("text") or ""):
                key = (rule_id, m.group(0).lower())
                if key in seen:
                    continue
                seen.add(key)
                tc = f"{seg['start']:.1f}-{seg['end']:.1f}" if seg.get("start") is not None else ""
                flags.append({"rule": rule_id, "issue": title, "match": m.group(0)[:160], "timecode": tc,
                              "severity": severity, "source": "rules", "needs_review": True})
    return flags


def check_text(text: str) -> dict:
    flags = check_claims(text)
    return {"status": "needs_review" if flags else "no_flags", "flags": flags,
            "note": "Автоматическая проверка по правилам. Отсутствие флагов не означает соответствие требованиям."}
