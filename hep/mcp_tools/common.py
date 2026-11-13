"""Ответы, ошибки, разбор template. T08."""
import json
import sqlite3

from hep import store
from hep.errors import HepError
from hep.mcp_tools import ToolResult


def ok(data: dict, images: list[tuple[bytes, str]] | None = None) -> ToolResult:
    return ToolResult(data=data, images=list(images or []))


def parse_template(value) -> "str | dict":
    """dict → как есть; str, начинающаяся (после пробелов) с '{' → json.loads (ошибка → bad_input);
    иначе строка-ссылка."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        if value.lstrip().startswith("{"):
            try:
                parsed = json.loads(value)
            except ValueError as e:
                raise HepError("bad_input", "template: строка похожа на JSON-объект, но не разбирается",
                               {"reason": str(e)}) from None
            if not isinstance(parsed, dict):
                raise HepError("bad_input", "template: ожидается JSON-объект")
            return parsed
        return value
    raise HepError("bad_input", "template: нужна строка-ссылка или объект-описание",
                   {"got": type(value).__name__})


def connect() -> sqlite3.Connection:
    """Новое соединение store.connect() на вызов."""
    return store.connect()


def check_args(arguments: dict, allowed: set[str], required: tuple[str, ...] = ()) -> None:
    """Неизвестные аргументы и пропущенные обязательные — bad_input."""
    unknown = sorted(set(arguments) - allowed)
    if unknown:
        raise HepError("bad_input", "Неизвестные аргументы: " + ", ".join(unknown),
                       {"unknown": unknown, "allowed": sorted(allowed)})
    missing = [k for k in required if arguments.get(k) is None]
    if missing:
        raise HepError("bad_input", "Не хватает аргументов: " + ", ".join(missing), {"missing": missing})
