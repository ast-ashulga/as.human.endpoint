"""Представления задачи, списка, мандата. Заглушка T01; пишут T14 и T26."""
from pathlib import Path


def get_task(conn, *, agent_id, task_id, mandate_id=None) -> dict:
    """Вид задачи для агента (agent-interface.md#задача-в-ответе)."""
    raise NotImplementedError


def list_tasks(conn, *, agent_id, mandate_id=None, state=None, template=None, limit=20) -> list[dict]:
    raise NotImplementedError


def executor_view(conn, task_id) -> dict:
    """Задание для бота: brief, слоты, rendered, сроки, пометки."""
    raise NotImplementedError


def task_photos(conn, task_id) -> list[Path]:
    """Внутреннее: пути фото для include_photos, до 12."""
    raise NotImplementedError
