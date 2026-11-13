"""Время. Единственный источник «сейчас» — now(); datetime.now() напрямую запрещён.
Замороженный модуль (T01)."""
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

UTC = timezone.utc
_frozen: datetime | None = None

_DURATION = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


def now() -> datetime:
    """Текущее время UTC (или замороженное в тестах)."""
    return _frozen if _frozen is not None else datetime.now(UTC)


def freeze(dt: datetime | None) -> None:
    """Только для тестов: зафиксировать время; None — разморозить."""
    global _frozen
    if dt is not None and dt.tzinfo is None:
        raise ValueError("freeze: нужен datetime с tzinfo")
    _frozen = dt.astimezone(UTC) if dt is not None else None


def advance(delta: timedelta) -> None:
    """Только для тестов: сдвинуть замороженное время вперёд."""
    global _frozen
    if _frozen is None:
        raise RuntimeError("advance: часы не заморожены (сначала freeze)")
    _frozen = _frozen + delta


def iso(dt: datetime) -> str:
    """'2026-11-13T09:00:00+00:00' — UTC, без микросекунд."""
    if dt.tzinfo is None:
        raise ValueError("iso: нужен datetime с tzinfo")
    return dt.astimezone(UTC).replace(microsecond=0).isoformat()


def parse_iso(s: str) -> datetime:
    """Разбор ISO 8601 (допускается суффикс Z); без пояса считается UTC."""
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def parse_duration(s: str) -> timedelta:
    """'PT12H', 'P1DT2H30M', 'PT45S'; иначе ValueError."""
    m = _DURATION.match(s) if isinstance(s, str) else None
    # Пустые 'P' и 'PT' (и 'P1DT' с висящим T) не годятся: нужен хотя бы один компонент.
    if not m or not any(m.groups()) or s.endswith("T"):
        raise ValueError(f"Некорректная длительность: {s!r}")
    d, h, mi, sec = (int(x) if x else 0 for x in m.groups())
    return timedelta(days=d, hours=h, minutes=mi, seconds=sec)


def fmt_local(dt: datetime, tz: str) -> str:
    """'14.11 12:00' в часовом поясе бота."""
    return dt.astimezone(ZoneInfo(tz)).strftime("%d.%m %H:%M")
