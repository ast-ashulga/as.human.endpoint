"""Ответы, ошибки, разбор template. Заглушка T01; пишет T08."""
import sqlite3

from hep.mcp_tools import ToolResult


def ok(data: dict, images: list[tuple[bytes, str]] | None = None) -> ToolResult:
    raise NotImplementedError


def parse_template(value) -> "str | dict":
    """dict → как есть; str, начинающаяся (после пробелов) с '{' → json.loads (ошибка → bad_input);
    иначе строка-ссылка."""
    raise NotImplementedError


def connect() -> sqlite3.Connection:
    """Новое соединение store.connect() на вызов."""
    raise NotImplementedError
