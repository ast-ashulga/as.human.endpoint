"""emit и получатели: таблица `contracts.md` §8 «События».

Кому что уходит: `task.offered` — подходящим исполнителям; `task.pending`, `template.created` —
диспетчерам; `task.submitted` — принципалу (если он писал боту); `task.redo|settled|timeout` —
исполнителю задачи; `task.disputed|refunded` — исполнителю и диспетчерам (без дублей);
`task.cancelled|expired` — исполнителю, а по задаче, которую никто не взял, — адресатам её
`task.offered`, которым предложение уже доставлено, кроме отказавшихся из `task.excluded` (R35, R40, R72);
если предложение не доставлено никому (задача была в `pending`), — диспетчерам, которым доставлено её
`task.pending` (R88; бот только правит их карточку);
`task.rejected|aborted` и `pay.*` — никому. К `task.redo|settled|disputed|refunded` добавляется принципал,
если ему доставлен `task.submitted` этой задачи (R76; бот правит его карточку, нового сообщения нет).
"""
from hep import store
from hep.core import executors

# Только исполнитель задачи (если он есть)
EXECUTOR_KINDS = frozenset({"task.redo", "task.settled", "task.timeout"})
# Исполнитель, а если задачу никто не взял, — адресаты её `task.offered` с уже доставленным предложением (R40)
UNTAKEN_TO_OFFERED_KINDS = frozenset({"task.cancelled", "task.expired"})
# Исполнитель и диспетчеры
EXECUTOR_AND_DISPATCHER_KINDS = frozenset({"task.disputed", "task.refunded"})
# К получателям этих видов добавляется принципал, которому доставлен `task.submitted` задачи (R76)
PRINCIPAL_DECISION_KINDS = frozenset({"task.redo", "task.settled", "task.disputed", "task.refunded"})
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
        base = [executor_id] if executor_id else []
    elif kind in UNTAKEN_TO_OFFERED_KINDS:
        if executor_id:
            return [executor_id]
        offered = _offer_recipients(conn, task["id"], task.get("excluded"))
        if offered or _offer_delivered(conn, task["id"]):
            return offered
        return _pending_recipients(conn, task["id"])      # задача не дошла до `offered`: R88
    elif kind in EXECUTOR_AND_DISPATCHER_KINDS:
        base = ([executor_id] if executor_id else []) + dispatcher_ids(conn, _cfg(cfg))
    else:
        return []
    if kind in PRINCIPAL_DECISION_KINDS:
        base = base + _principal_after_submitted(conn, task)
    return _unique(base)


def _cfg(cfg):
    """`cfg=None` читается из окружения только когда нужен."""
    if cfg is not None:
        return cfg
    from hep.config import load_config

    return load_config()


def _unique(ids: list[str]) -> list[str]:
    return list(dict.fromkeys(ids))


def _principal_after_submitted(conn, task: dict) -> list[str]:
    """Принципал мандата задачи (`principal_recipient`), если ему доставлен (`delivered_at` не NULL) хотя бы
    один `task.submitted` этой задачи; иначе `[]` (R76). Не получавшему «Сдано» карточку править нечего."""
    mandate = store.doc_get(conn, "mandate", task["mandate_id"]) if task.get("mandate_id") else None
    recipient = principal_recipient(conn, mandate) if mandate else None
    if not recipient:
        return []
    row = conn.execute(
        "SELECT 1 FROM event_delivery d JOIN events e ON e.id = d.event_id "
        "WHERE e.kind = 'task.submitted' AND e.task_id = ? AND d.recipient = ? AND d.delivered_at IS NOT NULL LIMIT 1",
        (task["id"], recipient),
    ).fetchone()
    return [recipient] if row else []


def _offer_recipients(conn, task_id: str, excluded=()) -> list[str]:
    """Адресаты `task.offered` этой задачи, которым предложение уже доставлено (`delivered_at` не NULL),
    без дублей (R40), кроме отказавшихся (`excluded`, R72). Кто предложения не получил (бот выключен,
    доставка в очереди), об отмене не узнаёт."""
    rows = conn.execute(
        "SELECT d.recipient FROM event_delivery d JOIN events e ON e.id = d.event_id "
        "WHERE e.kind = 'task.offered' AND e.task_id = ? AND d.delivered_at IS NOT NULL ORDER BY d.event_id, d.recipient", (task_id,),
    ).fetchall()
    skip = set(excluded or ())
    return _unique([r["recipient"] for r in rows if r["recipient"] not in skip])


def _offer_delivered(conn, task_id: str) -> bool:
    """Доставлено ли хоть кому-то `task.offered` этой задачи (в том числе отказавшемуся)."""
    return conn.execute(
        "SELECT 1 FROM event_delivery d JOIN events e ON e.id = d.event_id "
        "WHERE e.kind = 'task.offered' AND e.task_id = ? AND d.delivered_at IS NOT NULL LIMIT 1", (task_id,),
    ).fetchone() is not None


def _pending_recipients(conn, task_id: str) -> list[str]:
    """Диспетчеры, которым доставлено (`delivered_at` не NULL) `task.pending` этой задачи, без дублей (R88):
    у них осталась карточка «на одобрение», которую бот закроет строкой исхода."""
    rows = conn.execute(
        "SELECT d.recipient FROM event_delivery d JOIN events e ON e.id = d.event_id "
        "WHERE e.kind = 'task.pending' AND e.task_id = ? AND d.delivered_at IS NOT NULL "
        "ORDER BY d.event_id, d.recipient", (task_id,),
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
