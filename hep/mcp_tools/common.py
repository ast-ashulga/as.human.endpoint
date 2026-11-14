"""Ответы, ошибки, разбор template. T08."""
import json
import sqlite3

from hep import store
from hep.errors import HepError
from hep.mcp_tools import ToolResult


def ok(data: dict, images: list[tuple[bytes, str]] | None = None) -> ToolResult:
    return ToolResult(data=data, images=list(images or []))


DOUBLE_ENCODED_HINT = "template похоже закодирован в JSON дважды: передайте объект или строку JSON один раз"


def parse_template(value) -> "str | dict":
    """dict → как есть; str, начинающаяся (после пробелов) с '{' → json.loads (ошибка → bad_input);
    с `"{` или `"\\"{` (JSON, закодированный дважды) → bad_input с подсказкой (R36); иначе строка-ссылка."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        head = value.lstrip()
        if head.startswith('"{') or head.startswith('"\\"{'):
            raise HepError("bad_input", DOUBLE_ENCODED_HINT, {"hint": DOUBLE_ENCODED_HINT})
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


def int_arg(arguments: dict, key: str, *, default: int | None = None, lo: int | None = None,
            hi: int | None = None) -> int | None:
    """Целое (не bool) в [lo, hi]; нет ключа — default. Иначе bad_input."""
    if key not in arguments:
        return default
    value = arguments[key]
    bounds = "" if lo is None or hi is None else f" от {lo}–{hi}"
    if type(value) is not int or (lo is not None and value < lo) or (hi is not None and value > hi):
        raise HepError("bad_input", f"{key}: целое число{bounds}", {key: repr(value)})
    return value


def bool_arg(arguments: dict, key: str, default: bool = False) -> bool:
    value = arguments.get(key, default)
    if type(value) is not bool:
        raise HepError("bad_input", f"{key}: true или false", {key: repr(value)})
    return value


def str_arg(arguments: dict, key: str) -> "str | None":
    """Строка или отсутствует (None); иное — bad_input."""
    value = arguments.get(key)
    if value is not None and not isinstance(value, str):
        raise HepError("bad_input", f"{key}: нужна строка", {key: repr(value)})
    return value


def str_list_arg(arguments: dict, key: str) -> "list[str] | None":
    """Список строк или отсутствует (None); иное — bad_input."""
    value = arguments.get(key)
    if value is None:
        return None
    if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
        raise HepError("bad_input", f"{key}: нужен список строк", {key: repr(value)})
    return value
