"""Чистая арифметика сроков (docs/protocol.md#сроки). Заморожен после T06.

Все сроки задачи укладываются в 48 часов от создания. Функции принимают `datetime`
(или строку ISO 8601 — её разбирает `clock.parse_iso`) и возвращают `datetime` в UTC;
`sla` — объект шаблона `{accept_within, complete_within, review_within}` (ISO-длительности).
В базе сроки лежат строками: `_task.save` сама превращает `datetime` в строку через `clock.iso`.
"""
from datetime import datetime, timedelta

from hep import clock

TASK_TTL = timedelta(hours=48)


def _dt(value) -> datetime:
    return clock.parse_iso(value) if isinstance(value, str) else value


def _dur(sla: dict, key: str) -> timedelta:
    return clock.parse_duration(sla[key])


def initial(created_at, sla) -> dict:
    """{deadline_at, work_by}: deadline_at = created_at + 48 ч (не продлевается ничем);
    work_by = deadline_at − review_within, но не раньше created_at (шаблон с review_within
    дольше 48 ч проверка шаблона не пропускает, это лишь защита от срока «до создания»)."""
    created = _dt(created_at)
    deadline_at = created + TASK_TTL
    work_by = max(created, deadline_at - _dur(sla, "review_within"))
    return {"deadline_at": deadline_at, "work_by": work_by}


def accept_by(offered_at, sla, work_by):
    """min(offered_at + accept_within, work_by)."""
    return min(_dt(offered_at) + _dur(sla, "accept_within"), _dt(work_by))


def complete_by(started_at, sla, work_by):
    """min(started_at + complete_within, work_by)."""
    return min(_dt(started_at) + _dur(sla, "complete_within"), _dt(work_by))


def review_by(submitted_at, sla, deadline_at):
    """min(submitted_at + review_within, deadline_at)."""
    return min(_dt(submitted_at) + _dur(sla, "review_within"), _dt(deadline_at))


def sla_total(sla) -> timedelta:
    return _dur(sla, "accept_within") + _dur(sla, "complete_within") + _dur(sla, "review_within")
