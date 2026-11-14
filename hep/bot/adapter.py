"""Протокол чата и входящие события. FakeAdapter — заглушка T01, пишет T09; TelegramAdapter — hep/bot/telegram.py."""
from dataclasses import dataclass
from typing import Protocol

Button = tuple[str, str]                    # (подпись, callback_data ≤ 64 байт)
CALLBACK_DATA_MAX = 64                      # лимит Telegram, в байтах UTF-8


def check_buttons(buttons: list[list[Button]]) -> None:
    """ValueError, если у какой-то кнопки callback_data пустая или длиннее 64 байт (одинаково для всех адаптеров)."""
    for row in buttons:
        for label, data in row:
            if not data or len(data.encode("utf-8")) > CALLBACK_DATA_MAX:
                raise ValueError(f"callback_data кнопки {label!r}: нужно 1..{CALLBACK_DATA_MAX} байт, "
                                 f"получено {len(data.encode('utf-8'))}")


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
    def edit_text(self, chat_id: int, message_id: int, text: str, buttons: list[list[Button]] | None = None) -> None: ...
    def set_commands(self, commands: list[tuple[str, str]]) -> None: ...      # меню «/» (setMyCommands)
    def get_me(self) -> dict: ...                                            # getMe: {id, username, first_name, …}
    def answer_button(self, callback_id: str, text: str | None = None) -> None: ...
    def send_photos(self, chat_id: int, photos: list[bytes]) -> None: ...      # альбом до 10
    def download(self, file_id: str) -> bytes: ...


class FakeAdapter:
    """Для тестов: inbox — очередь входящих (push_text/push_button/push_location/push_photo);
    outbox — список {'chat_id','text','buttons','kind','message_id'} (kind: text | request_location |
    remove_keyboard | photos; у photos ещё 'photos'); files: {file_id: bytes}; last(chat_id) — последнее
    сообщение; buttons(chat_id) — плоский список кнопок последнего сообщения с кнопками; texts(chat_id).
    Правки (T49): edit_text меняет text/buttons сообщения в outbox на месте (новых записей нет); edits — список
    {'chat_id','message_id','text','buttons'} всех правок по порядку; history(chat_id, message_id) — тексты
    сообщения от первого до последнего; commands — последний список set_commands; me — ответ get_me.
    Реализует T09."""

    def __init__(self):
        self.inbox: list[Incoming] = []
        self.outbox: list[dict] = []
        self.files: dict[str, bytes] = {}
        self.answers: list[tuple[str, str | None]] = []     # answer_button(callback_id, text)
        self.cleared: list[tuple[int, int]] = []            # clear_buttons(chat_id, message_id)
        self.edits: list[dict] = []                         # edit_text: {'chat_id','message_id','text','buttons'}
        self.commands: list[tuple[str, str]] = []           # последний set_commands
        self.me: dict = {"id": 1, "is_bot": True, "first_name": "Fake", "username": "fake_bot"}
        self._first: dict[tuple[int, int], str] = {}        # (chat_id, message_id) → исходный текст
        self._mid = 0
        self._cb = 0

    # --- вход ---
    def push_text(self, chat_id: int, text: str, username: str | None = None, name: str | None = None) -> None:
        self.inbox.append(InText(chat_id, username, name, text=text))

    def push_button(self, chat_id: int, data: str, message_id: int = 0, callback_id: str | None = None,
                    username: str | None = None, name: str | None = None) -> None:
        self._cb += 1
        self.inbox.append(InButton(chat_id, username, name, data=data, message_id=message_id,
                                   callback_id=callback_id or f"cb{self._cb}"))

    def push_location(self, chat_id: int, lat: float, lon: float, live: bool = False,
                      accuracy_m: float | None = None, date: int = 0,
                      username: str | None = None, name: str | None = None) -> None:
        self.inbox.append(InLocation(chat_id, username, name, lat=lat, lon=lon, live=live,
                                     accuracy_m=accuracy_m, date=date))

    def push_photo(self, chat_id: int, file_id: str, content: bytes | None = None, unique_id: str | None = None,
                   caption: str | None = None, date: int = 0, source: str = "telegram_photo",
                   username: str | None = None, name: str | None = None) -> None:
        """content (если задан) кладётся в files[file_id] для download."""
        if content is not None:
            self.files[file_id] = content
        self.inbox.append(InPhoto(chat_id, username, name, file_id=file_id, unique_id=unique_id or f"u_{file_id}",
                                  date=date, caption=caption, source=source))

    def poll(self, timeout: int = 0) -> list[Incoming]:
        out, self.inbox = self.inbox, []
        return out

    # --- выход ---
    def _put(self, chat_id: int, text: str, buttons, kind: str, **extra) -> int:
        self._mid += 1
        self.outbox.append({"chat_id": chat_id, "text": text, "buttons": buttons, "kind": kind,
                            "message_id": self._mid, **extra})
        self._first[(chat_id, self._mid)] = text
        return self._mid

    def send(self, chat_id: int, text: str, buttons: list[list[Button]] | None = None) -> int:
        if buttons:
            check_buttons(buttons)
        return self._put(chat_id, text, buttons, "text")

    def request_location(self, chat_id: int, text: str) -> int:
        return self._put(chat_id, text, None, "request_location")

    def remove_keyboard(self, chat_id: int, text: str) -> int:
        return self._put(chat_id, text, None, "remove_keyboard")

    def clear_buttons(self, chat_id: int, message_id: int) -> None:
        self.cleared.append((chat_id, message_id))
        for m in self.outbox:
            if m["chat_id"] == chat_id and m["message_id"] == message_id:
                m["buttons"] = None

    def edit_text(self, chat_id: int, message_id: int, text: str, buttons: list[list[Button]] | None = None) -> None:
        """Меняет текст и кнопки (buttons=None — без кнопок). Нет такого сообщения в этом чате — TelegramError,
        как у Telegram («message to edit not found»)."""
        from hep.bot.telegram import TelegramError          # отложенный импорт: telegram.py импортирует этот модуль
        if buttons:
            check_buttons(buttons)
        for m in self.outbox:
            if m["chat_id"] == chat_id and m["message_id"] == message_id:
                m["text"], m["buttons"] = text, buttons or None
                self.edits.append({"chat_id": chat_id, "message_id": message_id, "text": text,
                                   "buttons": buttons or None})
                return
        raise TelegramError("Bad Request: message to edit not found", 400)

    def set_commands(self, commands: list[tuple[str, str]]) -> None:
        self.commands = list(commands)

    def get_me(self) -> dict:
        return dict(self.me)

    def answer_button(self, callback_id: str, text: str | None = None) -> None:
        self.answers.append((callback_id, text))

    def send_photos(self, chat_id: int, photos: list[bytes]) -> None:
        self._put(chat_id, "", None, "photos", photos=list(photos))

    def download(self, file_id: str) -> bytes:
        if file_id not in self.files:
            from hep.bot.telegram import TelegramError      # отложенный импорт: telegram.py импортирует этот модуль
            raise TelegramError("file not found")
        return self.files[file_id]

    # --- проверка ---
    def _of(self, chat_id: int) -> list[dict]:
        return [m for m in self.outbox if m["chat_id"] == chat_id]

    def last(self, chat_id: int) -> dict | None:
        msgs = self._of(chat_id)
        return msgs[-1] if msgs else None

    def buttons(self, chat_id: int) -> list[Button]:
        for m in reversed(self._of(chat_id)):
            if m["buttons"]:
                return [b for row in m["buttons"] for b in row]
        return []

    def history(self, chat_id: int, message_id: int) -> list[str]:
        """Тексты сообщения: исходный и после каждой правки."""
        out = [self._first[(chat_id, message_id)]] if (chat_id, message_id) in self._first else []
        return out + [e["text"] for e in self.edits if e["chat_id"] == chat_id and e["message_id"] == message_id]

    def texts(self, chat_id: int) -> list[str]:
        return [m["text"] for m in self._of(chat_id) if m["kind"] != "photos"]
