"""Действия диспетчера. Импортирует ТОЛЬКО бот (hep/bot/): граница доверия, см. tests/test_trust_boundary.py.

Каждая публичная функция открывает свою транзакцию (`store.tx`), принимает обязательный keyword `dispatcher_id`
и необязательный `cfg` и первым делом проверяет, что вызывающий — зарегистрированный диспетчер
(`executors.is_dispatcher` по `cfg`): иначе `forbidden`, до любых чтений и записей (R50). Режима «без проверки» нет.

Деньги двигают только `_task.finish_refund` / `review.resolve` (условный переход раньше денег).
"""
from hep import clock, store, templates
from hep.config import load_config
from hep.core import _task, deadlines, events, executors, review, timers, views
from hep.errors import HepError

MIN_DESCRIPTION = 40
VISIBILITIES = ("private", "public")
_OPEN_STATES = ("pending", "offered", "accepted", "submitted", "disputed")
_FORBIDDEN = "Действие доступно только диспетчеру"


# --- общее ------------------------------------------------------------------------------------

def _require_dispatcher(conn, dispatcher_id, cfg) -> None:
    """`forbidden`, если вызывающий не зарегистрированный исполнитель-диспетчер (в том числе `None`)."""
    executor = executors.get_executor(conn, dispatcher_id)
    if executor is None or not executors.is_dispatcher(executor, cfg or load_config()):
        raise HepError("forbidden", _FORBIDDEN)


def _find(conn, ref) -> dict:
    """Запись версии по ссылке `id@version`; без версии — последняя версия шаблона. Видимость не проверяется:
    диспетчер видит любые версии. Нет такой — `template_not_found`."""
    tid, ver = templates.parse_ref(ref)
    if ver is not None:
        rec = templates.get_version(conn, tid, ver)
    else:
        versions = [r["version"] for r in conn.execute("SELECT version FROM template_version WHERE id = ?", (tid,))]
        rec = templates.get_version(conn, tid, max(versions, key=templates._semver)) if versions else None
    if rec is None:
        raise HepError("template_not_found", f"Шаблон {ref} не найден", {"ref": ref})
    return rec


def _need_text(value, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise HepError("bad_input", f"{what} обязательна")
    return value.strip()


def _load_task(conn, task_id) -> dict:
    """Задача после ленивых таймеров; нет такой — `task_not_found`."""
    if not isinstance(task_id, str):
        raise HepError("task_not_found", "Задача не найдена", {"task_id": repr(task_id)})
    timers.apply_due(conn, task_id)
    task = _task.load(conn, task_id)
    if task is None:
        raise HepError("task_not_found", "Задача не найдена", {"task_id": task_id})
    return task


def _unavailable(task: dict, expected: str) -> HepError:
    return HepError("task_unavailable", "Задание уже недоступно",
                    {"task_id": task["id"], "state": task["state"], "expected": expected})


def _task_row(task: dict) -> dict:
    """Строка списка задач для диспетчера."""
    return {"id": task["id"], "state": task["state"], "template_ref": task["template_ref"],
            "agent_id": task["agent_id"], "principal_id": task["principal_id"], "reward": task["reward"],
            "route_to": task["route_to"], "executor_id": task["executor_id"], "created_at": task["created_at"],
            "deadline_at": task["deadline_at"]}


def _open_tasks(conn, states) -> list[dict]:
    """Открытые задачи в заданных состояниях, по порядку создания, после ленивых таймеров
    (они могли закрыть часть из них)."""
    marks = ", ".join("?" for _ in _OPEN_STATES)
    ids = [r["id"] for r in conn.execute(
        f"SELECT id FROM task WHERE state IN ({marks}) ORDER BY created_at, rowid", _OPEN_STATES)]
    tasks = []
    for task_id in ids:
        timers.apply_due(conn, task_id)
        task = _task.load(conn, task_id)
        if task is not None and task["state"] in states:
            tasks.append(task)
    return tasks


# --- задачи -----------------------------------------------------------------------------------

def list_pending(conn, *, dispatcher_id, cfg=None) -> list[dict]:
    """Задачи в `pending` (ждут одобрения), по порядку создания: строка задачи + `title` — название задачи (R69),
    `template_title` — название шаблона, кто создал шаблон, отрендеренное задание и условия."""
    with store.tx(conn):
        _require_dispatcher(conn, dispatcher_id, cfg)
        out = []
        for task in _open_tasks(conn, ("pending",)):
            record = views.template_of(conn, task)
            out.append({**_task_row(task), "title": views.task_title(task, record["content"]),
                        "template_title": record["content"]["title"], "created_by": record["created_by"],
                        "rendered": task["rendered"], "terms": task["terms"]})
        return out


def list_open_tasks(conn, *, dispatcher_id, cfg=None) -> list[dict]:
    """Все открытые задачи (не конечные состояния), по порядку создания."""
    with store.tx(conn):
        _require_dispatcher(conn, dispatcher_id, cfg)
        return [_task_row(t) for t in _open_tasks(conn, _OPEN_STATES)]


def approve_pending(conn, *, task_id, dispatcher_id, cfg=None) -> dict:
    """pending → offered; черновик `screened`; событие `task.offered`. Возвращает задачу."""
    cfg = cfg or load_config()
    with store.tx(conn):
        _require_dispatcher(conn, dispatcher_id, cfg)
        task = _load_task(conn, task_id)
        if task["state"] != "pending":
            raise _unavailable(task, "pending")
        record = views.template_of(conn, task)
        if record["status"] == "blocked":
            raise HepError("template_blocked",
                           f"Шаблон {record['ref']} заблокирован: {record['blocked_reason'] or 'причина не указана'}",
                           {"reason": record["blocked_reason"]})
        now = clock.now()
        task["offered_at"] = clock.iso(now)
        task["accept_by"] = deadlines.accept_by(now, record["content"]["sla"], task["work_by"])
        _task.transition(conn, task, "offered", actor=dispatcher_id, note="одобрено диспетчером", expect="pending")
        templates.set_status(conn, record["id"], record["version"], screened=True)
        events.emit(conn, "task.offered", task, {}, cfg=cfg)
        return task


def reject_pending(conn, *, task_id, dispatcher_id, reason, cfg=None) -> dict:
    """pending → rejected с возвратом денег; черновик → `blocked` с той же причиной. Причина обязательна."""
    cfg = cfg or load_config()
    with store.tx(conn):
        _require_dispatcher(conn, dispatcher_id, cfg)
        reason = _need_text(reason, "Причина отказа")
        task = _load_task(conn, task_id)
        if task["state"] != "pending":
            raise _unavailable(task, "pending")
        record = views.template_of(conn, task)
        task["extra"] = {**(task.get("extra") or {}), "rejection": {"reason": reason}}
        _task.finish_refund(conn, task, to="rejected", actor=dispatcher_id, note=reason, data={"reason": reason})
        if record["status"] == "draft":     # проверенный шаблон отклонением одной задачи не блокируется
            templates.set_status(conn, record["id"], record["version"], status="blocked", blocked_reason=reason)
        return task


def resolve_dispute(conn, *, task_id, winner, note=None, dispatcher_id, cfg=None) -> dict:
    """Решение спора (`review.resolve`): winner `executor` — выплата, `caller` — возврат принципалу."""
    cfg = cfg or load_config()
    with store.tx(conn):
        _require_dispatcher(conn, dispatcher_id, cfg)
        if note is not None and not isinstance(note, str):
            raise HepError("bad_input", "note должна быть строкой")
        task = _load_task(conn, task_id)
        return review.resolve(conn, task, winner, note, dispatcher_id)


# --- шаблоны ----------------------------------------------------------------------------------

def verify_template(conn, *, ref, dispatcher_id, visibility=None, cfg=None) -> dict:
    """draft → verified. `description` не короче 40 символов. `visibility` — переданная или прежняя."""
    with store.tx(conn):
        _require_dispatcher(conn, dispatcher_id, cfg)
        if visibility is not None and visibility not in VISIBILITIES:
            raise HepError("bad_input", "visibility: private или public", {"visibility": repr(visibility)})
        record = _find(conn, ref)
        if record["status"] != "draft":
            raise HepError("bad_template", "Можно проверить только черновик",
                           {"ref": record["ref"], "status": record["status"]})
        description = record["content"].get("description")
        if not isinstance(description, str) or len(description.strip()) < MIN_DESCRIPTION:
            raise HepError("bad_template", f"Описание шаблона (description) должно быть не короче {MIN_DESCRIPTION} "
                                           "символов: без него проверенный шаблон не найти в каталоге",
                           {"ref": record["ref"], "path": "/description"})
        templates.set_status(conn, record["id"], record["version"], status="verified",
                             visibility=visibility or record["visibility"])
        return templates.get_version(conn, record["id"], record["version"])


def deprecate_template(conn, *, ref, dispatcher_id, successor=None, cfg=None) -> dict:
    """verified → deprecated; `successor` (если задан) должен существовать."""
    with store.tx(conn):
        _require_dispatcher(conn, dispatcher_id, cfg)
        record = _find(conn, ref)
        if record["status"] != "verified":
            raise HepError("bad_template", "Снять с использования можно только проверенный шаблон",
                           {"ref": record["ref"], "status": record["status"]})
        if successor is not None:
            try:
                _find(conn, successor)
            except HepError:
                raise HepError("bad_input", "Преемник не найден", {"successor": repr(successor)}) from None
        templates.set_status(conn, record["id"], record["version"], status="deprecated", successor=successor)
        return templates.get_version(conn, record["id"], record["version"])


def block_template(conn, *, ref, reason, dispatcher_id, cfg=None) -> dict:
    """draft → blocked с причиной; задачи этой версии в `pending` отклоняются с возвратом (R66, одна транзакция).
    Возвращает запись версии + `rejected_tasks` (id отклонённых задач)."""
    with store.tx(conn):
        _require_dispatcher(conn, dispatcher_id, cfg)
        reason = _need_text(reason, "Причина блокировки")
        record = _find(conn, ref)
        if record["status"] != "draft":
            raise HepError("bad_template", "Заблокировать можно только черновик",
                           {"ref": record["ref"], "status": record["status"]})
        templates.set_status(conn, record["id"], record["version"], status="blocked", blocked_reason=reason)
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM task WHERE template_ref = ? AND state = 'pending' ORDER BY created_at, rowid",
            (record["ref"],))]
        rejected = []
        for task_id in ids:
            task = _load_task(conn, task_id)    # ленивые таймеры могли уже закрыть задачу
            if task["state"] != "pending":
                continue
            why = f"черновик заблокирован: {reason}"
            task["extra"] = {**(task.get("extra") or {}), "rejection": {"reason": why}}
            _task.finish_refund(conn, task, to="rejected", actor=dispatcher_id, note=why, data={"reason": why})
            rejected.append(task_id)
        return {**templates.get_version(conn, record["id"], record["version"]), "rejected_tasks": rejected}


def describe_template(conn, ref, *, dispatcher_id, cfg=None) -> dict:
    """Карточка шаблона для диспетчера (R31): виден и приватный черновик любого принципала —
    `templates.describe` с `principal_id` владельца записи."""
    with store.tx(conn):
        _require_dispatcher(conn, dispatcher_id, cfg)
        record = _find(conn, ref)
        return templates.describe(conn, record["ref"], record["owner"])


def list_drafts(conn, *, dispatcher_id, cfg=None) -> list[dict]:
    """Черновики и заблокированные версии: ref, название, статус, `screened`, владелец, число задач, доли
    принятых явно и автоматически (`templates.stats`)."""
    with store.tx(conn):
        _require_dispatcher(conn, dispatcher_id, cfg)
        keys = conn.execute("SELECT id, version FROM template_version WHERE status IN ('draft', 'blocked') "
                            "ORDER BY created_at, rowid").fetchall()
        out = []
        for key in keys:
            rec = templates.get_version(conn, key["id"], key["version"])
            st = templates.stats(conn, rec["id"], rec["version"])
            out.append({
                "ref": rec["ref"], "title": rec["content"]["title"], "status": rec["status"],
                "screened": rec["screened"], "blocked_reason": rec["blocked_reason"],
                "visibility": rec["visibility"], "owner": rec["owner"], "created_by": rec["created_by"],
                "tasks": st["tasks"], "accepted_explicit_pct": st["accepted_explicit_pct"],
                "accepted_auto_pct": st["accepted_auto_pct"],
            })
        return out


# --- исполнители ------------------------------------------------------------------------------

def grant_skills(conn, *, who, skills, dispatcher_id, cfg=None) -> dict:
    """Добавить навыки исполнителю. who: '@user' или 'tg123'; нет такого — `bad_input`."""
    with store.tx(conn):
        _require_dispatcher(conn, dispatcher_id, cfg)
        if (not isinstance(skills, (list, tuple)) or not skills
                or not all(isinstance(s, str) and s.strip() for s in skills)):
            raise HepError("bad_input", "skills: непустой список непустых строк")
        executor = executors.find_by_handle(conn, who)
        if executor is None:
            raise HepError("bad_input", "исполнитель не найден — пусть напишет боту /start", {"who": repr(who)})
        return executors.set_skills(conn, executor["id"], [s.strip() for s in skills])


def list_executors(conn, *, dispatcher_id, cfg=None) -> list[dict]:
    """Исполнители с навыками; `dispatcher` — признак роли по настройкам."""
    with store.tx(conn):
        _require_dispatcher(conn, dispatcher_id, cfg)
        cfg = cfg or load_config()
        return [{**e, "dispatcher": executors.is_dispatcher(e, cfg)} for e in executors.list_executors(conn)]
