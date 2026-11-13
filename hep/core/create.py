"""human(). Заглушка T01; пишет T14 (скелет), T21 (полная версия)."""


def human(conn, *, agent_id, template, input=None, reward=None, route_to=None, parent_task=None,
          mandate_id=None, idempotency_key=None, cfg=None) -> dict:
    """Создать задачу для человека: шаблон по ссылке или описание на месте. Своя транзакция."""
    raise NotImplementedError
