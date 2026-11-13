"""TelegramAdapter (urllib, long polling, разбор апдейтов). Заглушка T01; пишет T09."""


class TelegramAdapter:
    """Реализует ChatAdapter поверх Telegram Bot API. Бот ничего не знает о Telegram, кроме этого файла."""

    def __init__(self, token: str, timeout: int = 25):
        raise NotImplementedError


def parse_update(update: dict):
    """Чистая функция: апдейт Bot API → Incoming | None."""
    raise NotImplementedError
