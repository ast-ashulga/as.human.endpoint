"""Протокол чата и входящие события. FakeAdapter — заглушка T01, пишет T09; TelegramAdapter — hep/bot/telegram.py."""
from dataclasses import dataclass
from typing import Protocol

Button = tuple[str, str]                    # (подпись, callback_data ≤ 64 байт)


@dataclass
class Incoming:
    chat_id: int
    username: str | None = None
    name: str | None = None


@dataclass
class InText(Incoming):
    text: str = ""


@dataclass
class InButton(Incoming):
    data: str = ""
    message_id: int = 0
    callback_id: str = ""


@dataclass
class InLocation(Incoming):
    lat: float = 0
    lon: float = 0
    live: bool = False
    accuracy_m: float | None = None
    date: int = 0


@dataclass
class InPhoto(Incoming):
    file_id: str = ""
    unique_id: str = ""
    date: int = 0
    caption: str | None = None
    source: str = "telegram_photo"


@dataclass
class InUnsupported(Incoming):
    kind: str = ""


class ChatAdapter(Protocol):
    def poll(self, timeout: int) -> list[Incoming]: ...
    def send(self, chat_id: int, text: str, buttons: list[list[Button]] | None = None) -> int: ...   # message_id
    def request_location(self, chat_id: int, text: str) -> int: ...
    def remove_keyboard(self, chat_id: int, text: str) -> int: ...
    def clear_buttons(self, chat_id: int, message_id: int) -> None: ...
    def answer_button(self, callback_id: str, text: str | None = None) -> None: ...
    def send_photos(self, chat_id: int, photos: list[bytes]) -> None: ...      # альбом до 10
    def download(self, file_id: str) -> bytes: ...


class FakeAdapter:
    """Для тестов: inbox — очередь входящих (push_text/push_button/push_location/push_photo);
    outbox — список {'chat_id','text','buttons','kind','message_id'}; files: {file_id: bytes};
    last(chat_id) — последнее сообщение; buttons(chat_id) — плоский список кнопок последнего сообщения
    с кнопками; texts(chat_id). Реализует T09."""

    def __init__(self, *args, **kwargs):
        raise NotImplementedError
