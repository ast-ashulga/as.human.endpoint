"""Чистая арифметика сроков (docs/protocol.md#сроки). Заглушка T01; пишет T06 (затем заморожен)."""
from datetime import timedelta

TASK_TTL = timedelta(hours=48)


def initial(created_at, sla) -> dict:
    """{deadline_at, work_by}."""
    raise NotImplementedError


def accept_by(offered_at, sla, work_by):
    """min(offered_at + accept_within, work_by)."""
    raise NotImplementedError


def complete_by(started_at, sla, work_by):
    """min(started_at + complete_within, work_by)."""
    raise NotImplementedError


def review_by(submitted_at, sla, deadline_at):
    """min(submitted_at + review_within, deadline_at)."""
    raise NotImplementedError


def sla_total(sla) -> timedelta:
    raise NotImplementedError
