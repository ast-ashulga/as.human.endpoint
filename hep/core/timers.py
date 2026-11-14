"""Ленивые таймеры и sweep (T22): когда и какую функцию перехода вызвать по срокам задачи.

Сами переходы и деньги — в `lifecycle` (expire, timeout) и `review` (auto_settle, dispute_deadline): там
условные переходы идут раньше денег, поэтому повторный или запоздалый вызов ничего не двигает. Здесь —
только выбор правила (docs/protocol.md «Сроки», карточка T22), по порядку, пока задача меняется:

| состояние          | условие                                  | действие                                         |
| pending, offered   | now ≥ accept_by или now ≥ deadline_at    | lifecycle.expire                                 |
| accepted           | now ≥ complete_by                        | lifecycle.timeout (как abort; ≥ work_by → expire)|
| accepted           | now ≥ deadline_at                        | результат был → review.auto_settle, нет → expire |
| submitted          | now ≥ review_by                          | review.auto_settle                               |
| disputed           | now ≥ deadline_at                        | review.dispute_deadline                          |

Срок `NULL` — не срок (у `pending` нет `accept_by`). `submitted` закрывает только `review_by`: его ставят при
каждой сдаче и возврате в `submitted`, не позже `deadline_at`; `submitted` без `review_by` таймеры не трогают.
Статус мандата таймеры не проверяют (T20, R23).
`apply_due` зовут только после проверки, что задача принадлежит вызывающему (R45); `sweep` — вход цикла бота.
"""
import logging

from hep import clock, store
from hep.core import _task

log = logging.getLogger("hep.timers")

# Больше двух шагов за вызов не бывает (timeout → submitted → settled);
# предел — страховка от бесконечного цикла, если правило когда-нибудь перестанет менять состояние.
_MAX_STEPS = 8

_SWEEP_SQL = """
SELECT id FROM task WHERE state IN ('pending', 'offered') AND accept_by <= :now
UNION SELECT id FROM task WHERE state IN ('pending', 'offered', 'accepted', 'disputed') AND deadline_at <= :now
UNION SELECT id FROM task WHERE state = 'accepted' AND complete_by <= :now
UNION SELECT id FROM task WHERE state = 'submitted' AND review_by <= :now
"""


def _due(task: dict, key: str, now) -> bool:
    value = task.get(key)
    return value is not None and now >= clock.parse_iso(value)


def _step(conn, task: dict, now) -> bool:
    """Применить первое подходящее правило. True — задача изменилась."""
    from hep.core import lifecycle, review      # оба импортируют timers: импорт здесь, не на уровне модуля

    state = task["state"]
    if state in ("pending", "offered"):
        if _due(task, "accept_by", now) or _due(task, "deadline_at", now):
            lifecycle.expire(conn, task, "никто не взял в срок")
            return True
    elif state == "accepted":
        if _due(task, "complete_by", now):
            lifecycle.timeout(conn, task)
            return True
        if _due(task, "deadline_at", now):
            # R46(b): автоприёмка прежнего результата — только по deadline_at, не по complete_by
            if task.get("ever_submitted"):
                review.auto_settle(conn, task)
            else:
                lifecycle.expire(conn, task, "срок задачи вышел")
            return True
    elif state == "submitted":
        if _due(task, "review_by", now):
            review.auto_settle(conn, task)
            return True
    elif state == "disputed":
        if _due(task, "deadline_at", now):
            review.dispute_deadline(conn, task)
            return True
    return False


def apply_due(conn, task_id) -> int:
    """Применить просроченные сроки одной задачи: 1 — задача изменилась, 0 — нет (неизвестная, закрытая
    или сроки не вышли; тогда ничего не пишется). Вызывается внутри уже открытой транзакции вызывающего
    (вне её открывает свою). Задача перечитывается перед каждым шагом в той же транзакции; повторный вызов
    без сдвига часов — 0. Исключения не глотаются (R11): ошибка откатывает транзакцию вызывающего."""
    changed = 0
    with store.tx(conn):
        now = clock.now()
        for _ in range(_MAX_STEPS):
            task = _task.load(conn, task_id)
            if task is None or task["state"] in _task.TERMINAL or not _step(conn, task, now):
                break
            changed = 1
        else:
            log.warning("apply_due: задача %s меняется дольше %d шагов, остановлено", task_id, _MAX_STEPS)
    return changed


def sweep(conn, cfg=None) -> int:
    """Вход цикла бота: задачи с вышедшими сроками (по индексам `(state, срок)`), по каждой `apply_due`
    в своей транзакции. Возвращает число успешно изменённых задач. Ошибка одной задачи (R55) откатывает
    только её транзакцию, пишется в лог с `task_id`, и `sweep` идёт к следующей: исключение ловится вне
    транзакции, поэтому R11 не нарушается. `cfg` не нужен: функции переходов читают настройки сами.
    Вызывается только вне транзакции (`RuntimeError`): внутри чужой транзакции ошибка одной задачи откатила бы
    все."""
    if getattr(conn, "_tx_depth", 0) > 0 or conn.in_transaction:
        raise RuntimeError("timers.sweep вызывается вне транзакции")
    now = clock.iso(clock.now())
    ids = sorted(r["id"] for r in conn.execute(_SWEEP_SQL, {"now": now}).fetchall())
    changed = 0
    for task_id in ids:
        try:
            with store.tx(conn):
                changed += apply_due(conn, task_id)
        except Exception:
            log.exception("sweep: таймер задачи %s упал, задача пропущена", task_id)
    return changed
