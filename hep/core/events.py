"""emit и получатели: таблица `contracts.md` §8 «События».

Кому что уходит: `task.offered` — подходящим исполнителям; `task.pending`, `template.created` —
диспетчерам; `task.submitted` — принципалу (если он писал боту); `task.redo|settled|timeout` —
исполнителю задачи; `task.disputed|refunded` — исполнителю и диспетчерам (без дублей);
`task.cancelled|expired` — исполнителю, а по задаче, которую никто не взял, — адресатам её
`task.offered`, которым предложение уже доставлено (R35, R40); `task.rejected|aborted` и `pay.*` — никому.
"""
from hep import store
from hep.core import executors

# Только исполнитель задачи (если он есть)
EXECUTOR_KINDS = frozenset({"task.redo", "task.settled", "task.timeout"})
# Исполнитель, а если задачу никто не взял, — адресаты её `task.offered` с уже доставленным предложением (R40)
UNTAKEN_TO_OFFERED_KINDS = frozenset({"task.cancelled", "task.expired"})
# Исполнитель и диспетчеры
EXECUTOR_AND_DISPATCHER_KINDS = frozenset({"task.disputed", "task.refunded"})
# Диспетчеры
DISPATCHER_KINDS = frozenset({"task.pending", "template.created"})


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
    if kind in DISPATCHER_KINDS:
        return dispatcher_ids(conn, _cfg(cfg))
    if task is None:
        return []
    executor_id = task.get("executor_id")
    if kind == "task.offered":
        return eligible_executors(conn, task, _cfg(cfg))
    if kind == "task.submitted":
        mandate = store.doc_get(conn, "mandate", task["mandate_id"]) if task.get("mandate_id") else None
        recipient = principal_recipient(conn, mandate) if mandate else None
        return [recipient] if recipient else []
    if kind in EXECUTOR_KINDS:
        return [executor_id] if executor_id else []
    if kind in UNTAKEN_TO_OFFERED_KINDS:
        return [executor_id] if executor_id else _offer_recipients(conn, task["id"])
    if kind in EXECUTOR_AND_DISPATCHER_KINDS:
        return _unique(([executor_id] if executor_id else []) + dispatcher_ids(conn, _cfg(cfg)))
    return []


def _cfg(cfg):
    """`cfg=None` читается из окружения только когда нужен."""
    if cfg is not None:
        return cfg
    from hep.config import load_config

    return load_config()


def _unique(ids: list[str]) -> list[str]:
    return list(dict.fromkeys(ids))


def _offer_recipients(conn, task_id: str) -> list[str]:
    """Адресаты `task.offered` этой задачи, которым предложение уже доставлено (`delivered_at` не NULL),
    без дублей (R40). Кто предложения не получил (бот выключен, доставка в очереди), об отмене не узнаёт."""
    rows = conn.execute(
        "SELECT d.recipient FROM event_delivery d JOIN events e ON e.id = d.event_id "
        "WHERE e.kind = 'task.offered' AND e.task_id = ? AND d.delivered_at IS NOT NULL ORDER BY d.event_id, d.recipient", (task_id,),
    ).fetchall()
    return _unique([r["recipient"] for r in rows])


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
