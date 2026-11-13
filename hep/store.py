"""SQLite: DDL, соединение, транзакции, doc, события и доставка, id. Заглушка T01; пишет T02."""
import sqlite3
from contextlib import contextmanager


def connect(path=None) -> sqlite3.Connection:
    """path по умолчанию — load_config().db_path; создаёт каталог; isolation_level=None;
    row_factory=sqlite3.Row; busy_timeout 5000; применяет DDL (идемпотентно)."""
    raise NotImplementedError


@contextmanager
def tx(conn):
    """BEGIN IMMEDIATE … COMMIT / ROLLBACK при исключении. Вложенный вызов — без новой транзакции."""
    raise NotImplementedError
    yield  # pragma: no cover


def new_id(prefix: str) -> str:
    """f"{prefix}_{secrets.token_hex(5)}" → 'tsk_3f2a9c1b0d'."""
    raise NotImplementedError


def dumps(obj) -> str:
    """json.dumps(obj, ensure_ascii=False, sort_keys=True)."""
    raise NotImplementedError


def loads(s: str | None):
    raise NotImplementedError


def meta_get(conn, key, default=None) -> str | None:
    raise NotImplementedError


def meta_set(conn, key, value) -> None:
    raise NotImplementedError


def doc_get(conn, kind, id) -> dict | None:
    raise NotImplementedError


def doc_put(conn, kind, id, data: dict) -> None:
    """Upsert."""
    raise NotImplementedError


def doc_list(conn, kind) -> list[dict]:
    raise NotImplementedError


def event_insert(conn, kind, task_id, data: dict, recipients: list[str]) -> int:
    """Вставка в events + по строке event_delivery на каждого получателя (без дублей). Возвращает id."""
    raise NotImplementedError


def pending_deliveries(conn, limit=100) -> list[dict]:
    """[{event_id, recipient, kind, task_id, data, created_at}] где delivered_at IS NULL, по event_id."""
    raise NotImplementedError


def mark_delivered(conn, event_id, recipient) -> None:
    raise NotImplementedError
