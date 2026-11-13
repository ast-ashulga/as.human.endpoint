"""Проверки мандата, ledger, get_mandate. Заглушка T01; load_checked/check_*/reserve/settle/release
пишет T06 (его карточка — источник сигнатур), get_mandate — T20."""


def get_mandate(conn, *, agent_id, mandate_id=None) -> dict:
    """Мандат агента: лимиты, остаток, статус (T20)."""
    raise NotImplementedError
