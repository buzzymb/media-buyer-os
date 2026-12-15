"""Заполнить базу ДЕМОНСТРАЦИОННЫМИ данными (тестовый режим).

Все записи помечаются is_test / «ТЕСТ» и не являются результатами реальных рекламных кампаний.
Запуск:  python scripts/seed_demo.py
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import SessionLocal, init_db  # noqa: E402
from app.models import AssignmentRule, Creative  # noqa: E402
from app.security import ensure_admin  # noqa: E402
from app.services import approaches, creatives, knowledge, landings, stats, video, weeek  # noqa: E402


def synth_video(path: Path, colors: list[str], seconds: int) -> Path:
    seg = max(1, seconds // len(colors))
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for c in colors:
        cmd += ["-f", "lavfi", "-i", f"color=c={c}:s=360x640:d={seg}"]
    cmd += ["-f", "lavfi", "-i", f"sine=frequency=330:duration={seg * len(colors)}"]
    n = len(colors)
    cmd += ["-filter_complex", "".join(f"[{i}:v]" for i in range(n)) + f"concat=n={n}:v=1:a=0[v]", "-map", "[v]", "-map", f"{n}:a",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)]
    subprocess.run(cmd, check=True)
    return path


def main() -> None:
    init_db()
    with SessionLocal() as db:
        ensure_admin(db)
        if db.query(Creative).filter_by(is_test=True).first():
            print("Демо-данные уже загружены")
            return
        a1, _ = approaches.create_approach(db, name="Интервью с экспертом", force=True, geos=["BR"], formats=["interview"],
                                           description="Постановочное интервью: ведущий и эксперт (актёры, с согласием) обсуждают финансовую грамотность. Формат entrevista.",
                                           instructions="9:16, хук в первые 3 секунды, субтитры PT-BR, без гарантий дохода",
                                           platform_limits="Без имитации реальных публичных лиц и СМИ")
        a2, _ = approaches.create_approach(db, name="UGC-отзыв", force=True, geos=["BR", "MX"], formats=["ugc"],
                                           description="Пользовательский формат: человек на селфи-камеру рассказывает о личном опыте с продуктом.")
        a3, _ = approaches.create_approach(db, name="Объясняющая анимация", force=True, geos=["BR"], formats=["motion"],
                                           description="Моушн-графика, объясняющая продукт по шагам, диктор за кадром.")
        tmp = Path(tempfile.mkdtemp())
        specs = [("BR_101", "ТЕСТ Интервью: как начать с малого", ["navy", "gray", "white", "navy"], 16, a1, "interview", "Ана"),
                 ("BR_102", "ТЕСТ UGC: мой первый месяц", ["orange", "yellow"], 10, a2, "ugc", "Педру"),
                 ("BR_103", "ТЕСТ Анимация: 3 шага", ["green", "teal", "lime", "olive", "green"], 20, a3, "motion", "Ана")]
        for code, title, colors, sec, ap, fmt, perf in specs:
            p = synth_video(tmp / f"{code}.mp4", colors, sec)
            c, _ = creatives.create_creative(db, title=title, kind="video", geo="BR", fmt=fmt, performer=perf, file_src=p,
                                             is_test=True, code=code, rights_status="owned", offer="ТЕСТ-оффер")
            c.approach_id = ap.id
            video.analyze_video(db, c)
        creatives.create_creative(db, title="ТЕСТ Сценарий: новостной хук", kind="script", geo="BR", fmt="news", is_test=True,
                                  text_content="Hook: Você sabia que 7 em cada 10 brasileiros não poupam? (данные уточнить у байера)",
                                  code="BR_104", rights_status="owned")
        html = (Path(__file__).parent / "demo_landing.html").read_text(encoding="utf-8")
        l, lv = landings.create_landing(db, name="ТЕСТ Лендинг BR", html=html, geo="BR", language="pt", page_type="landing", is_test=True)
        landings.analyze_version(db, l, lv)
        today = date.today()
        meta = ["Day,Ad ID,Ad name,Amount spent (USD),Impressions,Clicks (all),Link clicks,3-second video plays,Video plays at 50%,Landing page views"]
        trk = ["date,sub_id_1,landing,regs,ftd,revenue"]
        for i in range(14):
            d = (today - timedelta(days=14 - i)).isoformat()
            meta += [f"{d},9001,BR_101 interview A,{80 + i},{15000 + i * 300},{300 + i * 4},{220 + i * 3},{5200},{2100},{190}",
                     f"{d},9002,BR_102 ugc B,{60},{14000},{180 - i * 4},{130 - i * 3},{4000},{1300},{110}",
                     f"{d},9003,BR_103 motion C,{40},{9000},{90},{60},{2500},{600},{50}"]
            trk += [f"{d},9001,{l.code},{30 + i % 4},{9 + i % 3},{9 * 50}", f"{d},9002,{l.code},{14},{3 + (i % 2)},{150}",
                    f"{d},9003,{l.code},{4},{0 if i % 3 else 1},{40}"]
        stats.import_csv(db, "\n".join(meta), source="meta", filename="ТЕСТ_meta.csv", is_test=True)
        stats.import_csv(db, "\n".join(trk), source="tracker", filename="ТЕСТ_tracker.csv", is_test=True)
        api = weeek.client(db)
        if api.is_test:
            m = api.members()[0]
            db.add(AssignmentRule(task_kind="*", geo="BR", assignee_weeek_id=str(m["id"]), assignee_name=weeek.member_name(m),
                                  project_id="101", board_id="201", column_id="302", default_days=3))
            for t in ["BR | Интервью | 3 видео", "MX | UGC | адаптация на испанский", "Лендинг BR: мобильная версия"]:
                api.create_task({"title": "ТЕСТ " + t, "description": "## Цель\nтест\n## Референсы\nBR_101\n## Критерии готовности\nпо ТЗ",
                                 "boardColumnId": 303, "projectId": 101})
            weeek.import_tasks(db)
        knowledge.add_entry(db, kind="rule", title="Субтитры обязательны для BR", verified=True, source_type="user",
                            body="Все видео для Бразилии — с субтитрами PT-BR, крупный шрифт, контрастная плашка.")
        knowledge.add_entry(db, kind="hypothesis", title="ТЕСТ: интервью удерживает лучше анимации", source_type="creative",
                            source_ref="BR_101, BR_103", body="На тестовых данных hold 50% у BR_101 выше, чем у BR_103. Нужен A/B-тест.")
        for c in db.query(Creative).all():
            approaches.classify_creative(db, c)
        db.commit()
    print("Готово: загружены ДЕМО-данные (помечены как ТЕСТ)")


if __name__ == "__main__":
    main()
