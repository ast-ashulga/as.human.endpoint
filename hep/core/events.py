"""emit и получатели. Заглушка T01; пишут T06 (скелет) и T25."""


def emit(conn, kind: str, task: dict | None, data: dict | None = None, *,
         recipients: list[str] | None = None, cfg=None) -> int:
    """Если recipients не передан — вычисляется по таблице получателей (contracts.md §8).
    Пишет через store.event_insert."""
    raise NotImplementedError


def eligible_executors(conn, task: dict, cfg) -> list[str]:
    raise NotImplementedError


def dispatcher_ids(conn, cfg) -> list[str]:
    """Зарегистрированные исполнители, совпадающие с HEP_DISPATCHERS."""
    raise NotImplementedError


def principal_recipient(conn, mandate: dict) -> str | None:
    """principal.telegram → зарегистрированный исполнитель."""
    raise NotImplementedError
