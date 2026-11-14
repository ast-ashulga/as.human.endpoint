"""Приёмка результата: accept, redo, dispute (агент и принципал), решение спора, автоприёмка (T14, T24).

Всё, что происходит с задачей в `submitted` и `disputed`. `review_task` открывает транзакцию сам;
`resolve`, `auto_settle` и `dispute_deadline` работают внутри транзакции вызывающего (T33 — решение
диспетчера, T22 — таймеры) над задачей, загруженной в ней же. Деньги двигают только
`_task.finish_payout` / `_task.finish_refund`: условный переход идёт раньше денег, поэтому повторное
или запоздалое решение падает до движения хаатиков.

Первое решение — агента или принципала — окончательное: второй получает `nothing_to_review` с
`details: {state, decided_by}`. Приёмка — это закрытие (R24): агент проходит `mandate.load_owned`,
отозванный или истёкший мандат не мешает принять, вернуть или оспорить уже сданную работу.
"""
from hep import clock, store
from hep.config import load_config
from hep.core import _task, deadlines, events, mandate, timers, views
from hep.errors import HepError

DECISIONS = ("accept", "redo", "dispute")
ACTORS = ("agent", "principal")


def _need_comment(comment, what: str) -> str:
    if not isinstance(comment, str) or not comment.strip():
        raise HepError("bad_input", f"comment: {what}")
    return comment.strip()


def _load_for_actor(conn, task_id, actor, actor_id, mandate_id, cfg) -> dict:
    """Задача для решения. Агент: по мандату (`load_owned`). Принципал: `actor_id` должен быть
    зарегистрированным Telegram-исполнителем принципала мандата самой задачи (аргумент `mandate_id`
    для него не нужен и не учитывается); иначе `forbidden` — раньше любых сведений о состоянии и раньше
    ленивых таймеров (R45, R46(c)): таймеры — после проверки, затем задача перечитывается."""
    if actor == "agent":
        m = mandate.load_owned(conn, mandate_id, actor_id, cfg=cfg)
        _task.load_for_mandate(conn, task_id, m["id"])      # чужая/неизвестная — task_not_found до таймеров (R45)
        timers.apply_due(conn, task_id)
        return _task.load_for_mandate(conn, task_id, m["id"])
    task = _task.load(conn, task_id)
    if task is None:
        raise HepError("task_not_found", "Задача не найдена", {"task_id": task_id})
    m = store.doc_get(conn, "mandate", task["mandate_id"])
    recipient = events.principal_recipient(conn, m) if m else None
    if not recipient or not actor_id or actor_id != recipient:
        raise HepError("forbidden", "Эту задачу решает только принципал мандата")
    timers.apply_due(conn, task_id)
    return _task.load(conn, task_id)


def review_task(conn, *, task_id, decision, comment=None, actor="agent", actor_id, mandate_id=None,
                cfg=None) -> dict:
    """decision: accept | redo | dispute. Своя транзакция. Возвращает вид задачи для агента.

    Порядок: конверт (`bad_input`) → мандат/принципал (`no_mandate`, `agent_mismatch`, `task_not_found`,
    `forbidden`) → не `submitted` → `nothing_to_review` → правила решения. `redo` и `dispute` требуют
    непустой `comment`; `redo` — ещё `redo_limit`, затем `too_late` (`now >= work_by`)."""
    if actor not in ACTORS:
        raise HepError("bad_input", "actor: agent или principal", {"actor": repr(actor)})
    if decision not in DECISIONS:
        raise HepError("bad_input", "decision: accept, redo или dispute", {"decision": repr(decision)})
    if comment is not None and not isinstance(comment, str):
        raise HepError("bad_input", "comment должен быть строкой")
    cfg = cfg or load_config()
    with store.tx(conn):
        task = _load_for_actor(conn, task_id, actor, actor_id, mandate_id, cfg)
        if task["state"] != "submitted":
            raise HepError("nothing_to_review", "Задача не ждёт приёмки",
                           {"state": task["state"], "decided_by": task.get("decided_by")})
        # в истории (её видит агент) принципал — не идентификатор Telegram
        who = actor_id if actor == "agent" else "principal"
        if decision == "accept":
            if comment:
                task["extra"] = {**(task.get("extra") or {}), "last_comment": comment}
            _task.finish_payout(conn, task, decided_by=actor, actor=who, cfg=cfg, note=comment or "")
        elif decision == "redo":
            _redo(conn, task, _need_comment(comment, "что исправить, обязательно"), actor, who, cfg)
        else:
            _dispute(conn, task, _need_comment(comment, "причина спора обязательна"), actor, who, cfg)
        return views.agent_view(conn, task)


def _redo(conn, task: dict, comment: str, actor: str, who: str, cfg) -> None:
    """submitted → accepted тому же исполнителю: `redo_count += 1`, новый `complete_by`, `review_by = None`
    до следующей сдачи (R84), комментарий, событие `task.redo {comment, by}`. Результат и `ever_submitted`
    остаются: если исполнитель откажется или не успеет, задача вернётся в `submitted` с прежним результатом."""
    content = views.template_of(conn, task)["content"]
    if task.get("redo_count", 0) >= content.get("redo_limit", 1):
        raise HepError("redo_limit", "Лимит доработок исчерпан: остаются accept и dispute",
                       {"redo_count": task.get("redo_count", 0), "redo_limit": content.get("redo_limit", 1)})
    now = clock.now()
    if now >= clock.parse_iso(task["work_by"]):
        raise HepError("too_late", "Доработку запросить уже нельзя: срок work_by прошёл",
                       {"work_by": task["work_by"]})
    task["redo_count"] = task.get("redo_count", 0) + 1
    task["complete_by"] = deadlines.complete_by(now, content["sla"], task["work_by"])
    task["review_by"] = None
    task["extra"] = {**(task.get("extra") or {}), "last_comment": comment}
    _task.transition(conn, task, "accepted", actor=who, note=comment, expect="submitted")
    events.emit(conn, "task.redo", task, {"comment": comment, "by": actor}, cfg=cfg)


def _dispute(conn, task: dict, reason: str, actor: str, who: str, cfg) -> None:
    """submitted → disputed: `extra.dispute = {reason, by, at}`, событие `task.disputed {reason, by}`."""
    task["extra"] = {**(task.get("extra") or {}),
                     "dispute": {"reason": reason, "by": actor, "at": clock.iso(clock.now())}}
    _task.transition(conn, task, "disputed", actor=who, note=reason, expect="submitted")
    events.emit(conn, "task.disputed", task, {"reason": reason, "by": actor}, cfg=cfg)


def _unavailable(task: dict, expected: str) -> HepError:
    return HepError("task_unavailable", "Задание уже недоступно",
                    {"task_id": task["id"], "state": task["state"], "expected": expected})


def resolve(conn, task: dict, winner, note, dispatcher_id) -> dict:
    """Решение диспетчера по спору (зовёт T33 внутри своей транзакции). Только `disputed`, иначе
    `task_unavailable` до любых денег (`finish_payout` принял бы и `submitted`, поэтому состояние
    проверяется здесь). `executor` → выплата (`decided_by='dispatcher'`); `caller` → возврат принципалу,
    `refunded` и событие `task.refunded` (его пишет `finish_refund`), тоже `decided_by='dispatcher'` (R61).
    В историю пишется сырой `dispatcher_id` (R56); агент видит его как «диспетчер» (views, R61)."""
    if winner not in ("executor", "caller"):
        raise HepError("bad_input", "winner: executor или caller", {"winner": repr(winner)})
    if task["state"] != "disputed":
        raise _unavailable(task, "disputed")
    if winner == "executor":
        return _task.finish_payout(conn, task, decided_by="dispatcher", actor=dispatcher_id, cfg=None,
                                   note=note or "")
    task["decided_by"] = "dispatcher"          # сохраняет transition внутри finish_refund (R61)
    return _task.finish_refund(conn, task, to="refunded", actor=dispatcher_id, note=note or "", data={})


def auto_settle(conn, task: dict) -> dict:
    """Молчание — согласие (T22 внутри своей транзакции): `submitted` → `settled`, `decided_by='auto'`.
    Задача в `accepted` с уже сданным результатом (доработка не сдана к `deadline_at`) сначала возвращается
    в `submitted` с прежним результатом, затем принимается; без результата или в другом состоянии —
    `task_unavailable` до любых денег."""
    if task["state"] == "accepted" and task.get("ever_submitted"):
        _task.transition(conn, task, "submitted", actor="auto", note="срок вышел во время доработки",
                         expect="accepted")
    elif task["state"] != "submitted":
        raise _unavailable(task, "submitted")
    return _task.finish_payout(conn, task, decided_by="auto", actor="auto", cfg=None)


def dispute_deadline(conn, task: dict) -> dict:
    """Спор не решён к `deadline_at` (T22): `disputed` → `settled` в пользу исполнителя, `decided_by='auto'`."""
    if task["state"] != "disputed":
        raise _unavailable(task, "disputed")
    return _task.finish_payout(conn, task, decided_by="auto", actor="auto", cfg=None,
                               note="спор не решён к сроку")
