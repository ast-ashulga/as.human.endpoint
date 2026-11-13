"""Действия диспетчера. Импортирует ТОЛЬКО бот (hep/bot/): граница доверия, см. tests/test_trust_boundary.py.
Заглушка T01; пишут T33 и T45. Публичные функции открывают транзакцию сами."""


def list_pending(conn) -> list[dict]:
    raise NotImplementedError


def approve_pending(conn, *, task_id, dispatcher_id) -> dict:
    """pending → offered; черновик screened; task.offered."""
    raise NotImplementedError


def reject_pending(conn, *, task_id, dispatcher_id, reason) -> dict:
    """→ rejected, возврат, черновик blocked."""
    raise NotImplementedError


def verify_template(conn, *, ref, visibility=None) -> dict:
    """draft → verified; description ≥ 40."""
    raise NotImplementedError


def deprecate_template(conn, *, ref, successor=None) -> dict:
    raise NotImplementedError


def block_template(conn, *, ref, reason) -> dict:
    raise NotImplementedError


def grant_skills(conn, *, who, skills) -> dict:
    """who: '@user' или 'tg123'."""
    raise NotImplementedError


def list_drafts(conn) -> list[dict]:
    raise NotImplementedError


def list_executors(conn) -> list[dict]:
    raise NotImplementedError


def list_open_tasks(conn) -> list[dict]:
    raise NotImplementedError


def resolve_dispute(conn, *, task_id, winner, note=None, dispatcher_id) -> dict:
    """winner: 'executor' | 'caller'."""
    raise NotImplementedError
