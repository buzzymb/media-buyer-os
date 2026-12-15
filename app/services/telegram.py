"""Telegram-бот (официальный Bot API, long polling — сервер не нужно открывать в интернет).

Безопасность: бот отвечает только привязанным чатам. Привязка — одноразовым кодом из веб-интерфейса
(Настройки → Telegram): пользователь пишет боту `/start КОД`. Токен бота хранится только в .env.
Без TELEGRAM_BOT_TOKEN работает ТЕСТОВЫЙ РЕЖИМ: сообщения попадают в «тестовый чат» в вебе.
Действия, меняющие что-то в WEEEK, требуют подтверждения: /да N или /нет N.
"""
from __future__ import annotations

import logging
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from html import escape

from sqlalchemy.orm import Session

from ..config import settings
from ..models import AppSetting, PendingAction, User

log = logging.getLogger(__name__)
TEST_CHAT = "TEST-CHAT"
API = "https://api.telegram.org/bot{token}/{method}"


def live() -> bool:
    return bool(settings.telegram_bot_token)


def _get(db: Session, key: str, default):
    row = db.get(AppSetting, key)
    return row.value if row is not None and row.value is not None else default


def _set(db: Session, key: str, value) -> None:
    db.merge(AppSetting(key=key, value=value))
    db.flush()


def chats(db: Session) -> list[dict]:
    return _get(db, "tg_chats", [])


def new_link_code(db: Session, user: User) -> str:
    code = secrets.token_hex(3).upper()
    codes = {k: v for k, v in _get(db, "tg_link_codes", {}).items()
             if datetime.fromisoformat(v["expires"]) > datetime.now(timezone.utc)}
    codes[code] = {"user_id": user.id, "expires": (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()}
    _set(db, "tg_link_codes", codes)
    return code


def unlink(db: Session, chat_id: str) -> None:
    _set(db, "tg_chats", [c for c in chats(db) if str(c["chat_id"]) != str(chat_id)])


def _api(method: str, payload: dict, timeout: float = 35) -> dict:
    import httpx2 as httpx

    r = httpx.post(API.format(token=settings.telegram_bot_token, method=method), json=payload, timeout=timeout)
    data = r.json() if r.content else {}
    if not data.get("ok"):
        raise RuntimeError(f"Telegram {method}: {data.get('description') or r.status_code}")
    return data.get("result")


def send(db: Session, chat_id: str, text: str) -> None:
    text = text[:4000]
    if str(chat_id) == TEST_CHAT or not live():
        box = _get(db, "tg_outbox", [])
        box.append({"chat_id": str(chat_id), "from": "bot", "text": text, "at": datetime.now(timezone.utc).isoformat()})
        _set(db, "tg_outbox", box[-80:])
        return
    _api("sendMessage", {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True})


def broadcast(db: Session, text: str) -> int:
    targets = [c["chat_id"] for c in chats(db) if c.get("digest", True)]
    if not live() and TEST_CHAT not in [str(t) for t in targets]:
        targets.append(TEST_CHAT)
    for cid in targets:
        try:
            send(db, cid, text)
        except Exception as e:  # noqa: BLE001
            log.warning("Telegram: не отправилось в %s: %s", cid, e)
    return len(targets)


HELP = ("Что я умею:\n/сводка — утренняя сводка сейчас\n/задачи — мои задачи\n/советы — рекомендации\n/ленды — проблемы лендингов\n"
        "/создать N — создать задачу в WEEEK из черновика N\n/да N, /нет N — подтвердить или отклонить действие\nИли просто напиши, что нужно: «поставь таск на 3 креатива под Бразилию».")


def handle(db: Session, chat_id: str, text: str, *, name: str = "") -> None:
    from ..agent import core as agent
    from . import digest, recommend, weeek
    from .monitor import last_check

    chat_id = str(chat_id)
    text = (text or "").strip()
    if chat_id == TEST_CHAT:
        box = _get(db, "tg_outbox", [])
        box.append({"chat_id": chat_id, "from": "user", "text": text, "at": datetime.now(timezone.utc).isoformat()})
        _set(db, "tg_outbox", box[-80:])
    linked = {str(c["chat_id"]): c for c in chats(db)}
    cmd, _, arg = text.partition(" ")
    cmd = cmd.lower().split("@")[0]
    if cmd == "/start":
        codes = _get(db, "tg_link_codes", {})
        info = codes.pop(arg.strip().upper(), None)
        if info and datetime.fromisoformat(info["expires"]) > datetime.now(timezone.utc):
            lst = [c for c in chats(db) if str(c["chat_id"]) != chat_id]
            lst.append({"chat_id": chat_id, "name": name or chat_id, "user_id": info["user_id"], "digest": True,
                        "linked_at": datetime.now(timezone.utc).isoformat()})
            _set(db, "tg_chats", lst)
            _set(db, "tg_link_codes", codes)
            send(db, chat_id, "✅ Чат привязан. Каждое утро буду присылать сводку.\n\n" + HELP)
        elif chat_id in linked or chat_id == TEST_CHAT:
            send(db, chat_id, HELP)
        else:
            send(db, chat_id, "Этот чат не привязан. Открой программу → Настройки → Telegram и пришли мне /start КОД.")
        return
    if chat_id not in linked and chat_id != TEST_CHAT:
        send(db, chat_id, "Этот чат не привязан. Открой программу → Настройки → Telegram и пришли мне /start КОД.")
        return
    user = db.get(User, linked[chat_id]["user_id"]) if chat_id in linked else db.query(User).filter_by(role="admin").first()
    if cmd in {"/help", "/помощь"}:
        send(db, chat_id, HELP)
    elif cmd in {"/digest", "/сводка"}:
        send(db, chat_id, digest.build(db)["text"])
    elif cmd in {"/tasks", "/задачи"}:
        me = weeek.my_user_id(db)
        from ..models import WeeekTask
        hidden = weeek.hidden_ids(db)
        ts = [t for t in db.query(WeeekTask).filter(WeeekTask.completed.is_(False)).all()
              if t.weeek_id not in hidden and (not me or me in (t.assignees or []))]
        ts.sort(key=lambda t: str(t.due or "9999"))
        today = datetime.now().date().isoformat()
        lines = [f"{'🔴' if t.due and str(t.due)[:10] < today else '🟡' if t.due and str(t.due)[:10] == today else '⚪'} {escape(t.title)}"
                 + (f" — до {str(t.due)[:10]}" if t.due else "") for t in ts[:20]]
        send(db, chat_id, ("<b>Мои задачи</b>\n" if me else "<b>Задачи</b> (выбери себя в «Мои задачи», чтобы видеть только свои)\n") + ("\n".join(lines) or "Активных задач нет 🎉"))
    elif cmd in {"/reco", "/советы"}:
        items = recommend.build(db, days=30)["items"][:7]
        send(db, chat_id, "<b>Рекомендации</b>\n" + ("\n".join(f"• {escape(r['title'])}" for r in items) or "Пока советовать нечего"))
    elif cmd in {"/lp", "/ленды"}:
        from ..models import Landing
        lines = []
        for l in db.query(Landing).all():
            c = last_check(db, l.id)
            if c and c.alerts:
                lines.append(f"<b>{escape(l.code)}</b>: " + "; ".join(escape(a) for a in c.alerts[:2]))
        send(db, chat_id, "<b>Лендинги</b>\n" + ("\n".join(lines) or "Проблем не найдено 👌"))
    elif cmd in {"/создать", "/create"}:
        from ..models import TaskDraft
        from ..security import has_role
        from . import tasks as tk
        try:
            d = db.get(TaskDraft, int(arg.strip().lstrip("#")))
        except ValueError:
            d = None
        if not d:
            send(db, chat_id, "Не нашёл такой черновик")
        elif not has_role(user, "buyer"):
            send(db, chat_id, "Создавать задачи может только байер или админ")
        else:
            try:
                r = tk.create_in_weeek(db, d)
                send(db, chat_id, f"✅ Задача в WEEEK создана: {escape(str(r.get('weeek_task_id')))}\n{escape(str(r.get('url') or ''))}"
                     + ("\n(тестовый WEEEK)" if r.get("test_mode") else ""))
            except Exception as e:  # noqa: BLE001
                send(db, chat_id, f"Не получилось: {escape(str(e))}")
    elif cmd in {"/да", "/yes", "/нет", "/no"}:
        from ..agent import tools as T
        try:
            p = db.get(PendingAction, int(arg.strip().lstrip("#")))
        except ValueError:
            p = None
        if not p or p.status != "pending":
            send(db, chat_id, "Не нашёл такое действие или оно уже обработано")
        elif cmd in {"/нет", "/no"}:
            p.status = "rejected"
            send(db, chat_id, f"Отклонено: {escape(p.summary)}")
        else:
            try:
                res = T.execute_pending(db, p, user)
                send(db, chat_id, f"✅ Сделано: {escape(p.summary)}" + (f"\n{escape(str(res.get('url') or ''))}" if isinstance(res, dict) else ""))
            except Exception as e:  # noqa: BLE001
                send(db, chat_id, f"Не получилось: {escape(str(e))}")
    else:
        from sqlalchemy import func
        before = db.query(func.max(PendingAction.id)).scalar() or 0
        convs = _get(db, "tg_conversations", {})
        out = agent.chat(db, user, text, conversation_id=convs.get(chat_id), channel="telegram")
        convs[chat_id] = out.get("conversation_id")
        _set(db, "tg_conversations", convs)
        data = out.get("data") or {}
        if isinstance(data, dict) and data.get("draft_id"):
            pl = data.get("payload") or {}
            reply = escape(f"Черновик задачи #{data['draft_id']}: «{pl.get('title')}»\nИсполнитель: {(pl.get('assignee') or {}).get('name', 'не назначен')}, дедлайн {pl.get('due')}")
            reply += "\n\n" + escape((pl.get("description") or "")[:900]) + ("…" if len(pl.get("description") or "") > 900 else "")
            reply += f"\n\nСоздать в WEEEK: /создать {data['draft_id']} (поправить ТЗ можно в вебе: WEEEK → Черновики)"
        else:
            reply = escape(out.get("reply") or "…")
        new = db.query(PendingAction).filter(PendingAction.id > before, PendingAction.status == "pending").all()
        if new:
            reply += "\n\n" + "\n".join(f"Ждёт подтверждения #{p.id}: {escape(p.summary)}\nОтветь /да {p.id} или /нет {p.id}" for p in new)
        send(db, chat_id, reply)


def outbox(db: Session) -> list[dict]:
    return [m for m in _get(db, "tg_outbox", []) if m["chat_id"] == TEST_CHAT]


# ---------- приём сообщений (long polling) ----------
_started = False


def start_polling(session_factory) -> None:
    global _started
    if _started or not live():
        return
    _started = True

    def loop():
        offset = None
        while True:
            try:
                upd = _api("getUpdates", {"timeout": 30, **({"offset": offset} if offset else {})}, timeout=40)
                for u in upd or []:
                    offset = u["update_id"] + 1
                    msg = u.get("message") or u.get("edited_message")
                    if not msg or "text" not in msg:
                        continue
                    who = msg.get("chat", {})
                    with session_factory() as db:
                        try:
                            handle(db, str(who.get("id")), msg["text"], name=who.get("title") or who.get("first_name") or "")
                            db.commit()
                        except Exception as e:  # noqa: BLE001
                            db.rollback()
                            log.warning("Telegram: ошибка обработки: %s", e)
            except Exception as e:  # noqa: BLE001
                log.warning("Telegram getUpdates: %s", str(e).replace(settings.telegram_bot_token, "***"))
                time.sleep(10)

    threading.Thread(target=loop, name="telegram-poll", daemon=True).start()
    log.info("Telegram-бот запущен (long polling)")
