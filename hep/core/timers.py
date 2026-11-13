"""sweep и ленивые таймеры. Заглушка T01; T06 ставит нулевые заглушки, пишет T22."""


def apply_due(conn, task_id) -> int:
    """Применить просроченные сроки одной задачи; вызывается внутри уже открытой транзакции."""
    raise NotImplementedError


def sweep(conn, cfg=None) -> int:
    """Число изменённых задач."""
    raise NotImplementedError
