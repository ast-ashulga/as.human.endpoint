"""Жизненный цикл на стороне исполнителя (T14 скелет, T23): take, hide, abort, submit, cancel_task,
available_tasks, my_tasks; нижний уровень для таймеров (T22): timeout, requeue, expire.

Публичные функции открывают транзакцию сами; в начале — `timers.apply_due`. Задача всегда
загружается внутри той же транзакции, в которой меняется (R16); состояние меняет только
`_task.transition` / `finish_*`. Ошибки исполнителю: `task_unavailable` (уже не доступна),
`executor_busy`, `forbidden`, `bad_result`; агенту: `task_not_found`, `too_late`.
"""
from hep import clock, slots, store, templates
from hep.config import load_config
from hep.core import _task, deadlines, events, executors, mandate, timers, views
from hep.errors import HepError

CANCELLABLE = ("pending", "offered", "accepted")


def _unavailable(task_id) -> HepError:
    return HepError("task_unavailable", "Задание уже недоступно", {"task_id": task_id})


def _actor(executor: dict) -> str:
    """В историю (её видит агент) пишется псевдоним исполнителя, не идентификатор."""
    return executor.get("alias") or "исполнитель"


def cancel_task(conn, *, agent_id, task_id, reason, mandate_id=None) -> dict:
    """Отмена агентом из pending/offered/accepted, пока результат ни разу не сдавался; иначе `too_late`.
    Деньги возвращаются принципалу (`finish_refund`), взявший исполнитель получает `task.cancelled`.
    Повторная отмена уже отменённой задачи возвращает её вид. Мандат — `load_owned` (R23): отозванный или
    истёкший мандат не мешает отменить свою открытую задачу."""
    if not isinstance(reason, str) or not reason.strip():
        raise HepError("bad_input", "reason: нужна причина отмены")
    with store.tx(conn):
        m = mandate.load_owned(conn, mandate_id, agent_id)
        _task.load_for_mandate(conn, task_id, m["id"])      # чужая/неизвестная — task_not_found до таймеров (R45)
        timers.apply_due(conn, task_id)
        task = _task.load_for_mandate(conn, task_id, m["id"])
        if task["state"] == "cancelled":
            return views.agent_view(conn, task)
        if task["state"] not in CANCELLABLE or task["ever_submitted"]:
            raise HepError("too_late", "Отменить уже нельзя: результат сдавался или задача закрыта",
                           {"state": task["state"]})
        _task.finish_refund(conn, task, to="cancelled", actor=agent_id, note=reason,
                            data={"reason": reason})
        return views.agent_view(conn, task)


def _tasks_of(conn, where: str, args: tuple) -> list[dict]:
    ids = [r["id"] for r in conn.execute(f"SELECT id FROM task WHERE {where} ORDER BY created_at, rowid", args)]
    for task_id in ids:
        timers.apply_due(conn, task_id)
    return [t for t in (_task.load(conn, task_id) for task_id in ids) if t is not None]


def available_tasks(conn, executor_id, cfg=None) -> list[dict]:
    """Предложения, подходящие исполнителю (offered, он в числе тех, кому их предлагают, не скрыто):
    `executor_view` каждой, старые первыми."""
    cfg = cfg or load_config()
    with store.tx(conn):
        out = []
        for task in _tasks_of(conn, "state = 'offered'", ()):
            if task["state"] == "offered" and executor_id in events.eligible_executors(conn, task, cfg):
                out.append(views.view_for_executor(conn, task))
        return out


def my_tasks(conn, executor_id) -> list[dict]:
    """Задачи исполнителя в accepted, submitted и disputed: `executor_view` каждой."""
    with store.tx(conn):
        tasks = _tasks_of(conn, "executor_id = ? AND state IN ('accepted', 'submitted', 'disputed')", (executor_id,))
        return [views.view_for_executor(conn, t) for t in tasks if t["state"] in ("accepted", "submitted", "disputed")]


def take(conn, *, executor_id, task_id, cfg=None) -> dict:
    """Взять предложение. Порядок: задача `offered` и не скрыта исполнителем (иначе `task_unavailable`) →
    исполнитель зарегистрирован, у него навыки шаблона и он адресат `route_to` (иначе `forbidden`) →
    нет другой задачи в работе (`executor_busy`) → условный переход offered → accepted, `complete_by`.
    Возвращает `executor_view` задачи."""
    cfg = cfg or load_config()
    with store.tx(conn):
        timers.apply_due(conn, task_id)
        task = _task.load(conn, task_id)
        if task is None or task["state"] != "offered" or executor_id in (task.get("excluded") or ()):
            raise _unavailable(task_id)
        executor = executors.get_executor(conn, executor_id)
        if executor is None:
            raise HepError("forbidden", "Сначала зарегистрируйтесь: /start")
        skills = list((task.get("terms") or {}).get("skills") or [])
        if not executors.has_skills(executor, skills, cfg):
            raise HepError("forbidden", "Для этого задания нужны навыки, которых у вас нет")
        if task.get("route_to") and not executors.handle_matches(executor, task["route_to"]):
            raise HepError("forbidden", "Это задание адресовано другому исполнителю")
        busy = executors.busy_task(conn, executor_id)
        if busy and busy != task_id:
            raise HepError("executor_busy", "У вас уже есть задание в работе")
        now = clock.now()
        record = views.template_of(conn, task)
        task["executor_id"] = executor_id
        task["complete_by"] = deadlines.complete_by(now, record["content"]["sla"], task["work_by"])
        _task.transition(conn, task, "accepted", actor=_actor(executor), expect="offered")
        if record["status"] == "draft" and executors.is_dispatcher(executor, cfg):
            # черновик, который взял диспетчер, считается проверенным (protocol.md, правила переходов)
            templates.set_status(conn, record["id"], record["version"], screened=True)
        return views.view_for_executor(conn, task)


def submit(conn, *, executor_id, task_id, result, cfg=None) -> dict:
    """Сдать результат: задача `accepted` у этого исполнителя; весь результат проверяется
    `slots.check_result` (`bad_result` — состояние не меняется); `ever_submitted = 1`, `submitted_at`,
    `review_by`, accepted → submitted, событие `task.submitted`. Возвращает {task_id, state, review_by}."""
    cfg = cfg or load_config()
    with store.tx(conn):
        timers.apply_due(conn, task_id)
        task = _task.load(conn, task_id)
        if task is None or task["state"] != "accepted":
            raise _unavailable(task_id)
        if task.get("executor_id") != executor_id:
            raise HepError("forbidden", "Это задание выполняет другой исполнитель")
        record = views.template_of(conn, task)
        checked = slots.check_result(record["content"], task["rendered"], result,
                                     lenient=bool((task.get("terms") or {}).get("lenient")))
        now = clock.now()
        task["result"] = checked
        task["ever_submitted"] = 1
        task["submitted_at"] = clock.iso(now)
        task["review_by"] = deadlines.review_by(now, record["content"]["sla"], task["deadline_at"])
        executor = executors.get_executor(conn, executor_id) or {}
        _task.transition(conn, task, "submitted", actor=_actor(executor), expect="accepted")
        mandate_doc = store.doc_get(conn, "mandate", task["mandate_id"]) or {}
        principal = events.principal_recipient(conn, mandate_doc)
        events.emit(conn, "task.submitted", task, {}, recipients=[principal] if principal else [], cfg=cfg)
        return {"task_id": task["id"], "state": task["state"], "review_by": task["review_by"]}


def hide(conn, *, executor_id, task_id) -> dict:
    """«Скрыть» предложение (только `offered`, иначе `task_unavailable`). Адресат адресной задачи →
    `expire` («отказался адресат», без рассылки — R59): предложить её больше некому; любой другой —
    добавляется в `excluded` (без дублей), задача ему больше не предлагается. Возвращает {task_id, state}."""
    with store.tx(conn):
        timers.apply_due(conn, task_id)
        task = _task.load(conn, task_id)
        if task is None or task["state"] != "offered":
            raise _unavailable(task_id)
        executor = executors.get_executor(conn, executor_id) or {"id": executor_id}
        if task.get("route_to") and executors.handle_matches(executor, task["route_to"]):
            # адресат уже получил «Скрыто»: «срок вышел» ему не нужен, другим задачу не предлагали (R59)
            expire(conn, task, "отказался адресат", recipients=[])
        elif executor_id not in (task.get("excluded") or []):
            task["excluded"] = [*(task.get("excluded") or []), executor_id]
            _task.save(conn, task)
        return {"task_id": task["id"], "state": task["state"]}


def abort(conn, *, executor_id, task_id, reason, cfg=None) -> str:
    """Отказ исполнителя от взятой задачи. Причина обязательна (`bad_input`); задача `accepted`
    (иначе `task_unavailable`) этого исполнителя (иначе `forbidden`). Запись в `aborts`, событие
    `task.aborted {reason}`, затем первое подходящее правило (`_after_abort`).
    Возвращает 'returned' | 'closed' | 'requeued'."""
    if not isinstance(reason, str) or not reason.strip():
        raise HepError("bad_input", "reason: нужна причина отказа")
    cfg = cfg or load_config()
    with store.tx(conn):
        timers.apply_due(conn, task_id)
        task = _task.load(conn, task_id)
        if task is None or task["state"] != "accepted":
            raise _unavailable(task_id)
        if task.get("executor_id") != executor_id:
            raise HepError("forbidden", "Это задание выполняет другой исполнитель")
        _record_abort(conn, task, reason)
        events.emit(conn, "task.aborted", task, {"reason": reason}, cfg=cfg)
        return _after_abort(conn, task, cfg)


def timeout(conn, task: dict) -> str:
    """Для таймеров (T22): вышел `complete_by` у задачи `accepted` — то же, что `abort` с причиной
    «срок вышел», но событие `task.timeout {outcome}` вместо `task.aborted`. Получатель — исполнитель,
    вычисляется до того, как `executor_id` обнуляется (R16). Нижний уровень: транзакция вызывающего,
    `timers.apply_due` не вызывает (его вызывает T22). Возвращает исход."""
    if task.get("state") != "accepted" or not task.get("executor_id"):
        raise _unavailable(task.get("id"))
    recipient = task["executor_id"]
    _record_abort(conn, task, "срок вышел")
    outcome = _after_abort(conn, task, None)
    events.emit(conn, "task.timeout", task, {"outcome": outcome}, recipients=[recipient])
    return outcome


def requeue(conn, task: dict, cfg=None) -> None:
    """Вернуть взятую задачу в очередь: исполнитель — в `excluded`, `executor_id = NULL`. После двух
    переназначений (`reassign_count >= 2`) — `expire`. Иначе `offered`, `reassign_count += 1`,
    новый `accept_by` от текущего момента, событие `task.offered`. Транзакция вызывающего."""
    executor_id = task.get("executor_id")
    actor = _actor(executors.get_executor(conn, executor_id) or {}) if executor_id else "система"
    if executor_id and executor_id not in (task.get("excluded") or []):
        task["excluded"] = [*(task.get("excluded") or []), executor_id]
    task["executor_id"] = None
    task["complete_by"] = None
    if (task.get("reassign_count") or 0) >= 2:
        # задачу брали: исполнитель уже знает (ответ на abort или task.timeout), рассылка
        # «невзятой» задачи по адресатам предложения здесь не нужна (R46)
        expire(conn, task, "исчерпаны переназначения", recipients=[])
        return
    now = clock.now()
    sla = views.template_of(conn, task)["content"]["sla"]
    task["reassign_count"] = (task.get("reassign_count") or 0) + 1
    task["offered_at"] = clock.iso(now)
    task["accept_by"] = deadlines.accept_by(now, sla, task["work_by"])
    _task.transition(conn, task, "offered", actor=actor, note="переназначение", expect="accepted")
    events.emit(conn, "task.offered", task, {}, cfg=cfg)


def expire(conn, task: dict, note: str, *, recipients: list[str] | None = None) -> dict:
    """Закрыть задачу как `expired` с возвратом денег (`_task.finish_refund`; из pending | offered |
    accepted). `executor_id` не трогает: если он есть, исполнитель получает `task.expired`.
    `recipients=None` — получатели по таблице (T25); после abort/timeout взятой задачи — `[]` (R46)."""
    return _task.finish_refund(conn, task, to="expired", actor="система", note=note, recipients=recipients)


def _record_abort(conn, task: dict, reason: str) -> None:
    executor_id = task["executor_id"]
    executor = executors.get_executor(conn, executor_id) or {}
    task["aborts"] = [*(task.get("aborts") or []), {
        "executor_id": executor_id, "alias": executor.get("alias"), "reason": reason,
        "at": clock.iso(clock.now())}]
    _task.save(conn, task)


def _after_abort(conn, task: dict, cfg) -> str:
    """Первое подходящее правило отказа (protocol.md): 1) результат уже сдавался → `submitted` с прежним
    результатом, доработок больше нет, `review_by` заново, событие `task.submitted` (R87) → 'returned'; 2) адресная или `work_by` уже прошёл
    (R60: переназначать некуда — новый `accept_by` был бы в прошлом) → `expired` → 'closed';
    3) иначе `requeue` → 'requeued' (или 'closed', если переназначения исчерпаны и задача закрыта)."""
    executor = executors.get_executor(conn, task["executor_id"]) or {}
    if task.get("ever_submitted"):
        content = views.template_of(conn, task)["content"]
        task["redo_count"] = max(int(content.get("redo_limit") or 0), task.get("redo_count") or 0)
        task["review_by"] = deadlines.review_by(clock.now(), content["sla"], task["deadline_at"])
        task["complete_by"] = None
        _task.transition(conn, task, "submitted", actor=_actor(executor),
                         note="отказ во время доработки: прежний результат", expect="accepted")
        # принципал снова решает по задаче: `task.submitted` — получатели как у обычной сдачи (R87)
        events.emit(conn, "task.submitted", task, {}, cfg=cfg)
        return "returned"
    work_over = clock.now() >= clock.parse_iso(task["work_by"])
    if task.get("route_to") or work_over:
        task["executor_id"] = None
        task["complete_by"] = None
        # задачу брали: исполнитель уже знает (ответ на abort или task.timeout) — без рассылки (R46)
        expire(conn, task, "отказался адресат" if task.get("route_to") else "срок выполнения вышел",
               recipients=[])
        return "closed"
    requeue(conn, task, cfg)
    return "requeued" if task["state"] == "offered" else "closed"
