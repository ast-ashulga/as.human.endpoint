"""take, submit, cancel_task, available_tasks, my_tasks (T14 — скелет); hide, abort, переназначение,
истечение — T23.

Публичные функции открывают транзакцию сами; в начале — `timers.apply_due`. Задача всегда
загружается внутри той же транзакции, в которой меняется (R16); состояние меняет только
`_task.transition` / `finish_*`. Ошибки исполнителю: `task_unavailable` (уже не доступна),
`executor_busy`, `forbidden`, `bad_result`; агенту: `task_not_found`, `too_late`.
"""
from hep import clock, slots, store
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
    Повторная отмена уже отменённой задачи возвращает её вид."""
    if not isinstance(reason, str) or not reason.strip():
        raise HepError("bad_input", "reason: нужна причина отмены")
    with store.tx(conn):
        m = mandate.load_checked(conn, mandate_id, agent_id)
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
    """Задачи исполнителя в accepted и submitted: `executor_view` каждой."""
    with store.tx(conn):
        tasks = _tasks_of(conn, "executor_id = ? AND state IN ('accepted', 'submitted')", (executor_id,))
        return [views.view_for_executor(conn, t) for t in tasks if t["state"] in ("accepted", "submitted")]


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
        if executors.busy_task(conn, executor_id):
            raise HepError("executor_busy", "У вас уже есть задание в работе")
        now = clock.now()
        sla = views.template_of(conn, task)["content"]["sla"]
        task["executor_id"] = executor_id
        task["complete_by"] = deadlines.complete_by(now, sla, task["work_by"])
        _task.transition(conn, task, "accepted", actor=_actor(executor), expect="offered")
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
    raise NotImplementedError


def abort(conn, *, executor_id, task_id, reason, cfg=None) -> str:
    """'returned' | 'closed' | 'requeued'."""
    raise NotImplementedError
