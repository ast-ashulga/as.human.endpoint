"""take, hide, abort, submit, cancel, переназначение, истечение. Заглушка T01; пишут T14 и T23.
Публичные функции открывают транзакцию сами и в начале вызывают timers.apply_due."""
from pathlib import Path  # noqa: F401


def cancel_task(conn, *, agent_id, task_id, reason, mandate_id=None) -> dict:
    raise NotImplementedError


def available_tasks(conn, executor_id, cfg=None) -> list[dict]:
    """offered, подходящие, не скрытые."""
    raise NotImplementedError


def my_tasks(conn, executor_id) -> list[dict]:
    """accepted и submitted этого исполнителя."""
    raise NotImplementedError


def take(conn, *, executor_id, task_id, cfg=None) -> dict:
    """task_unavailable, executor_busy, forbidden."""
    raise NotImplementedError


def hide(conn, *, executor_id, task_id) -> dict:
    raise NotImplementedError


def abort(conn, *, executor_id, task_id, reason, cfg=None) -> str:
    """'returned' | 'closed' | 'requeued'."""
    raise NotImplementedError


def submit(conn, *, executor_id, task_id, result, cfg=None) -> dict:
    """bad_result."""
    raise NotImplementedError
