"""WEEEK Public API (https://developers.weeek.net/).

Авторизация: `Authorization: Bearer <токен рабочего пространства>`; токен хранится только на сервере (.env).
Используются только документированные публичные эндпоинты. Все пути собраны в ENDPOINTS, чтобы их было
легко сверить с актуальной документацией (`python scripts/weeek_check.py` проверяет их на живом токене).

Ограничения публичного API (на момент разработки):
- синхронизация комментариев: эндпоинта комментариев в публичном API не найдено → комментарии не
  синхронизируются; итоговые замечания агент добавляет в описание задачи (с пометкой) — альтернативный процесс;
- подзадачи: через смену родителя задачи (`parentId`) — если поле недоступно, подзадачи создаются как
  отдельные задачи со ссылкой на родителя в описании;
- вложения: только чтение метаданных; файлы не скачиваются без явного запроса.

Без WEEEK_API_TOKEN работает ТЕСТОВЫЙ РЕЖИМ: локальная имитация рабочего пространства. ID задач имеют
префикс TEST-, ссылки ведут на локальную страницу. Такие задачи никогда не выдаются за реальные.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from ..config import settings
from ..models import AppSetting, WeeekTask

log = logging.getLogger(__name__)

ENDPOINTS = {
    "workspace": ("GET", "/ws"),
    "members": ("GET", "/ws/members"),
    "tags": ("GET", "/ws/tags"),
    "projects": ("GET", "/tm/projects"),
    "boards": ("GET", "/tm/boards"),  # ?projectId=
    "columns": ("GET", "/tm/board-columns"),  # ?boardId=
    "tasks": ("GET", "/tm/tasks"),  # ?projectId=&boardId=&boardColumnId=&perPage=&offset=&all=
    "task": ("GET", "/tm/tasks/{id}"),
    "create_task": ("POST", "/tm/tasks"),
    "update_task": ("PUT", "/tm/tasks/{id}"),
    "move_column": ("POST", "/tm/tasks/{id}/board-column"),
    "complete": ("POST", "/tm/tasks/{id}/complete"),
    "uncomplete": ("POST", "/tm/tasks/{id}/un-complete"),
    "add_assignee": ("POST", "/tm/tasks/{id}/assignees"),
}

LIMITATIONS = [
    "Синхронизация комментариев недоступна в публичном API WEEEK: замечания агента дописываются в описание задачи.",
    "Подзадачи: используется поле parentId при создании; если WEEEK его не примет, создаётся отдельная задача со ссылкой на родителя.",
    "Загрузка вложений через API не используется: в задачу добавляются ссылки на материалы из библиотеки.",
]

PRIORITY = {"low": 0, "medium": 1, "high": 2, "hold": 3}


class WeeekError(RuntimeError):
    pass


def _pick(data: dict, *keys: str) -> Any:
    for k in keys:
        if isinstance(data, dict) and k in data:
            return data[k]
    return None


class LiveWeeek:
    is_test = False

    def __init__(self, token: str, base_url: str):
        self.token, self.base = token, base_url.rstrip("/")

    def _req(self, name: str, *, path_id: str | None = None, params: dict | None = None, body: dict | None = None) -> dict:
        import httpx2 as httpx

        method, path = ENDPOINTS[name]
        if path_id is not None:
            path = path.replace("{id}", str(path_id))
        try:
            r = httpx.request(method, self.base + path, params={k: v for k, v in (params or {}).items() if v is not None},
                              json=body, headers={"Authorization": f"Bearer {self.token}", "Accept": "application/json"},
                              timeout=30)
        except Exception as e:  # noqa: BLE001
            raise WeeekError(f"WEEEK недоступен: {e}") from e
        if r.status_code >= 400:
            raise WeeekError(f"WEEEK {method} {path}: HTTP {r.status_code} {r.text[:300]}")
        data = r.json() if r.content else {}
        if isinstance(data, dict) and data.get("success") is False:
            raise WeeekError(f"WEEEK {method} {path}: {data.get('message') or data}")
        return data

    def workspace(self) -> dict:
        return _pick(self._req("workspace"), "workspace", "data") or {}

    def members(self) -> list[dict]:
        return _pick(self._req("members"), "members", "data") or []

    def tags(self) -> list[dict]:
        return _pick(self._req("tags"), "tags", "data") or []

    def projects(self) -> list[dict]:
        return _pick(self._req("projects"), "projects", "data") or []

    def boards(self, project_id: str | None = None) -> list[dict]:
        return _pick(self._req("boards", params={"projectId": project_id}), "boards", "data") or []

    def columns(self, board_id: str) -> list[dict]:
        return _pick(self._req("columns", params={"boardId": board_id}), "boardColumns", "columns", "data") or []

    def tasks(self, *, project_id=None, board_id=None, column_id=None, completed: bool | None = None,
              per_page: int = 100, max_pages: int = 50) -> list[dict]:
        out: list[dict] = []
        seen: set[str] = set()
        for page in range(max_pages):
            params = {"projectId": project_id, "boardId": board_id, "boardColumnId": column_id,
                      "perPage": per_page, "offset": page * per_page, "all": 1 if completed is None else None,
                      "completed": None if completed is None else int(bool(completed))}
            data = self._req("tasks", params=params)
            items = _pick(data, "tasks", "data") or []
            fresh = [t for t in items if str(t.get("id")) not in seen]
            seen.update(str(t.get("id")) for t in fresh)
            out.extend(fresh)
            log.info("WEEEK tasks page %s: %s задач (новых %s)", page, len(items), len(fresh))
            if not data.get("hasMore") or not fresh:
                break
        return out

    def task(self, task_id: str) -> dict:
        return _pick(self._req("task", path_id=task_id), "task", "data") or {}

    def create_task(self, payload: dict) -> dict:
        return _pick(self._req("create_task", body=payload), "task", "data") or {}

    def update_task(self, task_id: str, payload: dict) -> dict:
        return _pick(self._req("update_task", path_id=task_id, body=payload), "task", "data") or {}

    def move_to_column(self, task_id: str, column_id: str) -> dict:
        return self._req("move_column", path_id=task_id, body={"boardColumnId": int(column_id) if str(column_id).isdigit() else column_id})

    def complete(self, task_id: str, done: bool = True) -> dict:
        return self._req("complete" if done else "uncomplete", path_id=task_id)

    def add_assignee(self, task_id: str, user_id: str) -> dict:
        return self._req("add_assignee", path_id=task_id, body={"userId": user_id})

    def task_url(self, task: dict) -> str:
        tid = task.get("id")
        if task.get("url"):
            return task["url"]
        return settings.weeek_task_url_template.format(task_id=tid, workspace_id=settings.weeek_workspace_id)


class FakeWeeek:
    """ТЕСТОВЫЙ РЕЖИМ. Локальная имитация рабочего пространства WEEEK. Не обращается к сети."""
    is_test = True
    STATE_KEY = "weeek_test_state"

    def __init__(self, db: Session):
        self.db = db
        row = db.get(AppSetting, self.STATE_KEY)
        self.state = row.value if row and isinstance(row.value, dict) else self._seed()

    def _seed(self) -> dict:
        return {
            "workspace": {"id": "TEST-WS", "name": "ТЕСТОВОЕ рабочее пространство"},
            "members": [{"id": "TEST-U1", "firstName": "Тест", "lastName": "Монтажёр", "email": ""},
                        {"id": "TEST-U2", "firstName": "Тест", "lastName": "Дизайнер", "email": ""},
                        {"id": "TEST-U3", "firstName": "Тест", "lastName": "Верстальщик", "email": ""}],
            "tags": [{"id": 1, "title": "BR"}, {"id": 2, "title": "video"}, {"id": 3, "title": "landing"}],
            "projects": [{"id": 101, "title": "TEST Креативы"}, {"id": 102, "title": "TEST Лендинги"}],
            "boards": [{"id": 201, "projectId": 101, "name": "Производство креативов"},
                       {"id": 202, "projectId": 102, "name": "Лендинги"}],
            "columns": [{"id": 301 + i, "boardId": 201, "name": n} for i, n in enumerate(
                ["Идеи", "ТЗ готово", "В работе", "На проверке", "Доработка", "Готово"])] +
                       [{"id": 311 + i, "boardId": 202, "name": n} for i, n in enumerate(["Бэклог", "В работе", "Готово"])],
            "tasks": [], "next_id": 1,
        }

    def _save(self) -> None:
        self.db.merge(AppSetting(key=self.STATE_KEY, value=json.loads(json.dumps(self.state))))
        self.db.flush()

    def workspace(self):
        return self.state["workspace"]

    def members(self):
        return self.state["members"]

    def tags(self):
        return self.state["tags"]

    def projects(self):
        return self.state["projects"]

    def boards(self, project_id=None):
        return [b for b in self.state["boards"] if project_id in (None, "") or str(b["projectId"]) == str(project_id)]

    def columns(self, board_id):
        return [c for c in self.state["columns"] if str(c["boardId"]) == str(board_id)]

    def tasks(self, *, project_id=None, board_id=None, column_id=None, completed=None, **_):
        res = self.state["tasks"]
        if project_id:
            res = [t for t in res if str(t.get("projectId")) == str(project_id)]
        if board_id:
            res = [t for t in res if str(t.get("boardId")) == str(board_id)]
        if column_id:
            res = [t for t in res if str(t.get("boardColumnId")) == str(column_id)]
        if completed is not None:
            res = [t for t in res if bool(t.get("isCompleted")) == completed]
        return res

    def task(self, task_id):
        for t in self.state["tasks"]:
            if str(t["id"]) == str(task_id):
                return t
        raise WeeekError(f"Задача {task_id} не найдена (тестовый режим)")

    def create_task(self, payload: dict) -> dict:
        tid = f"TEST-{self.state['next_id']}"
        self.state["next_id"] += 1
        col = payload.get("boardColumnId")
        board = next((c["boardId"] for c in self.state["columns"] if str(c["id"]) == str(col)), None)
        t = {"id": tid, "title": payload.get("title"), "description": payload.get("description", ""),
             "projectId": payload.get("projectId"), "boardId": board, "boardColumnId": col,
             "priority": payload.get("priority"), "dueDate": payload.get("dueDate"),
             "assignees": payload.get("assignees", []), "parentId": payload.get("parentId"),
             "isCompleted": False, "createdAt": datetime.now(timezone.utc).isoformat(), "testMode": True}
        self.state["tasks"].append(t)
        self._save()
        return t

    def update_task(self, task_id, payload):
        t = self.task(task_id)
        t.update({k: v for k, v in payload.items() if k in {"title", "description", "priority", "dueDate"}})
        self._save()
        return t

    def move_to_column(self, task_id, column_id):
        t = self.task(task_id)
        t["boardColumnId"] = column_id
        self._save()
        return {"success": True}

    def complete(self, task_id, done=True):
        self.task(task_id)["isCompleted"] = done
        self._save()
        return {"success": True}

    def add_assignee(self, task_id, user_id):
        t = self.task(task_id)
        if user_id not in t["assignees"]:
            t["assignees"].append(user_id)
        self._save()
        return {"success": True}

    def task_url(self, task):
        return f"/#weeek/test-task/{task['id']}"


def client(db: Session):
    if settings.weeek_live:
        return LiveWeeek(settings.weeek_api_token, settings.weeek_base_url)
    if not settings.test_mode:
        raise WeeekError("WEEEK не подключён: задайте WEEEK_API_TOKEN в .env (или включите TEST_MODE)")
    return FakeWeeek(db)


def status(db: Session) -> dict:
    if not settings.weeek_live:
        return {"mode": "test" if settings.test_mode else "disabled", "connected": False,
                "note": "ТЕСТОВЫЙ РЕЖИМ: задачи создаются в локальной имитации WEEEK (ID с префиксом TEST-)."
                if settings.test_mode else "WEEEK не подключён", "limitations": LIMITATIONS}
    try:
        ws = client(db).workspace()
        return {"mode": "live", "connected": True, "workspace": ws.get("name") or ws.get("title"), "limitations": LIMITATIONS}
    except WeeekError as e:
        return {"mode": "live", "connected": False, "error": str(e), "limitations": LIMITATIONS}


# Учебные задачи, которые WEEEK сам создаёт в новом пространстве. Скрываются автоматически (не удаляются).
ONBOARDING_PHRASES = ["выполните подзадачи, чтобы быстро освоиться в weeek", "телеграм-бот поддержки", "пригласите команду",
                      "загляните в базу знаний и crm", "откройте раздел все задачи", "назначьте задаче дату",
                      "поставьте задачу в доске", "создайте доску в проекте", "создайте проект"]


def is_onboarding(title: str) -> bool:
    t = (title or "").lower().strip()
    return any(p in t for p in ONBOARDING_PHRASES)


def _get(db: Session, key: str, default):
    row = db.get(AppSetting, key)
    return row.value if row is not None and row.value is not None else default


def _set(db: Session, key: str, value) -> None:
    db.merge(AppSetting(key=key, value=value))
    db.flush()


def hidden_ids(db: Session) -> set[str]:
    return set(_get(db, "weeek_hidden_tasks", []))


def set_hidden(db: Session, task_id: str, hidden: bool) -> None:
    ids = hidden_ids(db)
    (ids.add if hidden else ids.discard)(str(task_id))
    _set(db, "weeek_hidden_tasks", sorted(ids))


def my_user_id(db: Session) -> str | None:
    return _get(db, "weeek_me", None)


def set_my_user_id(db: Session, user_id: str | None) -> None:
    _set(db, "weeek_me", user_id)


def refresh_members(db: Session) -> dict[str, str]:
    names = {str(m.get("id")): member_name(m) for m in client(db).members()}
    _set(db, "weeek_members", names)
    return names


def member_names(db: Session) -> dict[str, str]:
    """Имена участников: из сохранённой копии, а если её нет — запрашиваем у WEEEK."""
    names = _get(db, "weeek_members", {})
    if not names:
        try:
            names = refresh_members(db)
        except WeeekError:
            names = {}
    return names


def html_to_text(html: str) -> str:
    """Описание задачи из WEEEK приходит в HTML. Превращаем в безопасный текст с переносами, списками и ссылками."""
    if not html:
        return ""
    if "<" not in html:
        return html
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    for a in soup.find_all("a"):
        href = a.get("href") or ""
        text = a.get_text(" ", strip=True)
        a.replace_with(f"{text} ({href})" if href and href != text else text or href)
    for img in soup.find_all("img"):
        img.replace_with(f"[картинка: {img.get('src') or ''}]")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for li in soup.find_all("li"):
        li.insert_before("\n• ")
    for h in soup.find_all(["h1", "h2", "h3", "h4"]):
        h.insert_before("\n\n")
        h.insert_after("\n")
    for blk in soup.find_all(["p", "div", "ul", "ol", "blockquote", "tr"]):
        blk.insert_after("\n")
    text = soup.get_text()
    lines = [ln.rstrip() for ln in text.splitlines()]
    out, blank = [], 0
    for ln in lines:
        blank = blank + 1 if not ln.strip() else 0
        if blank <= 1:
            out.append(ln)
    return "\n".join(out).strip()


def member_name(m: dict) -> str:
    return " ".join(x for x in [m.get("firstName"), m.get("lastName")] if x) or m.get("name") or m.get("email") or str(m.get("id"))


def normalize_task(t: dict) -> dict:
    assignees = t.get("assignees") or ([t["userId"]] if t.get("userId") else [])
    return {"id": str(t.get("id")), "title": t.get("title") or t.get("name") or "", "description": t.get("description") or "",
            "project_id": str(t.get("projectId")) if t.get("projectId") is not None else None,
            "board_id": str(t.get("boardId")) if t.get("boardId") is not None else None,
            "column_id": str(t.get("boardColumnId")) if t.get("boardColumnId") is not None else None,
            "assignees": [str(a.get("id") if isinstance(a, dict) else a) for a in assignees],
            "tags": [str(x.get("title") if isinstance(x, dict) else x) for x in t.get("tags") or []],
            "priority": t.get("priority"), "due": t.get("dueDate") or t.get("date") or t.get("endDate"),
            "completed": bool(t.get("isCompleted") or t.get("completed")),
            "created_at": t.get("createdAt"), "parent_id": t.get("parentId"),
            "attachments": [{"id": a.get("id"), "name": a.get("name") or a.get("title"), "url": a.get("url")}
                            for a in t.get("attachments") or [] if isinstance(a, dict)]}


def import_tasks(db: Session, *, project_id: str | None = None, board_id: str | None = None) -> dict:
    api = client(db)
    raw = api.tasks(project_id=project_id, board_id=board_id)
    created = updated = 0
    for t in raw:
        n = normalize_task(t)
        row = db.query(WeeekTask).filter_by(weeek_id=n["id"]).first()
        if row is None:
            row = WeeekTask(weeek_id=n["id"], title=n["title"], is_test=api.is_test)
            db.add(row)
            created += 1
        else:
            updated += 1
        row.title, row.description = n["title"], n["description"]
        row.project_id, row.board_id, row.column_id = n["project_id"], n["board_id"], n["column_id"]
        row.assignees, row.tags, row.priority, row.due, row.completed = n["assignees"], n["tags"], n["priority"], n["due"], n["completed"]
        row.raw = t
        if is_onboarding(n["title"]):
            set_hidden(db, n["id"], True)
    db.flush()
    try:
        refresh_members(db)
    except WeeekError as e:
        log.warning("Не удалось обновить список участников WEEEK: %s", e)
    return {"imported": created, "updated": updated, "total": len(raw), "test_mode": api.is_test}


def board_tree(db: Session) -> list[dict]:
    api = client(db)
    out = []
    for p in api.projects():
        boards = []
        for b in api.boards(p.get("id")):
            boards.append({"id": str(b.get("id")), "name": b.get("name") or b.get("title"),
                           "columns": [{"id": str(c.get("id")), "name": c.get("name") or c.get("title")}
                                       for c in api.columns(b.get("id"))]})
        out.append({"id": str(p.get("id")), "name": p.get("title") or p.get("name"), "boards": boards})
    return out

