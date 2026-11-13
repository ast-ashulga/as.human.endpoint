"""Цикл бота, маршрутизатор, контекст, ожидание текста. Заглушка T01; пишет T10."""
import sqlite3
from dataclasses import dataclass

from hep.bot.adapter import ChatAdapter, Incoming
from hep.config import Config

HANDLER_MODULES = ["hep.bot.executor", "hep.bot.dialog", "hep.bot.principal", "hep.bot.dispatcher", "hep.bot.notify"]


@dataclass
class Ctx:
    conn: sqlite3.Connection
    adapter: ChatAdapter
    cfg: Config
    executor: dict
    is_dispatcher: bool
    ev: Incoming

    def reply(self, text, buttons=None) -> int:
        raise NotImplementedError

    def expect_text(self, kind: str, payload: dict) -> None:
        """Следующий InText этого чата уйдёт обработчику @awaiting(kind)."""
        raise NotImplementedError


def command(name: str, role: str = "any"):
    """Регистрирует /name. role: any | principal | dispatcher; чужая роль → «Команда недоступна»."""
    raise NotImplementedError


def callback(prefix: str):
    """InButton с data 'prefix:…'."""
    raise NotImplementedError


def awaiting(kind: str):
    """Обработчик ожидаемого текста."""
    raise NotImplementedError


def renderer(kind: str):
    """notify: рендер события для получателя → список (text, buttons, photos)."""
    raise NotImplementedError


class Bot:
    def __init__(self, adapter, cfg, conn=None):
        raise NotImplementedError

    def step(self, poll_timeout: int = 25) -> None:
        """poll → для каждого входящего: register_executor; await → @awaiting; InButton → @callback;
        '/cmd' → @command; иначе → dialog.on_input. Затем core.sweep, затем notify.deliver_pending.
        Исключение в обработчике логируется и не роняет цикл."""
        raise NotImplementedError

    def run_forever(self) -> None:
        raise NotImplementedError
