"""Задача: загрузка, переход состояния, история, закрытие с деньгами. Заглушка T01; пишет T06 (затем заморожен).
Функции нижнего уровня транзакцию не открывают: вызываются внутри транзакции вызывающего."""

TERMINAL = {"settled", "refunded", "rejected", "cancelled", "expired"}


def load(conn, task_id) -> dict | None:
    """Строка task с JSON-полями, разобранными в dict/list."""
    raise NotImplementedError


def load_for_mandate(conn, task_id, mandate_id) -> dict:
    """Чужая/нет → task_not_found."""
    raise NotImplementedError


def save(conn, task: dict) -> None:
    """Пишет все поля, updated_at = now."""
    raise NotImplementedError


def transition(conn, task: dict, to: str, *, actor: str, note: str = "", expect: str | tuple | None = None) -> dict:
    """UPDATE … SET state=? WHERE id=? AND state IN (expect) — условный; 0 строк → HepError('task_unavailable').
    Добавляет запись в history. Возвращает обновлённую задачу."""
    raise NotImplementedError


def finish_payout(conn, task: dict, *, decided_by: str, actor: str, cfg, note: str = "") -> dict:
    """Конечный переход в settled: haatpay.create_payout(idem_key=f'payout:{task_id}') → mandate.settle →
    transition('settled') → decided_by, extra.payout → событие task.settled {net, fee, decided_by}."""
    raise NotImplementedError


def finish_refund(conn, task: dict, *, to: str, actor: str, note: str = "", data: dict | None = None) -> dict:
    """Конечный переход с возвратом: to ∈ {expired, cancelled, rejected, refunded}.
    haatpay.create_refund(idem_key=f'refund:{task_id}') → mandate.release → transition(to) →
    событие task.<to> (data)."""
    raise NotImplementedError
