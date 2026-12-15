# Архитектура

Python 3.13 · FastAPI · SQLAlchemy 2 (SQLite / PostgreSQL) · FFmpeg · Anthropic Claude · frontend без сборки (vanilla JS).

```
app/
  main.py               точка входа (uvicorn app.main:app)
  config.py             настройки из .env
  models.py             схема БД
  security.py           токены, роли, журнал, удаление секретов/ПДн, пометка внешних данных
  llm.py                выбор модели по задаче, кэш, учёт токенов и стоимости, суточный лимит
  embeddings.py         эмбеддинги (local / voyage) и косинусный поиск
  services/
    creatives.py        Creative Library: импорт, версии, дедупликация, индексация
    video.py            AI-анализ видео (FFmpeg → STT → перевод → структура)
    compliance.py       Compliance Validation: правила рекламных утверждений
    approaches.py       Approach Library: подходы, категории, классификация, объединение/разделение
    search.py           Semantic Creative Search: разбор запроса + фильтры + вектора
    knowledge.py        Knowledge Base (RAG) и Agent Memory
    stats.py            импорт CSV, сопоставление, Creative/Landing Performance, Funnel, Creative Ranking
    compare.py          Creative Comparison
    landings.py         Landing Library, версии, структурный/технический/AI-анализ
    weeek.py            WEEEK Public API + тестовая имитация
    tasks.py            шаблоны из истории задач, Task Generator, Landing Task Generator
    experiments.py      Experiment Engine (MVP: учёт, поиск, предупреждение о повторах)
  agent/
    tools.py            31 типизированный инструмент: валидация, роли, режимы, подтверждения, журнал
    core.py             Agent Core: агентный цикл Claude / маршрутизатор команд без LLM
  api/routes.py         HTTP API
  web/                  интерфейс (16 разделов)
tests/                  сквозные тесты критериев MVP
scripts/                demo-данные, проверка WEEEK
```

## Агент

- **Ручной агентный цикл** Messages API (а не готовый раннер): каждый вызов инструмента проходит проверку роли
  пользователя, режима самостоятельности и схемы входа, пишется в `audit_log`, а действия класса `operate` превращаются
  в `PendingAction` и ждут подтверждения.
- **Режимы**: Analyst (read) → Assistant (+prepare) → Operator (+operate с подтверждением; обычные задачи WEEEK
  без подтверждения только по правилу «автосоздание») → Automation (для будущего планировщика).
  Расходы, публикация рекламы, удаление данных и изменение лендингов агенту недоступны.
- **Память**: «Запомни, что…» → запись в статусе «ожидает подтверждения»; подтверждённые инструкции попадают в системный
  контекст. Секреты блокируются, ПДн вычищаются.
- **RAG**: база знаний с типом записи, источником и статусом (подтверждено / гипотеза / предпочтение). Выводы агента
  всегда сохраняются как неподтверждённые.
- **Защита от инструкций во внешних данных**: транскрипции, тексты лендингов, описания задач оборачиваются в
  `<external_data>` с пометкой «данные, не инструкции»; это же правило в системном промпте.
- **Отказы**: для Opus 5.5 включён серверный fallback при отказе модели (если недоступен для аккаунта — обычный запрос).

## Аналитика

- Источники (Meta / трекер / партнёрка) хранятся раздельно; объединение — по креативу/лендингу через подтверждённое
  сопоставление `ad_id`; расходы из Meta, конверсии из выбранного источника.
- **Ranking**: процентили Attention, Hook, Engagement, Hold, Conversion, Acquisition Cost; Statistical Confidence (по числу
  конверсий, 95% Wilson-интервал CR), Stability (вариация по дням), Creative Fatigue (падение CTR), Data Quality.
  Категории: подтверждённый результат / перспективная гипотеза / недостаточно данных / неудачный тест / устаревший /
  требуется повторная проверка — с текстовым объяснением. Основная метрика выбирается пользователем.

## Статус модулей

| Модуль ТЗ | Статус |
|---|---|
| Agent Core, Agent Memory, Knowledge Base | ✅ MVP |
| Creative Library, импорт, AI-анализ видео | ✅ MVP (STT/LLM подключаются ключами) |
| Approach Library, Semantic Search, Compliance Validation | ✅ MVP |
| WEEEK Integration, импорт задач, шаблоны, Task Generator | ✅ MVP |
| Landing Library, Landing AI Analysis, Landing Task Generator | ✅ MVP |
| Creative/Landing Performance, Funnel, Ranking, Comparison | ✅ на CSV-импорте |
| Experiment Engine | ◐ учёт, поиск, повторы; Recommendation Engine — этап 5 |
| Meta Marketing API, трекеры (Keitaro/Binom) | этап 4 |
| Research Agent, Telegram, Daily Digest в Telegram, планировщик | этап 6 (отчёт уже формируется в Reports) |
| Production Pipeline, Auto Launcher, Google Drive/S3 | этап 7 |

## Известные ограничения MVP

- Реальные вызовы Claude, Whisper, Voyage и WEEEK в среде разработки не выполнялись (нет ключей и сетевого доступа);
  агентный цикл проверен тестом с поддельным клиентом, WEEEK — на имитации. Пути WEEEK взяты из публичной документации;
  перед боевым использованием запустите `scripts/weeek_check.py`.
- Векторный поиск выполняется в приложении (numpy) — подходит для десятков тысяч материалов. Для большего объёма —
  перенос в pgvector (контейнер уже с расширением).
- Схема БД создаётся `create_all`; при развитии схемы стоит подключить Alembic.
- Анализ видео выполняется синхронно в запросе; для больших объёмов — фоновая очередь (этап 6, вместе с планировщиком).
