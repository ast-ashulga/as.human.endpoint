"""Доставка событий и реестр рендереров. Заглушка T01; пишут T12 и T46."""


def deliver_pending(bot) -> int:
    """store.pending_deliveries → renderer → adapter → mark_delivered. Возвращает число доставленных."""
    raise NotImplementedError
