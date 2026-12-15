"""Импорт исторических задач WEEEK → библиотека шаблонов; Task Generator (креативы и лендинги)."""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date, timedelta

from sqlalchemy.orm import Session

from .. import llm
from ..config import settings
from ..models import Approach, AssignmentRule, Creative, Landing, TaskDraft, TaskTemplate, WeeekTask
from ..security import scrub, untrusted
from . import experiments, stats, weeek
from .compliance import check_text
from .creatives import GEO_LANG
from .knowledge import memory_prompt_block, search_kb
from .search import parse_query, search_approaches, search_creatives

# ---------------- Шаблоны из истории ----------------

KIND_RULES = [("landing_fix", ["исправ", "баг", "fix", "мобильн", "адаптац верст", "скорост"]),
              ("landing", ["лендинг", "ленд", "landing", "прелендинг", "преленд", "верстк"]),
              ("adaptation", ["адаптац", "перевод", "локализ", "озвучк"]),
              ("creative_image", ["статик", "баннер", "картинк", "изображен"]),
              ("creative_video", ["креатив", "ролик", "видео", "монтаж", "крео"])]
KIND_NAMES = {"creative_video": "Видеокреатив", "creative_image": "Статичный креатив", "adaptation": "Адаптация материала",
              "landing": "Новый лендинг", "landing_fix": "Доработка лендинга", "other": "Прочее"}
DEFAULT_SECTIONS = {
    "creative_video": ["Цель", "GEO и язык", "Подход", "Количество и формат", "Продолжительность", "Сценарные требования",
                       "Требования к оформлению", "Референсы", "Исходные материалы", "Требования площадки",
                       "Критерии готовности", "Гипотеза и ожидаемый результат"],
    "creative_image": ["Цель", "GEO и язык", "Подход", "Количество и размеры", "Текст на изображении",
                       "Требования к оформлению", "Референсы", "Требования площадки", "Критерии готовности"],
    "adaptation": ["Исходный материал", "Целевой язык и GEO", "Что адаптировать", "Права на материал", "Критерии готовности"],
    "landing": ["Цель", "GEO и язык", "Структура блоков", "Дизайн-система", "Тексты", "Формы и CTA",
                "Юридическая информация и предупреждения", "Технические требования", "Критерии готовности", "План проверки"],
    "landing_fix": ["Исходный лендинг и версия", "Описание проблемы", "Данные, подтверждающие проблему", "Перечень изменений",
                    "Критерии готовности", "План проверки", "Метрики эксперимента"],
}


MISSING_RU = {"geo": "GEO", "approach": "подход", "assignee": "исполнитель", "project_id": "проект WEEEK",
              "column_id": "колонка WEEEK", "landing_code": "код ленда", "format": "формат"}

def task_kind(text: str) -> str:
    t = text.lower()
    for kind, words in KIND_RULES:
        if any(w in t for w in words):
            return kind
    return "other"


HEADER_RE = re.compile(r"^\s*(?:#{1,4}\s*|\*\*|<b>|<strong>)?([А-ЯA-ZЁ][^:\n]{2,60}?)(?:\*\*|</b>|</strong>)?\s*:\s*$|^\s*#{1,4}\s*(.+)$", re.M)


def _sections(description: str) -> list[str]:
    text = re.sub(r"<br\s*/?>|</p>", "\n", description or "")
    text = re.sub(r"<[^>]+>", "", text)
    out = []
    for m in HEADER_RE.finditer(text):
        h = (m.group(1) or m.group(2) or "").strip(" *#")
        if 2 < len(h) < 60:
            out.append(h)
    return out


TEMPLATE_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["templates", "terminology", "observations"],
    "properties": {
        "templates": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                 "required": ["kind", "name", "title_pattern", "sections", "body", "excluded_instructions"],
                                                 "properties": {"kind": {"type": "string"}, "name": {"type": "string"},
                                                                "title_pattern": {"type": "string"},
                                                                "sections": {"type": "array", "items": {"type": "string"}},
                                                                "body": {"type": "string"},
                                                                "excluded_instructions": {"type": "array", "items": {"type": "string"}}}}},
        "terminology": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["term", "meaning"],
                                                   "properties": {"term": {"type": "string"}, "meaning": {"type": "string"}}}},
        "observations": {"type": "array", "items": {"type": "string"}},
    },
}


def build_templates(db: Session) -> dict:
    """Проанализировать импортированные задачи и подготовить ЧЕРНОВИКИ шаблонов (сохраняются после проверки пользователем)."""
    q = db.query(WeeekTask)
    if settings.weeek_live:
        q = q.filter(WeeekTask.is_test.is_(False))
    tasks = q.all()
    if not tasks:
        return {"created": 0, "note": "Сначала импортируйте задачи WEEEK"}
    groups: dict[str, list[WeeekTask]] = {}
    for t in tasks:
        groups.setdefault(task_kind(t.title + " " + t.description[:300]), []).append(t)
    created, stats_out = 0, {}
    terminology, observations = [], []
    for kind, items in groups.items():
        sec_counter = Counter(s for t in items for s in dict.fromkeys(_sections(t.description)))
        common = [s for s, n in sec_counter.most_common(20) if n >= max(2, len(items) // 3)]
        title_words = Counter(w for t in items for w in re.findall(r"[A-Za-zА-Яа-яЁё]{3,}", t.title.lower()))
        durations = []
        for t in items:
            if t.due and t.raw.get("createdAt"):
                try:
                    d = (date.fromisoformat(str(t.due)[:10]) - date.fromisoformat(str(t.raw["createdAt"])[:10])).days
                    if 0 <= d < 60:
                        durations.append(d)
                except ValueError:
                    pass
        stats_out[kind] = {"tasks": len(items), "common_sections": common,
                           "typical_days": sorted(durations)[len(durations) // 2] if durations else None,
                           "title_words": [w for w, _ in title_words.most_common(8)]}
        sections = common or DEFAULT_SECTIONS.get(kind, ["Цель", "Описание", "Критерии готовности"])
        body = "\n".join(f"## {s}\n{{{{{_slug(s)}}}}}\n" for s in sections)
        notes = "Черновик на основе истории задач (эвристика). Проверьте перед утверждением."
        if settings.llm_enabled:
            try:
                sample = "\n\n---\n\n".join(f"Название: {t.title}\nОписание:\n{scrub(t.description)[:2500]}" for t in items[:12])
                data = llm.complete_json(
                    db, purpose="template_extract", schema=TEMPLATE_SCHEMA,
                    system=("Ты помогаешь рекламной команде составить шаблоны ТЗ по их прошлым задачам. Выдели повторяющуюся "
                            "структуру, формулировки и терминологию. Не переносить в шаблон ошибочные, устаревшие или нарушающие "
                            "рекламные требования инструкции (например, обход модерации, фейковые отзывы, имитацию знаменитостей) — "
                            "перечисли их в excluded_instructions. Отвечай по-русски."),
                    prompt=f"Тип задач: {KIND_NAMES.get(kind, kind)}\n" + untrusted("weeek_tasks", sample))
                for tpl in data["templates"][:2]:
                    db.add(TaskTemplate(name=tpl["name"], kind=kind, title_pattern=tpl["title_pattern"], sections=tpl["sections"],
                                        body=tpl["body"], source_task_ids=[t.weeek_id for t in items[:12]], status="draft",
                                        notes="Исключено: " + "; ".join(tpl["excluded_instructions"]) if tpl["excluded_instructions"] else "LLM-черновик"))
                    created += 1
                terminology += data["terminology"]
                observations += data["observations"]
                continue
            except Exception as e:  # noqa: BLE001
                notes += f" (LLM недоступен: {e})"[:200]
        db.add(TaskTemplate(name=f"{KIND_NAMES.get(kind, kind)} (по истории)", kind=kind,
                            title_pattern="{GEO} | {Подход} | {Формат} x{Количество}" if kind.startswith("creative") else "{Лендинг} | {Суть}",
                            sections=sections, body=body, source_task_ids=[t.weeek_id for t in items[:20]], status="draft", notes=notes))
        created += 1
    db.flush()
    return {"created": created, "by_kind": stats_out, "terminology": terminology, "observations": observations,
            "note": "Шаблоны сохранены как черновики. Утвердите или отредактируйте их в разделе WEEEK → Шаблоны."}


def _slug(s: str) -> str:
    return re.sub(r"\W+", "_", s.lower()).strip("_")


def get_template(db: Session, kind: str) -> TaskTemplate | None:
    return (db.query(TaskTemplate).filter_by(kind=kind, status="approved").order_by(TaskTemplate.id.desc()).first())


# ---------------- Task Generator ----------------

FORBIDDEN_REQUEST = re.compile(
    r"(?i)(дипфейк|deepfake|фейков\w* (интервью|отзыв)|ложн\w+ (интервью|отзыв)|от имени (президента|знаменит|звезд)|"
    r"чтобы (модерац\w*|модератор\w*) не|обойти модерац|обход модерац|клоак|cloak|подделать|выдать за реальн)")
COUNT_WORDS = {"один": 1, "одн": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5, "шесть": 6, "семь": 7,
               "восемь": 8, "девять": 9, "десять": 10}


def _count(text: str) -> int:
    m = re.search(r"\b(\d{1,2})\s*(?:шт|креатив|ролик|видео|вариант|баннер|статик|материал|крео)", text.lower())
    if m:
        return int(m.group(1))
    for w, n in COUNT_WORDS.items():
        if re.search(rf"\b{w}\w*\s+(креатив|ролик|видео|вариант|баннер|статик|материал|крео|верси)", text.lower()):
            return n
    return 1


def _duration(text: str) -> str | None:
    m = re.search(r"(\d{1,3})\s*(сек|с\b|секунд)", text.lower())
    if m:
        return f"до {m.group(1)} секунд"
    m = re.search(r"(\d{1,2})\s*(мин)", text.lower())
    return f"до {m.group(1)} минут" if m else None


def _assign(db: Session, kind: str, geo: str | None, fmt: str | None) -> AssignmentRule | None:
    rules = db.query(AssignmentRule).order_by(AssignmentRule.priority.desc()).all()
    for r in rules:
        if r.task_kind in ("*", kind) and r.geo in ("*", (geo or "").upper()) and r.format in ("*", fmt or ""):
            return r
    return None


def _deadline(days: int) -> str:
    d = date.today()
    added = 0
    while added < days:
        d += timedelta(days=1)
        if d.weekday() < 5:
            added += 1
    return d.isoformat()


BRIEF_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["title", "goal", "script_requirements", "design_requirements", "acceptance_criteria", "hypothesis",
                 "expected_results", "platform_requirements"],
    "properties": {k: {"type": "string"} for k in ["title", "goal", "script_requirements", "design_requirements",
                                                    "acceptance_criteria", "hypothesis", "expected_results",
                                                    "platform_requirements"]},
}
BRIEF_SYSTEM = """Ты — креативный стратег рекламной команды. Подготовь ТЗ по запросу и контексту (прошлые креативы, статистика,
эксперименты, инструкции команды). Правила:
- Не придумывай характеристики продукта и рекламные утверждения, которых нет в контексте. Если нужны факты о продукте — напиши
  «уточнить у байера».
- Никаких ложных интервью, вымышленных рекомендаций знаменитостей и неавторизованной имитации личности. Формат «интервью» —
  только постановочный с актёрами/реальными клиентами с согласием, без выдачи за реальное интервью публичного лица.
- Не предлагай способы обхода модерации и вводящие в заблуждение элементы. Без гарантий дохода.
- Опирайся на данные: ссылайся на коды креативов и экспериментов. Гипотеза — проверяемая, с метрикой.
- Пиши по-русски, конкретно и кратко, в стиле команды."""


def prepare_creative_task(db: Session, request: str, *, user_id: int | None = None, overrides: dict | None = None) -> dict:
    overrides = overrides or {}
    if FORBIDDEN_REQUEST.search(request):
        return {"error": "Запрос содержит недопустимое требование (фейковые интервью/отзывы, имитация личности, обход "
                         "модерации или клоакинг). Такие задачи агент не готовит.", "blocked": True}
    kind = overrides.get("kind") or task_kind(request)
    if kind in {"landing", "landing_fix"}:
        return prepare_landing_task(db, request, user_id=user_id, overrides=overrides)
    if kind == "other":
        kind = "creative_video"
    steps: list[dict] = []
    parsed = parse_query(request)
    # 1. GEO и язык
    geo = (overrides.get("geo") or parsed.get("geo") or "").upper() or None
    language = overrides.get("language") or parsed.get("language") or (GEO_LANG.get(geo) if geo else None)
    steps.append({"step": "GEO и язык", "result": f"{geo or 'не указано'} / {language or 'не указано'}"})
    ref = db.query(Creative).filter_by(code=parsed.get("ref_code")).first() if parsed.get("ref_code") else None
    if ref:
        geo, language = geo or ref.geo, language or ref.language
    # 2. Подход
    approach = None
    if overrides.get("approach_id"):
        approach = db.get(Approach, int(overrides["approach_id"]))
    elif ref and ref.approach:
        approach = ref.approach
    else:
        cands = search_approaches(db, request, limit=3)
        if cands and cands[0]["score"] > 0.2:
            approach = db.get(Approach, cands[0]["id"])
    steps.append({"step": "Подход", "result": approach.name if approach else "не определён — нужно уточнение"})
    fmt = overrides.get("format") or parsed.get("format_hint") or (ref.format if ref else None)
    count = int(overrides.get("count") or _count(request))
    duration = overrides.get("duration") or _duration(request) or (f"до {int(ref.duration_sec)} секунд" if ref and ref.duration_sec else None)
    # 3. Релевантные прошлые креативы
    filters = {"geo": geo}
    if approach:
        filters["approach_id"] = approach.id
    found = search_creatives(db, request, filters=filters, limit=8)["results"]
    if len(found) < 3:  # у многих креативов подход ещё не подтверждён — расширяем поиск по GEO
        extra = search_creatives(db, request + (f" {approach.name}" if approach else ""), filters={"geo": geo}, limit=8)["results"]
        found += [e for e in extra if e["code"] not in {f["code"] for f in found}]
    if ref and ref.code not in [f["code"] for f in found]:
        found.insert(0, {"code": ref.code, "title": ref.title, "rights_status": ref.rights_status})
    steps.append({"step": "Прошлые креативы", "result": [f["code"] for f in found]})
    # 4. Статистика
    ranking = {r["creative"]: r for r in stats.rank_creatives(db, geo=geo)["items"]}
    perf = [{"code": f["code"], "category": ranking[f["code"]]["category"], "primary": ranking[f["code"]]["primary_value"],
             "conversions": ranking[f["code"]]["conversions"]} for f in found if f["code"] in ranking]
    steps.append({"step": "Статистика", "result": perf or "нет статистики по найденным креативам"})
    # 5. История экспериментов
    exp_hist = experiments.history(db, geo=geo, approach=approach.name if approach else None)[:8]
    steps.append({"step": "Эксперименты", "result": [f"{e['code']}: {e['hypothesis'][:80]} → {e['conclusion'] or e['status']}" for e in exp_hist]})
    # 6–7. Референсы и права
    refs, rights_warnings = [], []
    order = {"confirmed": 0, "promising": 1, "retest": 2}
    for f in sorted(found, key=lambda x: order.get(ranking.get(x["code"], {}).get("category"), 9)):
        c = db.query(Creative).filter_by(code=f["code"]).first()
        if not c:
            continue
        if c.rights_status in {"restricted", "expired"}:
            rights_warnings.append(f"{c.code}: права {c.rights_status} — не использовать как исходник")
            continue
        if c.rights_status == "unknown":
            rights_warnings.append(f"{c.code}: права не подтверждены — только как референс структуры, не как исходник")
        refs.append({"code": c.code, "title": c.title, "category": ranking.get(c.code, {}).get("category", "нет данных"),
                     "rights": c.rights_status, "file": bool(c.file_path)})
        if len(refs) >= 4:
            break
    steps.append({"step": "Права", "result": rights_warnings or "ок"})
    # 8. Требования (память + база знаний + подход)
    kb = search_kb(db, f"{request} {approach.name if approach else ''} требования правила", limit=5)
    memory = memory_prompt_block(db)
    # 9. Гипотеза
    best = next((r for r in refs if r["category"] in {"confirmed", "promising"}), None)
    hypothesis = overrides.get("hypothesis") or (
        f"Новые варианты подхода «{approach.name}» для {geo} с основой на {best['code']} дадут {stats.PRIMARY_METRICS[stats.get_primary_metric(db)][0]} "
        f"не хуже текущего лучшего результата" if approach and best else
        f"Проверить подход «{approach.name if approach else 'уточнить'}» для {geo or 'GEO'}: сравнить с текущими креативами по "
        f"{stats.PRIMARY_METRICS[stats.get_primary_metric(db)][0]}")
    # 10. Шаблон
    tpl = get_template(db, kind)
    sections = tpl.sections if tpl else DEFAULT_SECTIONS.get(kind, DEFAULT_SECTIONS["creative_video"])
    steps.append({"step": "Шаблон", "result": tpl.name if tpl else "стандартный (утверждённых шаблонов нет)"})
    # 11–13. Проект, исполнитель, дедлайн
    rule = _assign(db, kind, geo, fmt)
    deadline = overrides.get("due") or _deadline(rule.default_days if rule else 3)
    steps.append({"step": "Исполнитель", "result": rule.assignee_name if rule else "правило не найдено — назначьте вручную"})

    title = f"{geo or 'GEO?'} | {approach.name if approach else 'подход?'} | {fmt or 'формат?'} x{count}"
    if ref:
        title = f"{ref.code} → новая версия | {geo or ref.geo}"
    brief = {
        "title": title, "goal": f"Подготовить {count} шт. материалов для теста гипотезы",
        "script_requirements": (approach.instructions if approach and approach.instructions else "уточнить по подходу"),
        "design_requirements": "по стандартам команды" + (f"; формат: {fmt}" if fmt else ""),
        "acceptance_criteria": "соответствие ТЗ; язык и субтитры проверены носителем; нет неподтверждённых утверждений; "
                               "формат и длительность соблюдены; файлы загружены в задачу",
        "hypothesis": hypothesis, "expected_results": "результаты фиксируются в эксперименте по основной метрике",
        "platform_requirements": (approach.platform_limits if approach and approach.platform_limits else
                                  "правила рекламы Meta: без гарантий дохода, без имитации публичных лиц, без вводящих в заблуждение элементов"),
    }
    method = "heuristic"
    if settings.llm_enabled:
        try:
            ctx = {"request": request, "geo": geo, "language": language, "approach": approach.name if approach else None,
                   "approach_description": approach.description if approach else None,
                   "approach_instructions": approach.instructions if approach else None, "format": fmt, "count": count,
                   "duration": duration, "references": refs, "performance": perf, "experiments": exp_hist,
                   "rights_warnings": rights_warnings, "template_sections": sections,
                   "knowledge": [{"kind": k["kind"], "title": k["title"], "body": k["body"][:400], "status": k["epistemic_status"]} for k in kb]}
            ref_details = []
            for r in refs[:3]:
                c = db.query(Creative).filter_by(code=r["code"]).first()
                ref_details.append({"code": c.code, "description": (c.analysis or {}).get("description"),
                                    "transcript": ((c.transcript or {}).get("translation_ru") or (c.transcript or {}).get("text") or "")[:1500]})
            data = llm.complete_json(db, purpose="task_brief", schema=BRIEF_SCHEMA, system=BRIEF_SYSTEM + "\n\n" + memory,
                                     prompt=json.dumps(ctx, ensure_ascii=False, default=str) + "\n" +
                                     untrusted("reference_creatives", json.dumps(ref_details, ensure_ascii=False)))
            brief.update(data)
            method = "llm"
        except Exception as e:  # noqa: BLE001
            steps.append({"step": "LLM", "result": f"недоступен: {e}"[:200]})
    flags = check_text(" ".join(str(v) for v in brief.values()))["flags"]
    payload = {
        "kind": kind, "title": brief["title"], "geo": geo, "language": language,
        "approach": approach.name if approach else None, "approach_id": approach.id if approach else None,
        "goal": brief["goal"], "count": count, "format": fmt, "duration": duration,
        "script_requirements": brief["script_requirements"], "design_requirements": brief["design_requirements"],
        "references": refs, "source_materials": [r["code"] for r in refs if r["rights"] in {"owned", "licensed"} and r["file"]],
        "acceptance_criteria": brief["acceptance_criteria"], "platform_requirements": brief["platform_requirements"],
        "hypothesis": brief["hypothesis"], "expected_results": brief["expected_results"],
        "assignee": {"id": rule.assignee_weeek_id, "name": rule.assignee_name} if rule else None,
        "project_id": rule.project_id if rule else None, "board_id": rule.board_id if rule else None,
        "column_id": rule.column_id if rule else None, "due": deadline, "priority": overrides.get("priority", "medium"),
        "rights_warnings": rights_warnings, "compliance_flags": flags, "sections": sections,
        "knowledge_sources": [f"KB#{k['id']} ({k['epistemic_status']})" for k in kb[:3]],
        "auto_create_allowed": bool(rule and rule.auto_create), "method": method,
    }
    payload["description"] = render_description(payload)
    draft = TaskDraft(kind=kind, request_text=request, payload=payload, is_test=not settings.weeek_live, created_by=user_id)
    db.add(draft)
    db.flush()
    missing = [k for k in ("geo", "approach", "assignee", "project_id", "column_id") if not payload.get(k)]
    return {"draft_id": draft.id, "payload": payload, "steps": steps, "missing": missing,
            "next": "Проверьте черновик и подтвердите создание задачи в WEEEK" + (
                f". Не хватает: {', '.join(MISSING_RU.get(x, x) for x in missing)}" if missing else "")}


def prepare_landing_task(db: Session, request: str, *, user_id: int | None = None, overrides: dict | None = None,
                         landing_code: str | None = None) -> dict:
    overrides = overrides or {}
    if FORBIDDEN_REQUEST.search(request):
        return {"error": "Запрос содержит недопустимое требование (клоакинг/обход модерации/имитация личности).", "blocked": True}
    kind = overrides.get("kind") or ("landing_fix" if task_kind(request) == "landing_fix" else "landing")
    m = re.search(r"\bLP_[A-Z]{2}_\d{3}\b", request)
    landing = db.query(Landing).filter_by(code=landing_code or (m.group(0) if m else None)).first()
    lv = landing.versions[-1] if landing and landing.versions else None
    geo = (overrides.get("geo") or (landing.geo if landing else None) or parse_query(request).get("geo") or "").upper() or None
    issues = (lv.analysis or {}).get("issues", []) if lv else []
    focus = request.lower()
    if "мобил" in focus:
        issues = [i for i in issues if i["area"] in {"mobile", "tech"}] or issues
    elif "техн" in focus:
        issues = [i for i in issues if i["area"] == "tech"] or issues
    lstats = stats.landing_stats(db, landing.code)["items"] if landing else []
    if landing:
        from .monitor import last_check
        lc = last_check(db, landing.id)
        if lc and lc.alerts:
            issues = [{"area": "tech", "problem": a, "evidence": f"автопроверка {lc.checked_at:%Y-%m-%d %H:%M}", "severity": "high" if not lc.ok else "medium",
                       "fix": "проверить и исправить"} for a in lc.alerts] + list(issues)
    rule = _assign(db, kind, geo, None)
    changes = "\n".join(f"- [{i['severity']}] {i['problem']} → {i['fix']}" for i in issues) or "- уточнить перечень изменений"
    evidence = "\n".join(f"- {i['problem']}: {i['evidence']}" for i in issues[:15]) or "- данных анализа нет: сначала выполните analyze_landing"
    title = f"{landing.code if landing else 'Лендинг'} v{lv.version if lv else '?'} | " + ("Исправления" if kind == "landing_fix" else "Новый лендинг") + (f" | {geo}" if geo else "")
    payload = {
        "kind": kind, "title": title, "geo": geo, "landing": landing.code if landing else None,
        "landing_version": lv.version if lv else None, "landing_url": landing.url if landing else None,
        "problem": request, "evidence": evidence, "changes": changes,
        "stats": lstats[0]["metrics"] if lstats else None,
        "acceptance_criteria": "все пункты исправлены; страница проходит повторный analyze_landing без high-замечаний; "
                               "версия до изменений сохранена в библиотеке",
        "test_plan": "повторный технический анализ; проверка на 3 мобильных устройствах; формы — только в тестовом режиме, без реальных заявок",
        "metrics": "CR клик→регистрация, CR регистрация→FTD, LPV/клик; сравнение версий при сопоставимом трафике",
        "assignee": {"id": rule.assignee_weeek_id, "name": rule.assignee_name} if rule else None,
        "project_id": rule.project_id if rule else None, "board_id": rule.board_id if rule else None,
        "column_id": rule.column_id if rule else None, "due": overrides.get("due") or _deadline(rule.default_days if rule else 3),
        "priority": overrides.get("priority", "medium"), "auto_create_allowed": bool(rule and rule.auto_create),
        "note": "Опубликованные страницы не изменяются без разрешения пользователя.",
    }
    payload["description"] = render_landing_description(payload)
    draft = TaskDraft(kind=kind, request_text=request, payload=payload, is_test=not settings.weeek_live, created_by=user_id)
    db.add(draft)
    db.flush()
    missing = [k for k in ("landing", "assignee", "project_id", "column_id") if not payload.get(k)]
    return {"draft_id": draft.id, "payload": payload, "missing": missing,
            "next": "Проверьте черновик и подтвердите создание задачи" + (f". Не хватает: {', '.join(MISSING_RU.get(x, x) for x in missing)}" if missing else "")}


def render_description(p: dict) -> str:
    refs = "\n".join(f"- {r['code']} — {r['title']} (результат: {r['category']}, права: {r['rights']})" for r in p["references"]) or "- нет"
    warn = "\n".join(f"- {w}" for w in p["rights_warnings"] + [f"{f['issue']}: «{f['match']}»" for f in p["compliance_flags"]])
    return f"""**Цель:** {p['goal']}
**GEO / язык:** {p['geo'] or '—'} / {p['language'] or '—'}
**Подход:** {p['approach'] or '—'}
**Количество:** {p['count']}  **Формат:** {p['format'] or '—'}  **Продолжительность:** {p['duration'] or '—'}

## Сценарные требования
{p['script_requirements']}

## Требования к оформлению
{p['design_requirements']}

## Референсы
{refs}

## Исходные материалы
{', '.join(p['source_materials']) or 'нет подтверждённых по правам исходников'}

## Требования рекламной платформы
{p['platform_requirements']}

## Критерии готовности
{p['acceptance_criteria']}

## Гипотеза
{p['hypothesis']}

## Ожидаемые результаты эксперимента
{p['expected_results']}
{('## Предупреждения' + chr(10) + warn) if warn else ''}
---
_Задача подготовлена Media Buyer Brain. Дедлайн: {p['due']}._"""


def render_landing_description(p: dict) -> str:
    return f"""**Лендинг:** {p['landing'] or '—'} (версия {p['landing_version'] or '—'}) {p['landing_url'] or ''}
**GEO:** {p['geo'] or '—'}

## Описание проблемы
{p['problem']}

## Данные, подтверждающие проблему
{p['evidence']}

## Перечень изменений
{p['changes']}

## Критерии готовности
{p['acceptance_criteria']}

## План проверки
{p['test_plan']}

## Метрики эксперимента
{p['metrics']}

_{p['note']}_"""


def create_in_weeek(db: Session, draft: TaskDraft, edits: dict | None = None) -> dict:
    """Создать задачу в WEEEK по черновику. Вызывается только после подтверждения/разрешающего правила."""
    if draft.status == "created":
        return {"weeek_task_id": draft.weeek_task_id, "url": draft.weeek_url, "already_created": True}
    p = {**draft.payload, **(edits or {})}
    if edits and any(k in edits for k in ("goal", "script_requirements", "references")) and "description" not in edits:
        p["description"] = render_description(p) if draft.kind.startswith(("creative", "adaptation")) else render_landing_description(p)
    if not p.get("column_id"):
        raise weeek.WeeekError("Не указана колонка WEEEK (column_id). Настройте правило назначения или укажите вручную.")
    api = weeek.client(db)
    body = {"title": p["title"][:250], "description": p["description"], "type": "action",
            "priority": weeek.PRIORITY.get(p.get("priority") or "medium", 1),
            "boardColumnId": int(p["column_id"]) if str(p["column_id"]).isdigit() else p["column_id"],
            "dueDate": p.get("due")}
    if p.get("project_id"):
        body["projectId"] = int(p["project_id"]) if str(p["project_id"]).isdigit() else p["project_id"]
    if p.get("assignee"):
        body["assignees"] = [p["assignee"]["id"]]
    try:
        t = api.create_task(body)
    except weeek.WeeekError as e:
        draft.status, draft.error = "failed", str(e)
        raise
    tid = str(t.get("id"))
    if p.get("assignee") and not t.get("assignees"):
        try:
            api.add_assignee(tid, p["assignee"]["id"])
        except weeek.WeeekError:
            pass
    url = api.task_url(t)
    draft.status, draft.weeek_task_id, draft.weeek_url, draft.payload = "created", tid, url, p
    db.add(WeeekTask(weeek_id=tid, project_id=str(p.get("project_id") or ""), board_id=str(p.get("board_id") or ""),
                     column_id=str(p["column_id"]), title=p["title"], description=p["description"],
                     assignees=[p["assignee"]["id"]] if p.get("assignee") else [], due=p.get("due"), raw=t,
                     created_by_agent=True, is_test=api.is_test))
    for r in p.get("references", []):
        c = db.query(Creative).filter_by(code=r["code"]).first()
        if c:
            from .creatives import add_link
            add_link(db, c, "weeek_task", tid, "референс в задаче")
    db.flush()
    return {"weeek_task_id": tid, "url": url, "test_mode": api.is_test,
            "note": "ТЕСТОВЫЙ РЕЖИМ: задача создана в локальной имитации WEEEK, не в реальном аккаунте" if api.is_test else None}
