"""Регистрация исполнителя, навыки, псевдоним, роли (T06).

Исполнитель — документ `doc(kind='executor', id='tg<chat_id>')`. Адрес человека бывает двух
разных видов, и их нельзя смешивать (безопасность, R10): **идентификатор чата** `tg<цифры>` и
**ник** Telegram. Идентификатор сравнивается только с идентификатором, ник — только с ником;
ник, который сам выглядит как `tg<цифры>`, ником не считается и ни с чем не совпадает.
Иначе человек с ником `tg123456` получил бы права владельца чата 123456 (диспетчера, адресата).
"""
import hashlib
import re

from hep import clock, store
from hep.errors import HepError

_CHAT_HANDLE = re.compile(r"tg[0-9]+")     # вид идентификатора чата; только ASCII-цифры


def _is_chat_handle(value: str) -> bool:
    return _CHAT_HANDLE.fullmatch(value) is not None


def _parse_handle(handle) -> tuple[str, str] | None:
    """('id', 'tg123') | ('username', 'user') | None (мусор).
    '@user' — всегда ник (даже '@tg123' — это не id, см. выше); 'tg123', 'TG123', '123' — id;
    остальное без '@' — ник."""
    if not isinstance(handle, str):
        return None
    raw = handle.strip()
    if not raw:
        return None
    if raw.startswith("@"):
        name = raw[1:].strip().lower()
        return ("username", name) if name else None
    low = raw.lower()
    if low.isascii() and low.isdigit():
        return ("id", "tg" + low)
    if _is_chat_handle(low):
        return ("id", low)
    return ("username", low)


def _executor_username(executor: dict) -> str | None:
    """Ник исполнителя в нижнем регистре; None, если ника нет или он выглядит как идентификатор чата."""
    name = executor.get("username")
    if not isinstance(name, str):
        return None
    name = name.strip().lstrip("@").lower()
    if not name or _is_chat_handle(name):
        return None
    return name


def handle_matches(executor: dict, handle) -> bool:
    """Относится ли адрес ('@user' | 'tg123' | …) к этому исполнителю (с разделением видов адреса)."""
    parsed = _parse_handle(handle)
    if parsed is None:
        return False
    kind, value = parsed
    if kind == "id":
        return executor.get("id") == value
    return _executor_username(executor) == value


def _alias(conn, executor_id: str) -> str:
    salt = store.meta_get(conn, "alias_salt")
    if salt is None:   # store.connect создаёт соль при первом запуске; это защита от «пустой» базы
        salt = ""
    return "human-" + hashlib.sha256((salt + executor_id).encode("utf-8")).hexdigest()[:6]


def register_executor(conn, *, chat_id, username, name) -> dict:
    """Повтор регистрации обновляет username/name; псевдоним, навыки и дата регистрации остаются.
    Своя транзакция."""
    if type(chat_id) is not int:
        raise HepError("bad_input", "chat_id должен быть целым числом", {"chat_id": repr(chat_id)})
    username = username.strip().lstrip("@") if isinstance(username, str) else None
    username = username or None
    executor_id = f"tg{chat_id}"
    with store.tx(conn):
        doc = store.doc_get(conn, "executor", executor_id)
        if doc is None:
            doc = {
                "id": executor_id, "chat_id": chat_id, "username": username,
                "name": name or username or executor_id,
                "alias": _alias(conn, executor_id), "skills": [], "legal_status": "self_employed_demo",
                "registered_at": clock.iso(clock.now()),
            }
        else:
            doc["username"] = username
            if name:
                doc["name"] = name
        store.doc_put(conn, "executor", executor_id, doc)
    return doc


def get_executor(conn, executor_id) -> dict | None:
    return store.doc_get(conn, "executor", executor_id) if isinstance(executor_id, str) else None


def find_by_handle(conn, handle: str) -> dict | None:
    """'@user' (без учёта регистра) или 'tg123'; ник вида tg<цифры> ником не считается."""
    parsed = _parse_handle(handle)
    if parsed is None:
        return None
    kind, value = parsed
    if kind == "id":
        return get_executor(conn, value)
    for executor in list_executors(conn):
        if _executor_username(executor) == value:
            return executor
    return None


def _dispatcher_entries(cfg) -> tuple[set[str], set[str]]:
    """(идентификаторы чата, ники) из cfg.dispatchers: запись tg<цифры> — идентификатор, остальное — ник."""
    entries = [str(d).strip().lower() for d in (getattr(cfg, "dispatchers", ()) or ())]
    ids = {d for d in entries if _is_chat_handle(d)}
    names = {d.lstrip("@") for d in entries if d and not _is_chat_handle(d)}
    return ids, names


def is_dispatcher(executor: dict, cfg) -> bool:
    ids, names = _dispatcher_entries(cfg)
    if executor.get("id") in ids:
        return True
    username = _executor_username(executor)
    return username is not None and username in names


def handle_is_dispatcher(handle: str, cfg) -> bool:
    """Для route_to, даже если адресат не зарегистрирован."""
    parsed = _parse_handle(handle)
    if parsed is None:
        return False
    ids, names = _dispatcher_entries(cfg)
    kind, value = parsed
    if kind == "id":
        return value in ids
    return not _is_chat_handle(value) and value in names


def _all_by_handle(conn, handle) -> list[dict]:
    """Все зарегистрированные, к кому относится адрес: по id — не больше одного, по нику — все с этим ником."""
    parsed = _parse_handle(handle)
    if parsed is None:
        return []
    kind, value = parsed
    if kind == "id":
        executor = get_executor(conn, value)
        return [executor] if executor else []
    return [e for e in list_executors(conn) if _executor_username(e) == value]


def dispatcher_route(conn, route_to, cfg) -> str | None:
    """Адресат `route_to` — диспетчер (R58, R62): во что закрепить адрес задачи, или None.

    - ровно один зарегистрированный с этим адресом и он диспетчер (`is_dispatcher`, по id или нику) —
      его `tg<id>`: задачу возьмёт только этот человек, а не тот, кто потом займёт ник (R62);
    - адрес совпал у нескольких зарегистрированных — None (не короткий путь);
    - никто не зарегистрирован, но адрес совпал с записью `HEP_DISPATCHERS` — сам адрес: закреплять пока
      не за кем, задача адресована по нику, как раньше."""
    if not route_to:
        return None
    matches = _all_by_handle(conn, route_to)
    if len(matches) == 1:
        return matches[0]["id"] if is_dispatcher(matches[0], cfg) else None
    if not matches and handle_is_dispatcher(route_to, cfg):
        return route_to
    return None


def route_is_dispatcher(conn, route_to, cfg) -> bool:
    """Адресат `route_to` — диспетчер (R58): один признак для `create` (offered вместо pending) и вида для
    бота. Подробности и закрепление адреса — `dispatcher_route` (R62)."""
    return dispatcher_route(conn, route_to, cfg) is not None


def has_skills(executor: dict, skills: list[str], cfg) -> bool:
    """Диспетчер — все навыки."""
    if is_dispatcher(executor, cfg):
        return True
    return set(skills or ()) <= set(executor.get("skills") or ())


def set_skills(conn, executor_id, skills: list[str]) -> dict:
    """Добавляет к имеющимся (без дублей, порядок сохраняется)."""
    with store.tx(conn):
        doc = get_executor(conn, executor_id)
        if doc is None:
            raise HepError("bad_input", "Исполнитель не найден", {"executor_id": executor_id})
        have = list(doc.get("skills") or [])
        for skill in skills or ():
            if skill not in have:
                have.append(skill)
        doc["skills"] = have
        store.doc_put(conn, "executor", executor_id, doc)
    return doc


def list_executors(conn) -> list[dict]:
    return store.doc_list(conn, "executor")


def busy_task(conn, executor_id) -> str | None:
    """Id задачи в accepted."""
    row = conn.execute(
        "SELECT id FROM task WHERE executor_id = ? AND state = 'accepted' ORDER BY created_at, id LIMIT 1",
        (executor_id,),
    ).fetchone()
    return row["id"] if row else None
