"""Задача: загрузка, переход состояния, история, закрытие с деньгами (T06; затем заморожен).

Функции нижнего уровня транзакцию не открывают и вызываются внутри транзакции вызывающего
(`store.tx`). Меняющие функции (`save`, `transition`, `finish_*`) вне транзакции — ошибка
программиста (`RuntimeError`): иначе сбой посреди многошагового закрытия оставил бы деньги и
состояние рассогласованными.

`finish_payout` и `finish_refund` — единственные места, где задача закрывается с деньгами.
Первым шагом они делают условный переход (`WHERE state IN (…)`): повторный или запоздалый
вызов падает с `task_unavailable` ДО движения денег. Любая ошибка после перехода выходит
исключением из внешней транзакции и откатывает всё (R11: вызывающий не должен глотать
исключения внутреннего вызова внутри той же транзакции).
"""
from datetime import datetime

from hep import clock, haatpay, store
from hep.core import events, mandate
from hep.errors import HepError

TERMINAL = {"settled", "refunded", "rejected", "cancelled", "expired"}
STATES = {"pending", "offered", "accepted", "submitted", "settled", "disputed", "refunded", "rejected",
          "cancelled", "expired"}
DECIDERS = ("agent", "principal", "auto", "dispatcher")
# Откуда разрешён возврат в каждое конечное состояние (docs/protocol.md, жизненный цикл)
REFUND_FROM = {
    "expired": ("pending", "offered", "accepted"),
    "cancelled": ("pending", "offered", "accepted"),
    "rejected": ("pending",),
    "refunded": ("disputed",),
}
SETTLE_FROM = ("submitted", "disputed")

_JSON = ("input", "rendered", "terms", "result", "history", "aborts", "excluded", "extra")
_TIME = ("created_at", "offered_at", "deadline_at", "work_by", "accept_by", "complete_by", "review_by",
         "submitted_at", "updated_at")
_COLUMNS = (
    "state", "mandate_id", "principal_id", "agent_id", "template_ref", "executor_id", "route_to",
    "parent_task", "reward", "deal_id", "idempotency_key", "request_hash", "created_at", "offered_at",
    "deadline_at", "work_by", "accept_by", "complete_by", "review_by", "submitted_at", "ever_submitted",
    "redo_count", "reassign_count", "decided_by", "input", "rendered", "terms", "result", "history",
    "aborts", "excluded", "extra", "updated_at",
)
_DEFAULTS = {"input": {}, "history": [], "aborts": [], "excluded": [], "extra": {}, "result": None,
             "ever_submitted": 0, "redo_count": 0, "reassign_count": 0}


def _require_tx(conn, what: str) -> None:
    if not conn.in_transaction:
        raise RuntimeError(f"_task.{what} вызван вне транзакции (store.tx)")


def load(conn, task_id) -> dict | None:
    """Строка task с JSON-полями, разобранными в dict/list; времена остаются строками ISO."""
    row = conn.execute("SELECT * FROM task WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        return None
    task = dict(row)
    for key in _JSON:
        task[key] = store.loads(task[key])
    return task


def load_for_mandate(conn, task_id, mandate_id) -> dict:
    """Чужая или несуществующая задача → task_not_found (одинаково: чужие задачи не раскрываются)."""
    task = load(conn, task_id)
    if task is None or task["mandate_id"] != mandate_id:
        raise HepError("task_not_found", "Задача не найдена", {"task_id": task_id})
    return task


def save(conn, task: dict) -> None:
    """Пишет все поля (строка создаётся, если её ещё нет), `updated_at` = сейчас.
    `datetime` в полях сроков превращается в строку ISO. Состояние у существующей строки `save`
    НЕ меняет (при создании строки пишется начальное `state`): смена состояния — только `transition`."""
    _require_tx(conn, "save")
    task["updated_at"] = clock.iso(clock.now())
    values = {}
    for key in _COLUMNS:
        value = task[key] if key in task else _DEFAULTS.get(key)
        if key in _DEFAULTS and key not in task:
            task[key] = value
        if isinstance(value, datetime):
            value = clock.iso(value)
            task[key] = value
        if key in _JSON:
            value = None if value is None else store.dumps(value)
        elif key == "ever_submitted":
            value = int(bool(value)) if isinstance(value, bool) else value
        values[key] = value
    columns = ", ".join(("id", *_COLUMNS))
    marks = ", ".join("?" for _ in range(len(_COLUMNS) + 1))
    # state в UPDATE не входит: состояние меняет только transition (условный UPDATE с проверкой);
    # иначе save устаревшей копии «открыла бы» закрытую задачу заново (двойная выплата).
    updates = ", ".join(f"{k} = excluded.{k}" for k in _COLUMNS if k != "state")
    conn.execute(
        f"INSERT INTO task ({columns}) VALUES ({marks}) ON CONFLICT(id) DO UPDATE SET {updates}",
        (task["id"], *(values[k] for k in _COLUMNS)),
    )


def transition(conn, task: dict, to: str, *, actor: str, note: str = "", expect: str | tuple | None = None) -> dict:
    """UPDATE … SET state=? WHERE id=? AND state IN (expect) — условный; 0 строк → HepError('task_unavailable').
    `expect=None` — состояние, с которым задача загружена. Конечные состояния не покидаются
    (`task_unavailable`). При успехе в `history` добавляется {state, at, actor, note}, а остальные
    поля словаря `task` тоже записываются (словарь должен быть загружен в этой же транзакции).
    При неудаче ни база, ни словарь не меняются. Возвращает тот же словарь, обновлённый."""
    _require_tx(conn, "transition")
    if to not in STATES:
        raise ValueError(f"неизвестное состояние задачи: {to!r}")
    if expect is None:
        expected = (task["state"],)
    elif isinstance(expect, str):
        expected = (expect,)
    else:
        expected = tuple(expect)
    if not expected or any(s in TERMINAL for s in expected):
        raise HepError("task_unavailable", "Задание уже недоступно", {"task_id": task["id"]})
    now = clock.iso(clock.now())
    marks = ", ".join("?" for _ in expected)
    cur = conn.execute(
        f"UPDATE task SET state = ?, updated_at = ? WHERE id = ? AND state IN ({marks})",
        (to, now, task["id"], *expected),
    )
    if cur.rowcount != 1:
        raise HepError("task_unavailable", "Задание уже недоступно", {"task_id": task["id"]})
    history = store.loads(conn.execute("SELECT history FROM task WHERE id = ?", (task["id"],)).fetchone()["history"])
    history.append({"state": to, "at": now, "actor": actor, "note": note})
    task["state"] = to
    task["history"] = history
    save(conn, task)
    return task


def finish_payout(conn, task: dict, *, decided_by: str, actor: str, cfg, note: str = "") -> dict:
    """Конечный переход в settled с выплатой: переход (из submitted/disputed; раньше любых денег) →
    haatpay.create_payout(idem_key=f'payout:{task_id}') → mandate.settle → decided_by, extra.payout →
    событие task.settled {net, fee, decided_by} исполнителю. Всё в транзакции вызывающего."""
    _require_tx(conn, "finish_payout")
    if decided_by not in DECIDERS:
        raise ValueError(f"decided_by должен быть одним из {DECIDERS}, получено {decided_by!r}")
    if not task.get("executor_id"):
        raise HepError("bad_state", "У задачи нет исполнителя: выплачивать некому", {"task_id": task["id"]})
    if cfg is None:
        from hep.config import load_config

        cfg = load_config()
    transition(conn, task, "settled", actor=actor, note=note, expect=SETTLE_FROM)
    payout = haatpay.create_payout(
        conn, deal_id=task["deal_id"], payee=f"executor:{task['executor_id']}",
        fee_pct=cfg.fee_pct, idem_key=f"payout:{task['id']}",
    )
    gross, fee, net = payout["gross"]["value"], payout["fee"]["value"], payout["amount"]["value"]
    mandate.settle(conn, task["mandate_id"], gross)
    task["decided_by"] = decided_by
    task["extra"] = {**(task.get("extra") or {}),
                     "payout": {"id": payout["id"], "gross": gross, "fee": fee, "net": net}}
    save(conn, task)
    events.emit(conn, "task.settled", task, {"net": net, "fee": fee, "decided_by": decided_by}, cfg=cfg)
    return task


def finish_refund(conn, task: dict, *, to: str, actor: str, note: str = "", data: dict | None = None,
                  recipients: list[str] | None = None) -> dict:
    """Конечный переход с возвратом: to ∈ {expired, cancelled, rejected, refunded}. Переход (только из
    состояний, допустимых для `to`, см. REFUND_FROM; раньше любых денег) →
    haatpay.create_refund(idem_key=f'refund:{task_id}') → mandate.release → extra.refund →
    событие task.<to> (data). `recipients` — получатели события как есть (None — по таблице получателей;
    R48). Всё в транзакции вызывающего."""
    _require_tx(conn, "finish_refund")
    if to not in REFUND_FROM:
        raise ValueError(f"finish_refund: to должен быть одним из {sorted(REFUND_FROM)}, получено {to!r}")
    transition(conn, task, to, actor=actor, note=note, expect=REFUND_FROM[to])
    reason = (data or {}).get("reason") or note or to
    refund = haatpay.create_refund(
        conn, deal_id=task["deal_id"], reason=str(reason), idem_key=f"refund:{task['id']}"
    )
    amount = refund["amount"]["value"]
    mandate.release(conn, task["mandate_id"], amount)
    task["extra"] = {**(task.get("extra") or {}), "refund": {"id": refund["id"], "amount": amount}}
    save(conn, task)
    events.emit(conn, f"task.{to}", task, dict(data or {}), recipients=recipients)
    return task
