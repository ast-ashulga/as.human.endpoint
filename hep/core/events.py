"""emit и получатели (T06, упрощённо; таблицу получателей доводит T25).

T06 знает двух получателей: подходящих исполнителей для `task.offered` и исполнителя
задачи для событий, адресованных ему. Остальные события (`task.pending`, `task.submitted`,
`template.created`, диспетчерская часть `task.disputed`/`task.refunded`) пока уходят без
получателей: событие пишется, доставки нет (T25).
"""
from hep import store
from hep.core import executors

# События, которые получает исполнитель задачи (contracts.md §8, таблица получателей)
EXECUTOR_KINDS = frozenset({
    "task.redo", "task.settled", "task.cancelled", "task.timeout", "task.expired",
    "task.disputed", "task.refunded",
})


def emit(conn, kind: str, task: dict | None, data: dict | None = None, *,
         recipients: list[str] | None = None, cfg=None) -> int:
    """Записать событие и доставки получателям. Если `recipients` не передан — вычисляется по
    таблице получателей. Транзакцию не открывает: событие и доставки пишутся атомарно вместе
    с изменением, которое его породило, поэтому вызов вне транзакции — ошибка программиста."""
    if not conn.in_transaction:
        raise RuntimeError("events.emit вызван вне транзакции (store.tx)")
    if recipients is None:
        recipients = _default_recipients(conn, kind, task, cfg)
    return store.event_insert(conn, kind, task["id"] if task else None, {} if data is None else data, recipients)


def _default_recipients(conn, kind: str, task: dict | None, cfg) -> list[str]:
    if task is None:
        return []
    if kind == "task.offered":
        if cfg is None:
            from hep.config import load_config

            cfg = load_config()
        return eligible_executors(conn, task, cfg)
    if kind in EXECUTOR_KINDS and task.get("executor_id"):
        return [task["executor_id"]]
    return []


def _required_skills(conn, task: dict) -> list[str]:
    """Навыки задачи: снимок в `terms.skills`; нет — из `assessed.skills` версии шаблона; нет и её — без требований."""
    terms = task.get("terms") or {}
    if terms.get("skills") is not None:
        return list(terms["skills"])
    from hep import templates

    template_id, _, version = (task.get("template_ref") or "").partition("@")
    record = templates.get_version(conn, template_id, version) if template_id and version else None
    return list(((record or {}).get("assessed") or {}).get("skills") or [])


def eligible_executors(conn, task: dict, cfg) -> list[str]:
    """Кому предлагать задачу (id по возрастанию): есть навыки шаблона (у диспетчера все),
    совпадает `route_to` (если задан), нет в `excluded`, нет задачи в `accepted`."""
    skills = _required_skills(conn, task)
    excluded = set(task.get("excluded") or ())
    busy = {r["executor_id"] for r in conn.execute("SELECT DISTINCT executor_id FROM task WHERE state = 'accepted'")}
    route_to = task.get("route_to")
    out = []
    for executor in executors.list_executors(conn):
        if executor["id"] in excluded or executor["id"] in busy:
            continue
        if route_to and not executors.handle_matches(executor, route_to):
            continue
        if not executors.has_skills(executor, skills, cfg):
            continue
        out.append(executor["id"])
    return out


def dispatcher_ids(conn, cfg) -> list[str]:
    """Зарегистрированные исполнители, совпадающие с HEP_DISPATCHERS (вид адреса не смешивается)."""
    return [e["id"] for e in executors.list_executors(conn) if executors.is_dispatcher(e, cfg)]


def principal_recipient(conn, mandate: dict) -> str | None:
    """principal.telegram → зарегистрированный исполнитель (его id), иначе None."""
    handle = (mandate.get("principal") or {}).get("telegram")
    if not handle:
        return None
    executor = executors.find_by_handle(conn, handle)
    return executor["id"] if executor else None
